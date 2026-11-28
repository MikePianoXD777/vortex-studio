"""Espacios de trabajo, como los de Premiere Pro.

Una barra de pestañas arriba (Edición, Color, Audio, Efectos, Gráficos y
Montaje) y, en Ventana → Espacios de trabajo, lo que se hace con ellos:
restablecer, guardar los cambios, guardar uno nuevo y editarlos.

Cada espacio es el `saveState` de la ventana —qué paneles se ven, dónde y de
qué tamaño— más un par de datos que el estado de Qt no trae (si se ve el
monitor de origen). Los de fábrica se arman acomodando los paneles que ya
existen; lo que el usuario guarda se recuerda en `ajustes.json` (el archivo de
configuración del editor), **no** en el proyecto: la disposición de paneles
es de la persona y de su pantalla, igual que en Premiere.

Cambiar de espacio es un solo `restoreState` con la ventana sin repintar,
así que no hay parpadeo ni paneles que aparecen de a uno.
"""

from __future__ import annotations

import base64

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from vortex_studio.ui import theme
from vortex_studio.ui.settings import load_settings, save_settings

FACTORY = ("Edición", "Color", "Audio", "Efectos", "Gráficos", "Montaje")
SHORTCUT_COUNT = 6
STATE_VERSION = 1

L, R, B = Qt.LeftDockWidgetArea, Qt.RightDockWidgetArea, Qt.BottomDockWidgetArea

# Dónde vive cada panel cuando no se ve (para que «Ver» lo siga abriendo bien).
HOME = {
    "media_bin": L, "effects_dock": L, "panel": R, "queue_panel": R, "scopes": R,
    "text_panel_dock": R, "essential_panel": R, "keyframe_editor": B, "mixer_panel": B,
    "graphics_panel": L,
}

# Lo que se ve en cada espacio de fábrica. `L`, `R`, `B`: lista de grupos; los
# paneles de un grupo van en pestañas y los grupos se apilan. `raise`: la
# pestaña de enfrente. `ancho`/`alto`: tamaños. `origen`: monitor de origen
# (None lo deja como está). `pagina`: la pestaña del panel de propiedades.
SPECS: dict[str, dict] = {
    "Edición": {
        L: [["media_bin", "effects_dock"]], R: [["panel"]],
        "raise": ["media_bin"], "ancho": {"panel": 330, "media_bin": 250}, "origen": None,
    },
    "Color": {
        L: [["scopes"]], R: [["panel"]],
        "raise": ["panel"], "ancho": {"panel": 470, "scopes": 360},
        "origen": False, "pagina": "color_panel",
    },
    "Audio": {
        L: [["media_bin"]], R: [["essential_panel", "panel"]], B: [["mixer_panel"]],
        "raise": ["essential_panel"], "ancho": {"essential_panel": 380, "media_bin": 250},
        "alto": {"mixer_panel": 270}, "origen": False,
    },
    "Efectos": {
        L: [["effects_dock", "media_bin"]], R: [["panel"]], B: [["keyframe_editor"]],
        "raise": ["effects_dock"], "ancho": {"panel": 360, "effects_dock": 300},
        "alto": {"keyframe_editor": 230}, "origen": True, "pagina": "effects_panel",
    },
    "Gráficos": {
        L: [["graphics_panel", "media_bin"]], R: [["text_panel_dock", "panel"]],
        "raise": ["graphics_panel", "panel"], "ancho": {"panel": 360, "graphics_panel": 300},
        "origen": False, "pagina": "text_panel", "medios_pestana": "texto",
    },
    "Montaje": {
        L: [["media_bin"]],
        "ancho": {"media_bin": 760}, "origen": True, "medios_vista": "iconos", "medios_tamano": 150,
    },
}


def _b64(datos) -> str:
    return base64.b64encode(bytes(datos)).decode("ascii")


class WorkspaceBar(QWidget):
    """Las pestañas de arriba. Un clic cambia de espacio."""

    chosen = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("barraEspacios")
        self.setStyleSheet(theme.PILL_STYLE)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QToolButton] = {}

    def set_names(self, names: list[str], current: str) -> None:
        for boton in self._buttons.values():
            self._group.removeButton(boton)
            self._row.removeWidget(boton)
            boton.deleteLater()
        self._buttons = {}
        for numero, nombre in enumerate(names, 1):
            boton = QToolButton()
            boton.setText(nombre)
            boton.setCheckable(True)
            boton.setCursor(Qt.PointingHandCursor)
            boton.setFocusPolicy(Qt.NoFocus)
            boton.setToolTip(f"Espacio de trabajo «{nombre}»"
                             + (f"  ·  Alt+Mayús+{numero}" if numero <= SHORTCUT_COUNT else ""))
            boton.clicked.connect(lambda _=False, n=nombre: self.chosen.emit(n))
            self._group.addButton(boton)
            self._row.addWidget(boton)
            self._buttons[nombre] = boton
        self.set_current(current)

    def set_current(self, nombre: str) -> None:
        for n, boton in self._buttons.items():
            boton.setChecked(n == nombre)

    def button(self, nombre: str) -> QToolButton | None:
        return self._buttons.get(nombre)


class EditDialog(QDialog):
    """Ventana → Espacios de trabajo → Editar: renombrar, borrar y ordenar."""

    def __init__(self, parent, names: list[str]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Editar espacios de trabajo")
        self.setMinimumWidth(340)
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        for nombre in names:
            item = QListWidgetItem(nombre)
            item.setData(Qt.UserRole, nombre)        # el nombre de antes, para saber qué se renombró
            self.list.addItem(item)
        self.list.setCurrentRow(0)

        self.rename_button = QPushButton("Renombrar…")
        self.delete_button = QPushButton("Borrar")
        self.factory_button = QPushButton("Restaurar los de fábrica")
        self.factory_button.setToolTip("Vuelven Edición, Color, Audio, Efectos, Gráficos y "
                                       "Montaje con su diseño de fábrica")
        self.factory_button.clicked.connect(self.restore_factory)
        self.restore_requested = False
        self.up_button = QPushButton("Subir")
        self.down_button = QPushButton("Bajar")
        self.rename_button.clicked.connect(self._rename)
        self.delete_button.clicked.connect(self._delete)
        self.up_button.clicked.connect(lambda: self._move(-1))
        self.down_button.clicked.connect(lambda: self._move(1))
        columna = QVBoxLayout()
        for boton in (self.rename_button, self.delete_button, self.up_button, self.down_button,
                      self.factory_button):
            columna.addWidget(boton)
        columna.addStretch(1)

        cuerpo = QHBoxLayout()
        cuerpo.addWidget(self.list, 1)
        cuerpo.addLayout(columna)
        botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(cuerpo)
        layout.addWidget(botones)

    def restore_factory(self) -> None:
        """Los seis de fábrica primero y, después, los propios que ya había."""
        propios = [(a, n) for a, n in self.result_rows() if n not in FACTORY]
        self.list.clear()
        for nombre in FACTORY:
            item = QListWidgetItem(nombre)
            item.setData(Qt.UserRole, nombre)
            self.list.addItem(item)
        for antes, nombre in propios:
            item = QListWidgetItem(nombre)
            item.setData(Qt.UserRole, antes)
            self.list.addItem(item)
        self.restore_requested = True
        self.list.setCurrentRow(0)

    def _rename(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        texto, ok = QInputDialog.getText(self, "Renombrar", "Nombre del espacio:", text=item.text())
        texto = texto.strip()
        if ok and texto and texto not in self.names():
            item.setText(texto)

    def _delete(self) -> None:
        if self.list.count() > 1 and self.list.currentRow() >= 0:
            self.list.takeItem(self.list.currentRow())

    def _move(self, paso: int) -> None:
        fila = self.list.currentRow()
        destino = fila + paso
        if fila < 0 or not 0 <= destino < self.list.count():
            return
        item = self.list.takeItem(fila)
        self.list.insertItem(destino, item)
        self.list.setCurrentRow(destino)

    def names(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]

    def result_rows(self) -> list[tuple[str, str]]:
        """[(nombre de antes, nombre nuevo)] en el orden elegido."""
        return [(self.list.item(i).data(Qt.UserRole), self.list.item(i).text())
                for i in range(self.list.count())]


class Workspaces(QObject):
    """Los espacios de trabajo de una `MainWindow`."""

    changed = Signal(str)

    def __init__(self, main) -> None:
        super().__init__(main)
        self.main = main
        self.bar = WorkspaceBar()
        self.bar.chosen.connect(self.apply)
        datos = load_settings().get("espacios")
        datos = datos if isinstance(datos, dict) else {}
        self._saved: dict[str, dict] = {}
        for nombre, fila in (datos.get("guardados") or {}).items() \
                if isinstance(datos.get("guardados"), dict) else []:
            if isinstance(fila, dict) and isinstance(fila.get("estado"), str):
                self._saved[str(nombre)] = fila
        self.names = self._valid_order(datos.get("orden"))
        actual = datos.get("actual")
        self.current = actual if actual in self.names else self.names[0]
        # El de fábrica de Edición es la disposición con la que arrancó la
        # ventana: así no cambia nada hasta que el usuario toca una pestaña.
        self._factory_cache: dict[str, dict] = {}
        if "Edición" in FACTORY:
            self._factory_cache["Edición"] = self._capture(origen=None)
        self.actions: list[QAction] = []
        self.menu_actions: dict[str, QAction] = {}
        self.bar.set_names(self.names, self.current)

    def _valid_order(self, orden) -> list[str]:
        """El orden guardado, o los de fábrica (con los propios que sí existan).

        Un orden dañado —que no sea lista, con nombres vacíos, repetidos o que no
        sean texto— no puede borrar los seis de fábrica: se descarta entero y se
        vuelve a los de fábrica más los espacios propios que tengan su diseño.
        """
        propios = [n for n in self._saved if n not in FACTORY]
        if not isinstance(orden, list) or not orden:
            return list(FACTORY) + propios
        limpios = [n for n in orden if isinstance(n, str) and n.strip() and n == n.strip()]
        if len(limpios) != len(orden) or len(set(limpios)) != len(limpios):
            return list(FACTORY) + propios
        validos = [n for n in limpios if n in FACTORY or n in self._saved]
        return validos or list(FACTORY) + propios

    # --- estado ---------------------------------------------------------

    def _docks(self) -> dict:
        m = self.main
        return {clave: getattr(m, clave) for clave in HOME if hasattr(m, clave)}

    def _capture(self, origen="auto") -> dict:
        m = self.main
        if origen == "auto":
            origen = bool(m.source_monitor.isVisible())
        return {"estado": _b64(m.saveState(STATE_VERSION)), "origen": origen}

    def _apply_state(self, fila: dict) -> bool:
        m = self.main
        try:
            datos = base64.b64decode(fila["estado"])
        except (KeyError, ValueError, TypeError):
            return False
        from PySide6.QtCore import QByteArray
        if not m.restoreState(QByteArray(datos), STATE_VERSION):
            return False
        origen = fila.get("origen")
        if isinstance(origen, bool) and origen != m.source_monitor.isVisible():
            m.toggle_source_monitor(origen)
        return True

    def _arrange(self, nombre: str) -> None:
        """Acomoda los paneles de un espacio de fábrica con lo que ya hay."""
        m, spec = self.main, SPECS[nombre]
        docks = self._docks()
        for dock in docks.values():
            m.removeDockWidget(dock)
        puestos: set[str] = set()
        for area in (L, R, B):
            primero = None
            for grupo in spec.get(area, []):
                base = None
                for clave in grupo:
                    dock = docks.get(clave)
                    if dock is None:                # un panel que esta ventana no tiene
                        continue
                    if base is None:
                        m.addDockWidget(area, dock)
                        base = dock
                    else:
                        m.tabifyDockWidget(base, dock)
                    dock.show()
                    puestos.add(clave)
                primero = primero or base
        for clave, dock in docks.items():          # los que no van, escondidos en su casa
            if clave not in puestos:
                m.addDockWidget(HOME[clave], dock)
                dock.hide()
        for clave in spec.get("raise", []):
            if clave in puestos:
                docks[clave].raise_()
        if spec.get("ancho"):
            claves = [c for c in spec["ancho"] if c in puestos]
            m.resizeDocks([docks[c] for c in claves], [spec["ancho"][c] for c in claves],
                          Qt.Horizontal)
        if spec.get("alto"):
            claves = [c for c in spec["alto"] if c in puestos]
            m.resizeDocks([docks[c] for c in claves], [spec["alto"][c] for c in claves],
                          Qt.Vertical)

    def _factory(self, nombre: str) -> dict:
        if nombre not in self._factory_cache:
            self._arrange(nombre)
            self._factory_cache[nombre] = self._capture(origen=SPECS[nombre].get("origen"))
        return self._factory_cache[nombre]

    def _after_factory(self, nombre: str) -> None:
        """Lo que el estado de Qt no recuerda: pestañas de adentro de los paneles."""
        m, spec = self.main, SPECS.get(nombre, {})
        pagina = spec.get("pagina")
        if pagina and hasattr(m, pagina):
            m.panel.show_page(getattr(m, pagina))
        bin_ = m.media_bin
        if spec.get("medios_pestana") == "texto":
            bin_.tab_button(2).click()
        elif spec.get("medios_pestana") is None and bin_.pages.currentIndex() == 1:
            bin_.tab_button(0).click()
        if spec.get("medios_vista") and hasattr(bin_, "set_view_mode"):
            bin_.set_view_mode(spec["medios_vista"])
        if spec.get("medios_tamano"):
            bin_.set_icon_size(spec["medios_tamano"])

    # --- acciones -------------------------------------------------------

    def apply(self, nombre: str, saved: bool = True) -> bool:
        """Pasa a un espacio. Con `saved=False` se ignora lo que guardó el usuario."""
        if nombre not in self.names:
            return False
        m = self.main
        fila = self._saved.get(nombre) if saved else None
        m.setUpdatesEnabled(False)               # un solo repintado al final, sin parpadeo
        try:
            usado = fila is not None and self._apply_state(fila)
            if not usado:
                self._apply_state(self._factory(nombre if nombre in SPECS else "Edición"))
            if nombre in SPECS:
                self._after_factory(nombre)
        finally:
            # Se acomoda todo de una vez antes de volver a pintar: sin esto una
            # pestaña de paneles vieja se quedaba dibujada un instante.
            m.layout().invalidate()
            m.layout().activate()
            self._hide_stale_tab_bars()
            m.setUpdatesEnabled(True)
            m.update()
        self.current = nombre
        self.bar.set_current(nombre)
        self._refresh_actions()
        self._remember()
        self.changed.emit(nombre)
        return True

    def _hide_stale_tab_bars(self) -> None:
        """Esconde las pestañas de grupos de paneles que ya no existen.

        Al deshacerse un grupo (Proyecto | Efectos, por ejemplo) Qt deja su
        barra de pestañas viva y dibujada donde estaba, encima de lo que
        quedó. Una barra solo vale si hay un grupo de paneles visibles con
        esos mismos títulos y la barra cae junto a ellos.
        """
        from PySide6.QtCore import QRect
        from PySide6.QtWidgets import QTabBar

        m = self.main
        grupos: list[tuple[frozenset, QRect]] = []
        for dock in self._docks().values():
            if dock.isHidden() or dock.isFloating():
                continue
            vecinos = [d for d in m.tabifiedDockWidgets(dock) if not d.isHidden()]
            if not vecinos:
                continue
            miembros = [dock, *vecinos]
            caja = QRect()
            for d in miembros:
                caja = caja.united(d.geometry())
            grupos.append((frozenset(d.windowTitle() for d in miembros),
                           caja.adjusted(-8, -48, 8, 48)))
        for barra in m.findChildren(QTabBar, options=Qt.FindDirectChildrenOnly):
            textos = frozenset(barra.tabText(i) for i in range(barra.count()))
            usada = any(textos == titulos and caja.contains(barra.geometry().center())
                        for titulos, caja in grupos)
            if not usada and barra.isVisible():
                barra.hide()

    def reset(self) -> bool:
        """Restablecer al diseño guardado: lo último que guardó el usuario, o el de fábrica."""
        return self.apply(self.current)

    def save_current(self) -> None:
        self._saved[self.current] = self._capture()
        self._remember()

    def save_as(self, nombre: str) -> bool:
        nombre = nombre.strip()
        if not nombre or nombre in self.names:
            return False
        self.names.append(nombre)
        self._saved[nombre] = self._capture()
        self.current = nombre
        self._remember()
        self._rebuild()
        return True

    def edit(self, rows: list[tuple[str, str]], restore_factory: bool = False) -> None:
        """Aplica lo del diálogo: `rows` = [(nombre de antes, nombre nuevo)] en orden.

        Con `restore_factory`, los seis de fábrica vuelven a su diseño original
        (se olvida lo que el usuario había guardado en ellos).
        """
        if not rows:
            return
        if restore_factory:
            self._saved = {n: f for n, f in self._saved.items() if n not in FACTORY}
        nuevos = {}
        for antes, ahora in rows:
            if restore_factory and ahora in FACTORY:
                continue
            if antes in self._saved:
                nuevos[ahora] = self._saved[antes]
            elif antes in SPECS and ahora != antes:
                # Un espacio de fábrica renombrado se queda con su diseño de fábrica.
                nuevos[ahora] = self._factory(antes)
        self._saved = nuevos
        for antes, ahora in rows:
            if antes == self.current:
                self.current = ahora
        self.names = [ahora for _, ahora in rows]
        if self.current not in self.names:
            self.current = self.names[0]
        self._remember()
        self._rebuild()

    def _remember(self) -> None:
        save_settings({"espacios": {
            "orden": list(self.names), "actual": self.current, "guardados": self._saved}})

    def _rebuild(self) -> None:
        self.bar.set_names(self.names, self.current)
        self._refresh_actions()

    # --- menú Ventana ---------------------------------------------------

    def build_menu(self, menu) -> None:
        """Ventana → Espacios de trabajo, con los seis atajos Alt+Mayús+1…6."""
        m = self.main
        sub = menu.addMenu("&Espacios de trabajo")
        self.actions = []
        for numero in range(1, SHORTCUT_COUNT + 1):
            accion = m._action(sub, f"Espacio {numero}", f"ventana.espacio_{numero}",
                               lambda _=False, i=numero - 1: self._go_index(i))
            accion.setCheckable(True)
            self.actions.append(accion)
        sub.addSeparator()
        self.menu_actions = {
            "reset": m._action(sub, "&Restablecer al diseño guardado", None, self.reset),
            "save": m._action(sub, "&Guardar los cambios en este espacio", None,
                              self._save_current_with_message),
            "save_as": m._action(sub, "Guardar &como espacio nuevo…", None, self._ask_save_as),
            "edit": m._action(sub, "&Editar espacios…", None, self._open_edit),
        }
        self._refresh_actions()

    def _go_index(self, i: int) -> None:
        if i < len(self.names):
            self.apply(self.names[i])

    def _refresh_actions(self) -> None:
        for i, accion in enumerate(self.actions):
            existe = i < len(self.names)
            accion.setVisible(existe)
            if existe:
                accion.setText(self.names[i])
                accion.setChecked(self.names[i] == self.current)

    def _save_current_with_message(self) -> None:
        self.save_current()
        self.main.statusBar().showMessage(
            f"Cambios guardados en el espacio «{self.current}».", 4000)

    def _ask_save_as(self) -> None:
        nombre, ok = QInputDialog.getText(self.main, "Guardar como espacio nuevo",
                                          "Nombre del espacio:")
        if not ok or not nombre.strip():
            return
        if not self.save_as(nombre):
            QMessageBox.information(self.main, "Espacios de trabajo",
                                    "Ya hay un espacio con ese nombre.")
            return
        self.main.statusBar().showMessage(f"Espacio «{nombre.strip()}» guardado.", 4000)

    def _open_edit(self) -> None:
        dialogo = EditDialog(self.main, self.names)
        if dialogo.exec() == QDialog.Accepted:
            self.edit(dialogo.result_rows(), dialogo.restore_requested)

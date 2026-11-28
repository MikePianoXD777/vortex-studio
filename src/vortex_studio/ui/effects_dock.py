"""El panel Efectos, como el de Premiere: un árbol de carpetas con buscador.

- **Transiciones de video**: Disolver, Empujar y deslizar, Barrido, Iris,
  Zoom y Movimiento. Cada una con una miniatura que se anima al pasar el
  mouse por encima.
- **Transiciones de audio**: fundido cruzado de potencia o de ganancia
  constante.
- **Efectos de video**: los plugins de `model/plugins.py`.

Se aplica con doble clic (en el corte seleccionado o el más cercano al
playhead), con clic derecho o **arrastrando** sobre el timeline. El panel no
edita nada: solo avisa con señales y la ventana principal es la que cambia el
proyecto.
"""

from __future__ import annotations

import unicodedata

import numpy as np
from PySide6.QtCore import QByteArray, QMimeData, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QDockWidget,
    QLineEdit,
    QMenu,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from vortex_studio.model import transitions as tr
from vortex_studio.ui import theme

ICON_W, ICON_H = 56, 32
ANIM_FRAMES = 14
ANIM_MS = 55

ROLE_KIND = Qt.UserRole          # tipo de transición, o id del plugin
ROLE_AUDIO = Qt.UserRole + 1     # True si es transición de audio
ROLE_PLUGIN = Qt.UserRole + 2    # True si es un plugin
ROLE_DIR = Qt.UserRole + 3

_DEFAULT_MARK = "  ★"


def _plain(texto: str) -> str:
    """Minúsculas y sin acentos, para que «helice» encuentre «hélice»."""
    base = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in base if unicodedata.category(c) != "Mn")


def _sample_pair() -> tuple[np.ndarray, np.ndarray]:
    """Dos cuadros de muestra para las miniaturas: uno cálido y otro frío, con formas."""
    y = np.linspace(0, 1, ICON_H, dtype=np.float32)[:, None]
    x = np.linspace(0, 1, ICON_W, dtype=np.float32)[None, :]
    a = np.empty((ICON_H, ICON_W, 3), np.uint8)
    a[..., 0] = 235 - 50 * y
    a[..., 1] = 150 - 70 * x
    a[..., 2] = 60
    b = np.empty((ICON_H, ICON_W, 3), np.uint8)
    b[..., 0] = 40 + 30 * x
    b[..., 1] = 110 + 60 * y
    b[..., 2] = 235 - 40 * x
    # Una marca distinta en cada uno para que se note el movimiento.
    a[10:22, 8:20] = (255, 235, 200)
    b[8:24, 36:48] = (20, 40, 110)
    return np.ascontiguousarray(a), np.ascontiguousarray(b)


def _pixmap(arr: np.ndarray) -> QPixmap:
    h, w = arr.shape[:2]
    img = QImage(np.ascontiguousarray(arr).data, w, h, w * 3, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(img)


class _Tree(QTreeWidget):
    """El árbol, con arrastre propio: lleva el tipo y la dirección de la transición."""

    def mimeData(self, items) -> QMimeData:
        datos = QMimeData()
        for item in items:
            kind = item.data(0, ROLE_KIND)
            if kind is None or item.data(0, ROLE_PLUGIN):
                continue
            audio = bool(item.data(0, ROLE_AUDIO))
            datos.setData(tr.TRANSITION_MIME, QByteArray(
                tr.encode_drag(kind, item.data(0, ROLE_DIR) or "", audio)))
            datos.setText(kind)
            break
        return datos

    def mimeTypes(self) -> list[str]:
        return [tr.TRANSITION_MIME]


class EffectsDock(QDockWidget):
    """Panel acoplable Efectos. Ver el docstring del módulo."""

    apply_requested = Signal(str, str, bool)     # tipo, dirección, ¿audio?
    default_requested = Signal(str, str, bool)   # lo mismo: «Establecer como por defecto»
    plugin_requested = Signal(str)               # id del plugin, al clip seleccionado

    def __init__(self) -> None:
        super().__init__("Efectos")
        self.setObjectName("panel_de_efectos")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable
                         | QDockWidget.DockWidgetClosable)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar efectos y transiciones…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)

        self.tree = _Tree()
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(ICON_W, ICON_H))
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(False)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QTreeWidget.DragOnly)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.setMouseTracking(True)
        self.tree.setEditTriggers(QTreeWidget.NoEditTriggers)
        self.tree.itemDoubleClicked.connect(self._double_clicked)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemEntered.connect(self._hover)
        self.tree.viewport().installEventFilter(self)

        cuerpo = QWidget()
        capa = QVBoxLayout(cuerpo)
        capa.setContentsMargins(8, 8, 8, 8)
        capa.setSpacing(6)
        capa.addWidget(self.search)
        capa.addWidget(self.tree, 1)
        self.setWidget(cuerpo)

        self._sample = _sample_pair()
        self._icons: dict[tuple[str, str], list[QPixmap]] = {}
        self._hovered: QTreeWidgetItem | None = None
        self._frame = 0
        self._timer = QTimer(self)
        self._timer.setInterval(ANIM_MS)
        self._timer.timeout.connect(self._tick)
        self._default_video = tr.CROSS
        self._default_audio = tr.AUDIO_CONSTANT_POWER
        self._leaves: list[QTreeWidgetItem] = []

        self._build()

    # --- construcción ----------------------------------------------------

    def _folder(self, parent, texto: str) -> QTreeWidgetItem:
        carpeta = QTreeWidgetItem(parent, [texto])
        fuente = QFont(carpeta.font(0))
        fuente.setBold(True)
        carpeta.setFont(0, fuente)
        carpeta.setFlags(Qt.ItemIsEnabled)
        return carpeta

    def _leaf(self, parent, texto: str, kind: str, direction: str = "",
              audio: bool = False, plugin: bool = False) -> QTreeWidgetItem:
        hoja = QTreeWidgetItem(parent, [texto])
        hoja.setData(0, ROLE_KIND, kind)
        hoja.setData(0, ROLE_AUDIO, audio)
        hoja.setData(0, ROLE_PLUGIN, plugin)
        hoja.setData(0, ROLE_DIR, direction)
        hoja.setData(0, Qt.UserRole + 4, texto)
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if not plugin:
            flags |= Qt.ItemIsDragEnabled
        hoja.setFlags(flags)
        self._leaves.append(hoja)
        return hoja

    def _build(self) -> None:
        self.tree.clear()
        self._leaves = []
        video = self._folder(self.tree, "Transiciones de video")
        for nombre, tipos in tr.VIDEO_FOLDERS:
            carpeta = self._folder(video, nombre)
            for kind in tipos:
                hoja = self._leaf(carpeta, kind, kind, tr.default_direction(kind))
                hoja.setToolTip(0, self._tip(kind))
                self._set_icon(hoja, kind, tr.default_direction(kind), None)
        audio = self._folder(self.tree, "Transiciones de audio")
        carpeta = self._folder(audio, "Fundido cruzado")
        for kind in tr.AUDIO_KINDS:
            hoja = self._leaf(carpeta, kind, kind, "", audio=True)
            hoja.setToolTip(0, "Potencia constante: suena parejo todo el cruce (la de siempre). "
                               "Ganancia constante: rampa recta, como el fundido simple."
                            if kind == tr.AUDIO_CONSTANT_POWER else
                            "Ganancia constante: rampa recta de volumen; en medio baja unos 3 dB.")
        efectos = self._folder(self.tree, "Efectos de video")
        self._plugin_folder = efectos
        self.reload_plugins()
        self.tree.expandToDepth(0)
        self._refresh_marks()

    def reload_plugins(self) -> None:
        """Vuelve a llenar «Efectos de video» con los plugins que hay ahora."""
        from vortex_studio.model import plugins

        carpeta = self._plugin_folder
        for hijo in list(carpeta.takeChildren()):
            if hijo in self._leaves:
                self._leaves.remove(hijo)
        catalogo = plugins.catalog()[0]
        for plugin in sorted(catalogo.values(), key=lambda p: p.name):
            hoja = self._leaf(carpeta, plugin.name, plugin.id, plugin=True)
            hoja.setToolTip(0, f"Doble clic: aplicarlo al clip seleccionado ({plugin.source})")
        self.filter(self.search.text())

    @staticmethod
    def _tip(kind: str) -> str:
        return {
            tr.CROSS: "Mezcla los dos clips.",
            tr.DIP_BLACK: "El clip se funde a negro y de ahí sale el siguiente.",
            tr.DIP_WHITE: "El clip se funde a blanco y de ahí sale el siguiente.",
            tr.PUSH: "El clip nuevo empuja al anterior fuera del cuadro. 4 direcciones.",
            tr.SLIDE: "El clip nuevo se desliza encima del anterior. 4 direcciones.",
            tr.WIPE: "Un borde suave descubre el clip nuevo. 4 direcciones.",
            tr.IRIS: "El clip nuevo se abre desde el centro: círculo o rombo.",
            tr.ZOOM: "Acerca el clip anterior y llega el nuevo acercado.",
            tr.BLUR_CROSS: "Los dos se desenfocan en el cruce.",
            tr.SPIN: "Los dos giran al cruzarse.",
            tr.CLOCK: "Un barrido como las manecillas del reloj.",
            tr.FILM: "Mezcla en luz, como el celuloide: no hunde las sombras.",
            tr.FLASH: "Cruce rápido con un destello blanco en el corte.",
        }.get(kind, "")

    # --- miniaturas ------------------------------------------------------

    def _frames(self, kind: str, direction: str) -> list[QPixmap]:
        clave = (kind, direction)
        marcos = self._icons.get(clave)
        if marcos is None:
            from vortex_studio.ui import transition_fx as fx

            a, b = self._sample
            marcos = []
            for i in range(ANIM_FRAMES + 1):
                p = i / ANIM_FRAMES
                marcos.append(_pixmap(fx.render(kind, direction, a, b, p)
                                      if kind in tr.FX_KINDS else _mix_icon(kind, a, b, p)))
            self._icons[clave] = marcos
        return marcos

    def _set_icon(self, item, kind: str, direction: str, frame: int | None) -> None:
        marcos = self._frames(kind, direction)
        item.setIcon(0, QIcon(marcos[len(marcos) // 2 if frame is None else frame]))

    def _hover(self, item, _col=0) -> None:
        if item is self._hovered:
            return
        self._rest()
        kind = item.data(0, ROLE_KIND)
        if kind is None or item.data(0, ROLE_PLUGIN) or item.data(0, ROLE_AUDIO):
            return
        self._hovered = item
        self._frame = 0
        self._timer.start()

    def _rest(self) -> None:
        self._timer.stop()
        if self._hovered is not None:
            self._set_icon(self._hovered, self._hovered.data(0, ROLE_KIND),
                           self._hovered.data(0, ROLE_DIR) or "", None)
        self._hovered = None

    def _tick(self) -> None:
        if self._hovered is None:
            self._timer.stop()
            return
        marcos = self._frames(self._hovered.data(0, ROLE_KIND), self._hovered.data(0, ROLE_DIR) or "")
        self._hovered.setIcon(0, QIcon(marcos[self._frame % len(marcos)]))
        self._frame += 1
        if self._frame >= len(marcos) + 4:      # un respiro al llegar al final
            self._frame = 0

    def eventFilter(self, obj, event) -> bool:
        from PySide6.QtCore import QEvent

        if obj is self.tree.viewport() and event.type() == QEvent.Leave:
            self._rest()
        return super().eventFilter(obj, event)

    # --- por defecto -----------------------------------------------------

    def set_defaults(self, video: str, audio: str) -> None:
        self._default_video, self._default_audio = video, audio
        self._refresh_marks()

    def _refresh_marks(self) -> None:
        for hoja in self._leaves:
            base = hoja.data(0, Qt.UserRole + 4)
            kind = hoja.data(0, ROLE_KIND)
            es_def = (not hoja.data(0, ROLE_PLUGIN)
                      and kind == (self._default_audio if hoja.data(0, ROLE_AUDIO)
                                   else self._default_video))
            hoja.setText(0, base + (_DEFAULT_MARK if es_def else ""))

    # --- buscador --------------------------------------------------------

    def filter(self, texto: str) -> None:
        """Deja solo lo que coincide; las carpetas con coincidencias se abren."""
        aguja = _plain(texto.strip())

        def visita(item) -> bool:
            if item.childCount() == 0:
                visible = (not aguja or aguja in _plain(item.data(0, Qt.UserRole + 4) or item.text(0)))
                item.setHidden(not visible)
                return visible
            alguno = False
            propia = bool(aguja) and aguja in _plain(item.text(0))
            for i in range(item.childCount()):
                hijo = item.child(i)
                if propia:                  # el nombre de la carpeta coincide: sale entera
                    self._show_all(hijo)
                    alguno = True
                elif visita(hijo):
                    alguno = True
            item.setHidden(not alguno)
            if aguja and alguno:
                item.setExpanded(True)
            return alguno

        for i in range(self.tree.topLevelItemCount()):
            visita(self.tree.topLevelItem(i))
        if not aguja:
            self.tree.collapseAll()
            self.tree.expandToDepth(0)

    def _show_all(self, item) -> None:
        item.setHidden(False)
        for i in range(item.childCount()):
            self._show_all(item.child(i))

    # --- acciones --------------------------------------------------------

    def _double_clicked(self, item, _col=0) -> None:
        kind = item.data(0, ROLE_KIND)
        if kind is None:
            return
        if item.data(0, ROLE_PLUGIN):
            self.plugin_requested.emit(kind)
        else:
            self.apply_requested.emit(kind, item.data(0, ROLE_DIR) or "",
                                      bool(item.data(0, ROLE_AUDIO)))

    def _menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        if item is None or item.data(0, ROLE_KIND) is None:
            return
        kind = item.data(0, ROLE_KIND)
        menu = QMenu(self)
        if item.data(0, ROLE_PLUGIN):
            menu.addAction("Aplicar al clip seleccionado",
                           lambda: self.plugin_requested.emit(kind))
        else:
            audio = bool(item.data(0, ROLE_AUDIO))
            menu.addAction("Aplicar a la transición seleccionada o más cercana",
                           lambda: self.apply_requested.emit(kind, item.data(0, ROLE_DIR) or "", audio))
            opciones = tr.directions_of(kind)
            if opciones:
                sub = menu.addMenu("Aplicar con dirección")
                for d in opciones:
                    sub.addAction(d.capitalize(), lambda d=d: self.apply_requested.emit(kind, d, False))
            menu.addSeparator()
            menu.addAction("Establecer como transición por defecto",
                           lambda: self.default_requested.emit(kind, item.data(0, ROLE_DIR) or "", audio))
        menu.exec(self.tree.viewport().mapToGlobal(pos))


def _mix_icon(kind: str, a: np.ndarray, b: np.ndarray, p: float) -> np.ndarray:
    """Miniatura de las transiciones de siempre (cruzada, a negro, a blanco)."""
    color = {tr.DIP_BLACK: 0, tr.DIP_WHITE: 255}.get(kind)
    if color is None:
        w = p
        return (a.astype(np.float32) * (1 - w) + b.astype(np.float32) * w).astype(np.uint8)
    base = a if p < 0.5 else b
    k = (p * 2) if p < 0.5 else (1 - p) * 2
    return (base.astype(np.float32) * (1 - k) + color * k).astype(np.uint8)

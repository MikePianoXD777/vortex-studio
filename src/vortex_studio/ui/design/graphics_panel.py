"""«Gráficos esenciales»: el panel del editor de video para poner gráficos
animados y cambiarles el texto sin abrir la composición.

Como el de Premiere, tiene dos pestañas. **Examinar** son las plantillas (las
de fábrica, las propias y las composiciones del proyecto): un clic y entran a
la secuencia. **Editar** muestra lo que se puede cambiar del gráfico elegido
en el timeline: textos, colores, fuente y tamaño. Esos cambios son del clip
(`CompClip.overrides`), no de la composición: dos clips de la misma plantilla
pueden decir cosas distintas, igual que dos MOGRT.

El panel no toca el proyecto: avisa con señales y el puente
(`ui/design/host.py`) hace el cambio por el historial del editor.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDockWidget,
    QDoubleSpinBox,
    QFontComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from vortex_studio.design import link, templates
from vortex_studio.photo.document import KIND_SHAPE, KIND_TEXT
from vortex_studio.ui import theme
from vortex_studio.ui.design.panels import TemplatesPanel
from vortex_studio.ui.photo.controls import ColorButton, Segmented, muted
from vortex_studio.ui.photo.panels import _subtitle, scrolled


class EssentialGraphics(QDockWidget):
    template_chosen = Signal(object)            # una Composition nueva (de plantilla)
    comp_chosen = Signal(str)                   # id de una composición del proyecto
    design_requested = Signal(str)              # abrir Diseño ("" = como esté)
    new_requested = Signal()
    override_changed = Signal(object, str, str, object, bool)   # clip, capa, campo, valor, ¿al historial?
    reset_requested = Signal(object)
    export_requested = Signal(object)

    def __init__(self) -> None:
        super().__init__("Gráficos esenciales")
        self.setObjectName("graficos_esenciales")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable
                         | QDockWidget.DockWidgetClosable)
        self.clip = None
        self.comps: list = []
        self.fields: dict[tuple[str, str], QWidget] = {}
        self._sync = False

        self.tabs = Segmented([("examinar", "Examinar"), ("editar", "Editar")])
        self.tabs.changed.connect(self.show_tab)
        self.stack = QStackedWidget()

        # --- Examinar ---
        self.browser = TemplatesPanel("", "Un clic y entra a la secuencia, donde está el cursor.")
        self.browser.chosen.connect(self.template_chosen)
        self.project_box = QWidget()
        self._project_lay = QVBoxLayout(self.project_box)
        self._project_lay.setContentsMargins(14, 4, 14, 8)
        self._project_lay.setSpacing(4)
        self.btn_new = QPushButton("Crear un gráfico en Diseño")
        self.btn_new.setObjectName("primario")
        self.btn_new.setCursor(Qt.PointingHandCursor)
        self.btn_new.clicked.connect(self.new_requested)
        examinar = QWidget()
        el = QVBoxLayout(examinar)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(0)
        pie = QWidget()
        pl = QVBoxLayout(pie)
        pl.setContentsMargins(14, 8, 14, 12)
        pl.addWidget(self.btn_new)
        el.addWidget(self.project_box)
        el.addWidget(self.browser, 1)
        el.addWidget(pie)
        self.stack.addWidget(examinar)

        # --- Editar ---
        self.editor = QWidget()
        self._edit_lay = QVBoxLayout(self.editor)
        self._edit_lay.setContentsMargins(14, 12, 14, 14)
        self._edit_lay.setSpacing(8)
        self.stack.addWidget(scrolled(self.editor))

        cuerpo = QWidget()
        cuerpo.setStyleSheet(theme.WINDOW_STYLE + "\nQPushButton { padding: 6px 8px; }")
        cl = QVBoxLayout(cuerpo)
        cl.setContentsMargins(0, 8, 0, 0)
        cl.setSpacing(6)
        barra = QHBoxLayout()
        barra.setContentsMargins(14, 0, 14, 0)
        barra.addWidget(self.tabs)
        cl.addLayout(barra)
        cl.addWidget(self.stack, 1)
        self.setWidget(cuerpo)
        # 260: lo que pide su fila más ancha (fuente, tamaño y color); 300 empujaba la ventana.
        self.setMinimumWidth(260)
        self.set_clip(None)

    # --- pestañas --------------------------------------------------------------

    def show_tab(self, clave) -> None:
        self.tabs.set_value(clave)
        self.stack.setCurrentIndex(0 if clave == "examinar" else 1)

    # --- Examinar: las composiciones del proyecto --------------------------------

    def set_comps(self, comps: list) -> None:
        self.comps = list(comps)
        _clear(self._project_lay)
        self.comp_buttons: dict[str, QPushButton] = {}
        if not self.comps:
            return
        self._project_lay.addWidget(_subtitle("En este proyecto"))
        for comp in self.comps:
            fila = QHBoxLayout()
            fila.setSpacing(4)
            b = QPushButton(comp.name)
            b.setToolTip("Ponerla en la secuencia")
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, i=comp.id: self.comp_chosen.emit(i))
            editar = QPushButton("Editar")
            editar.setToolTip("Abrirla en Diseño")
            editar.setFixedWidth(64)
            editar.setFocusPolicy(Qt.NoFocus)
            editar.clicked.connect(lambda _=False, i=comp.id: self.design_requested.emit(i))
            fila.addWidget(b, 1)
            fila.addWidget(editar)
            self._project_lay.addLayout(fila)
            self.comp_buttons[comp.id] = b

    def refresh_templates(self) -> None:
        if self.browser._built:        # si nadie lo ha abierto, se arma al abrirlo
            self.browser.rebuild()

    # --- Editar: el gráfico elegido en el timeline ----------------------------------

    def set_clip(self, clip) -> None:
        """Arma los campos del clip (o el aviso de que no hay ninguno)."""
        self.clip = clip
        self.fields = {}
        _clear(self._edit_lay)
        lay = self._edit_lay
        comp = link.get(clip.comp_id) if clip is not None else None
        if clip is None or comp is None:
            lay.addWidget(muted("Elige un gráfico en el timeline para cambiarle el texto, "
                                "los colores y la letra desde aquí."
                                if clip is None else
                                "La composición de este gráfico ya no está en el proyecto."))
            lay.addStretch(1)
            return
        titulo = QLabel(comp.name)
        titulo.setStyleSheet(f"color:{theme.TEXTO}; font-size:14px; font-weight:600;")
        lay.addWidget(titulo)
        self._sync = True
        for cl in templates.editable_layers(comp):
            propios = clip.overrides.get(cl.id, {})
            capa = cl.layer
            lay.addWidget(_subtitle(cl.label or cl.name))
            if cl.kind == KIND_TEXT:
                if not cl.counter.enabled:
                    texto = QLineEdit(str(propios.get("text", capa.text)))
                    texto.setAccessibleName(f"Texto de {cl.name}")
                    texto.textEdited.connect(lambda v, i=cl.id: self._emit(i, "text", v, False))
                    texto.editingFinished.connect(
                        lambda i=cl.id, w=texto: self._emit(i, "text", w.text(), True))
                    lay.addWidget(texto)
                    self.fields[(cl.id, "text")] = texto
                fila = QHBoxLayout()
                fila.setSpacing(6)
                fuente = QFontComboBox()
                # Si no, pide el ancho de la fuente de nombre más largo y se sale del panel.
                fuente.setSizeAdjustPolicy(QFontComboBox.AdjustToMinimumContentsLengthWithIcon)
                fuente.setMinimumContentsLength(8)
                fuente.setMinimumWidth(90)
                fuente.setCurrentFont(str(propios.get("font_family", capa.font_family)))
                fuente.setAccessibleName(f"Fuente de {cl.name}")
                fuente.currentFontChanged.connect(
                    lambda f, i=cl.id: self._emit(i, "font_family", f.family(), True))
                tam = QDoubleSpinBox()
                tam.setRange(4, 2000)
                tam.setDecimals(0)
                tam.setSuffix(" px")
                tam.setKeyboardTracking(False)
                tam.setFixedWidth(84)
                tam.setValue(float(propios.get("font_size", capa.font_size)))
                tam.setAccessibleName(f"Tamaño de {cl.name}")
                tam.valueChanged.connect(lambda v, i=cl.id: self._emit(i, "font_size", float(v), True))
                color = ColorButton(str(propios.get("color", capa.color)), "Color del texto")
                color.changed.connect(lambda v, i=cl.id: self._emit(i, "color", v, True))
                fila.addWidget(fuente, 1)
                fila.addWidget(tam)
                fila.addWidget(color)
                lay.addLayout(fila)
                self.fields[(cl.id, "font_family")] = fuente
                self.fields[(cl.id, "font_size")] = tam
                self.fields[(cl.id, "color")] = color
            elif cl.kind == KIND_SHAPE:
                fila = QHBoxLayout()
                fila.addWidget(muted("Color"), 1)
                color = ColorButton(str(propios.get("fill", capa.fill)), "Color de la forma")
                color.changed.connect(lambda v, i=cl.id: self._emit(i, "fill", v, True))
                fila.addWidget(color)
                lay.addLayout(fila)
                self.fields[(cl.id, "fill")] = color
        self._sync = False
        lay.addSpacing(10)
        abrir = QPushButton("Abrir en Diseño")
        abrir.setToolTip("Edita la composición completa: capas, keyframes y animaciones")
        abrir.clicked.connect(lambda: self.design_requested.emit(clip.comp_id))
        lay.addWidget(abrir)
        self.btn_reset = QPushButton("Restablecer")
        self.btn_reset.setToolTip("Quita los cambios de este clip y vuelve a lo que dice la composición")
        self.btn_reset.setEnabled(bool(clip.overrides))
        self.btn_reset.clicked.connect(lambda: self.reset_requested.emit(clip))
        lay.addWidget(self.btn_reset)
        exportar = QPushButton("Exportar como plantilla")
        exportar.setToolTip("Guarda este gráfico, con tus cambios, en «Mis plantillas»")
        exportar.clicked.connect(lambda: self.export_requested.emit(clip))
        lay.addWidget(exportar)
        lay.addStretch(1)

    def _emit(self, layer_id: str, campo: str, valor, commit: bool) -> None:
        if self._sync or self.clip is None or valor is None:
            return
        self.override_changed.emit(self.clip, layer_id, campo, valor, commit)
        if hasattr(self, "btn_reset"):
            self.btn_reset.setEnabled(True)


def _clear(lay) -> None:
    while lay.count():
        item = lay.takeAt(0)
        if item.widget() is not None:
            item.widget().hide()            # `deleteLater` tarda un ciclo: que no se vea encima
            item.widget().deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())

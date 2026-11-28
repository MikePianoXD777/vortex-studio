"""La fila de herramientas sobre el timeline.

En la 0.6 las herramientas solo vivían en el menú Editar y en el teclado: no
había nada a la vista que dijera "esto es un editor". El diseño de la beta
las pone como píldoras arriba del timeline —Selección, Cortar y Dividir—, y
aquí se suman con el mismo estilo Deslizar, Imán y Enlace.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QToolButton, QWidget

from vortex_studio.ui import theme
from vortex_studio.ui.timeline import (
    TOOL_HAND,
    TOOL_RAZOR,
    TOOL_RIPPLE,
    TOOL_ROLL,
    TOOL_SELECT,
    TOOL_SLIDE,
    TOOL_SLIP,
    TOOL_STRETCH,
    TOOL_TRACK_FWD,
    TOOL_ZOOM,
)
from vortex_studio.ui.widgets import make_icon

# La barra de herramientas de Premiere, en su orden y con sus teclas. Solo
# ícono, como allá: con texto no caben, y quien viene de Premiere las conoce
# por la figura. El nombre y la tecla van en la ayuda al pasar el mouse.
TOOLS = (
    (TOOL_SELECT, "seleccion", "Selección: seleccionar, mover y recortar  ·  V"),
    (TOOL_TRACK_FWD, "adelante",
     "Selección de pista hacia adelante: todo lo que sigue  ·  A  (Mayús+clic: solo esa pista)"),
    (TOOL_RIPPLE, "ripple", "Edición de rizo (ripple): recorta y recorre lo de después  ·  B"),
    (TOOL_ROLL, "rolling", "Edición rodante (rolling): mueve el corte entre dos clips  ·  N"),
    (TOOL_STRETCH, "velocidad", "Ajuste de velocidad: estira el clip cambiando su velocidad  ·  R"),
    (TOOL_RAZOR, "navaja", "Cuchilla: el clic corta el clip ahí (Mayús: todas las pistas)  ·  C"),
    (TOOL_SLIP, "deslizar", "Desplazar (slip): mueve el contenido sin mover el clip  ·  Y"),
    (TOOL_SLIDE, "slide", "Deslizar (slide): mueve el clip entre sus vecinos  ·  U"),
    (TOOL_HAND, "mano", "Mano: arrastra para recorrer el timeline  ·  H"),
    (TOOL_ZOOM, "zoom", "Zoom: clic acerca, Alt+clic aleja  ·  Z"),
)


class TimelineTools(QWidget):
    tool_chosen = Signal(str)
    split_requested = Signal()
    snap_toggled = Signal(bool)
    link_toggled = Signal(bool)
    zoom_in = Signal()
    zoom_out = Signal()
    zoom_fit = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(theme.PILL_STYLE)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.tool_buttons: dict[str, QToolButton] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(2)
        # El mínimo lo decide `minimumSizeHint` (con los botones compactos), no el layout.
        layout.setSizeConstraint(QHBoxLayout.SetNoConstraint)

        for tool, icono, tip in TOOLS:
            layout.addWidget(self._tool(tool, icono, tip))

        layout.addSpacing(6)
        self.split_button = self._pill("Dividir", "dividir",
                                       "Agregar edición: corta lo seleccionado en el playhead  ·  Ctrl+K")
        self.split_button.clicked.connect(self.split_requested.emit)
        layout.addWidget(self.split_button)

        separador = QWidget()
        separador.setFixedSize(1, 16)
        separador.setStyleSheet(f"background:{theme.BORDE_FUERTE};")
        layout.addSpacing(6)
        layout.addWidget(separador)
        layout.addSpacing(6)

        self.snap_button = self._pill("Imán", "iman", "Ajustar (imán): pegar a cortes, marcas y playhead  ·  S")
        self.snap_button.setCheckable(True)
        self.snap_button.setChecked(True)
        self.snap_button.toggled.connect(self.snap_toggled.emit)
        layout.addWidget(self.snap_button)

        self.link_button = self._pill("Enlace", "enlace",
                                      "Selección enlazada: video y su audio se mueven juntos")
        self.link_button.setCheckable(True)
        self.link_button.setChecked(True)
        self.link_button.toggled.connect(self.link_toggled.emit)
        layout.addWidget(self.link_button)

        layout.addStretch(1)
        self.count = QLabel("")
        self.count.setStyleSheet(
            f"color:{theme.MUY_TENUE}; font-family:{theme.MONO}; font-size:11px;")
        # Puede encogerse (se corta) para no forzar el ancho mínimo de la ventana.
        self.count.setMinimumWidth(1)
        self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        layout.addWidget(self.count)
        layout.addSpacing(10)

        # Zoom a la vista: antes solo existía Ctrl + rueda y Shift+Z, y nada
        # en pantalla decía que el timeline se podía acercar. Las teclas son
        # las de `ver.alejar` y `ver.acercar`: el de acercar decía «+», y con
        # «+» —tecla propia en el teclado latinoamericano— no pasaba nada.
        self.zoom_out_button = self._icon_pill("menos", "Alejar el timeline  ·  -")
        self.zoom_out_button.clicked.connect(self.zoom_out.emit)
        self.zoom_in_button = self._icon_pill("mas", "Acercar el timeline  ·  =")
        self.zoom_in_button.clicked.connect(self.zoom_in.emit)
        self.fit_button = self._icon_pill("ajustar", "Que quepa toda la secuencia  ·  Shift+Z")
        self.fit_button.clicked.connect(self.zoom_fit.emit)
        for boton in (self.zoom_out_button, self.zoom_in_button, self.fit_button):
            layout.addWidget(boton)

        self._group.idClicked.connect(self._chosen)
        self.set_tool(TOOL_SELECT)
        # Con poco espacio, Dividir, Imán y Enlace se quedan solo con su ícono
        # (el texto sigue en el tooltip). Si no, esta fila sola pedía ~790 px
        # y, sumada a los paneles, sacaba la ventana de una pantalla de 1920.
        self._pills = (self.split_button, self.snap_button, self.link_button)
        self._compact = False

    def _set_compact(self, compacto: bool) -> None:
        if compacto == self._compact:
            return
        self._compact = compacto
        estilo = Qt.ToolButtonIconOnly if compacto else Qt.ToolButtonTextBesideIcon
        for boton in self._pills:
            boton.setToolButtonStyle(estilo)
        self.updateGeometry()

    def _text_width(self) -> int:
        """Lo que agrega el texto de Dividir, Imán y Enlace junto a su ícono."""
        return sum(b.fontMetrics().horizontalAdvance(b.text()) + 6 for b in self._pills)

    def _full_width(self) -> int:
        """Lo que pide la fila con el texto de los tres botones."""
        minimo = self.layout().minimumSize().width()
        return minimo + self._text_width() if self._compact else minimo

    def minimumSizeHint(self) -> QSize:
        base = super().minimumSizeHint()
        if self._compact:
            return base
        return QSize(max(0, base.width() - self._text_width()), base.height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._set_compact(self.width() < self._full_width())

    def _pill(self, texto: str, icono: str, tip: str) -> QToolButton:
        boton = QToolButton()
        boton.setText(texto)
        boton.setIcon(make_icon(icono, theme.TENUE, 14))
        boton.setIconSize(QSize(14, 14))
        boton.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        boton.setToolTip(tip)
        boton.setCursor(Qt.PointingHandCursor)
        boton.setFocusPolicy(Qt.NoFocus)
        return boton

    def _icon_pill(self, icono: str, tip: str) -> QToolButton:
        boton = self._pill("", icono, tip)
        boton.setToolButtonStyle(Qt.ToolButtonIconOnly)
        boton.setStyleSheet("QToolButton { padding: 5px 7px; }")
        return boton

    def _tool(self, tool: str, icono: str, tip: str) -> QToolButton:
        boton = self._icon_pill(icono, tip)
        boton.setCheckable(True)
        self._group.addButton(boton, len(self.tool_buttons))
        self.tool_buttons[tool] = boton
        return boton

    def _chosen(self, indice: int) -> None:
        self.tool_chosen.emit(list(self.tool_buttons)[indice])

    def set_tool(self, tool: str) -> None:
        boton = self.tool_buttons.get(tool)
        if boton is not None and not boton.isChecked():
            boton.setChecked(True)

    def set_snapping(self, encendido: bool) -> None:
        """Lo cambió la tecla S: la píldora sigue al estado sin volver a avisar."""
        if self.snap_button.isChecked() != encendido:
            self.snap_button.blockSignals(True)
            self.snap_button.setChecked(encendido)
            self.snap_button.blockSignals(False)

    def set_count(self, piezas: int) -> None:
        self.count.setText(f"{piezas} elemento{'s' if piezas != 1 else ''}")

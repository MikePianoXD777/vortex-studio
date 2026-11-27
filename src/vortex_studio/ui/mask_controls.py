"""Controles de las máscaras de pluma: lista, modo, calado, opacidad, expansión.

Un widget suelto (`MaskPathControls`) para que lo meta cualquier panel: hoy
vive en la pestaña Máscara y el panel «Controles de efectos» puede usarlo
igual, solo con `set_target(elemento, instante)`. No sabe de la ventana
principal: avisa con señales.

- `changed`: se movió un deslizador (el panel que lo aloja lo registra en el
  historial cuando el usuario suelta, igual que los demás deslizadores);
- `committed(texto)`: una decisión de una vez (modo, invertir, borrar…): un
  paso de deshacer;
- `pen_toggled(bool)`: el botón de la Pluma;
- `selected(int)`: otra máscara elegida en la lista.

Las unidades son las de Premiere: calado y expansión en pixeles (de una
secuencia de 1080 de alto: se guardan como fracción del alto, así que valen
igual en cualquier resolución), opacidad en por ciento.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from vortex_studio.model.mask import MODES
from vortex_studio.ui import theme
from vortex_studio.ui.widgets import SliderRow

REF = 1080.0        # los pixeles de los deslizadores se miden contra esta altura


class MaskPathControls(QWidget):
    changed = Signal()
    committed = Signal(str)
    pen_toggled = Signal(bool)
    selected = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._item = None
        self._local = 0.0
        self._loading = False

        self._pen = QPushButton("Pluma (P)")
        self._pen.setCheckable(True)
        self._pen.setToolTip(
            "Dibuja una máscara libre sobre el monitor: clic = vértice, clic y arrastre = "
            "curva, clic en el primer vértice = cerrar. Alt+clic cambia esquina/curva, "
            "Ctrl+clic en un tramo agrega un vértice, Supr borra el vértice.")
        self._pen.toggled.connect(self.pen_toggled)
        self._delete = QPushButton("Borrar")
        self._delete.clicked.connect(self._remove)

        self._list = QListWidget()
        self._list.setMaximumHeight(92)
        self._list.currentRowChanged.connect(self._row_changed)

        self._mode = QComboBox()
        self._mode.addItems(MODES)
        self._mode.setToolTip("Cómo se combina con las máscaras de arriba")
        self._mode.currentTextChanged.connect(self._mode_changed)

        self._feather = SliderRow("Calado", 0, 540, 10, suffix=" px")
        self._opacity = SliderRow("Opacidad", 0, 100, 100, suffix=" %")
        self._expansion = SliderRow("Expansión", -300, 300, 0, suffix=" px")
        for fila in (self._feather, self._opacity, self._expansion):
            fila.changed.connect(self._slider_changed)

        self._invert = QCheckBox("Invertir")
        self._invert.toggled.connect(self._invert_changed)
        self._animate = QCheckBox("Animar el trazado")
        self._animate.setToolTip(
            "Como el cronómetro de «Trazado de la máscara» en Premiere: deja un "
            "keyframe aquí, y cada cambio de la forma en otro instante pone otro.")
        self._animate.toggled.connect(self._animate_changed)

        self._hint = QLabel("")
        self._hint.setWordWrap(True)
        self._hint.setStyleSheet(f"color:{theme.MUY_TENUE}; font-size:10px;")

        botones = QHBoxLayout()
        botones.addWidget(self._pen, 1)
        botones.addWidget(self._delete)
        capa = QVBoxLayout(self)
        capa.setContentsMargins(0, 0, 0, 0)
        capa.setSpacing(4)
        capa.addLayout(botones)
        capa.addWidget(self._list)
        capa.addWidget(self._mode)
        for w in (self._feather, self._opacity, self._expansion, self._invert,
                  self._animate, self._hint):
            capa.addWidget(w)
        self.set_target(None, 0.0)

    # --- estado -------------------------------------------------------------

    @property
    def paths(self) -> list:
        return self._item.mask.paths if self._item is not None else []

    @property
    def current(self):
        fila = self._list.currentRow()
        return self.paths[fila] if 0 <= fila < len(self.paths) else None

    def set_target(self, item, local: float = 0.0, index: int | None = None) -> None:
        """Apunta a un clip, imagen o capa de ajuste (cualquier cosa con `mask`)."""
        self._item = item if item is not None and hasattr(item, "mask") else None
        self._local = local
        self._loading = True
        fila = self._list.currentRow() if index is None else index
        self._list.clear()
        for p in self.paths:
            self._list.addItem(p.name + ("" if p.closed else "  (sin cerrar)"))
        if self.paths:
            self._list.setCurrentRow(max(0, min(fila, len(self.paths) - 1)))
        self._loading = False
        self._load_current()

    def select(self, index: int) -> None:
        self._loading = True
        if 0 <= index < self._list.count():
            self._list.setCurrentRow(index)
        else:
            self._list.setCurrentRow(-1)
        self._loading = False
        self._load_current()

    def set_pen_active(self, on: bool) -> None:
        self._pen.blockSignals(True)
        self._pen.setChecked(on)
        self._pen.blockSignals(False)

    def _load_current(self) -> None:
        p = self.current
        activo = self._item is not None
        self._pen.setEnabled(activo)
        for w in (self._delete, self._mode, self._feather, self._opacity,
                  self._expansion, self._invert, self._animate):
            w.setEnabled(p is not None)
        self._list.setEnabled(activo)
        self._loading = True
        if p is not None:
            self._mode.setCurrentText(p.mode)
            self._feather.set_value(round(p.feather * REF))
            self._opacity.set_value(round(p.opacity * 100))
            self._expansion.set_value(round(p.expansion * REF))
            self._invert.setChecked(p.invert)
            self._animate.setChecked(p.is_animated)
        self._loading = False
        self._hint.setText(
            "" if self.paths else
            "Elige la Pluma y haz clic sobre el monitor para dibujar una máscara libre.")

    # --- edición ------------------------------------------------------------

    def _row_changed(self, fila: int) -> None:
        if self._loading:
            return
        self._load_current()
        self.selected.emit(fila)

    def _slider_changed(self, _=None) -> None:
        p = self.current
        if p is None or self._loading:
            return
        p.feather = self._feather.value() / REF
        p.opacity = self._opacity.value() / 100.0
        p.expansion = self._expansion.value() / REF
        self.changed.emit()

    def _mode_changed(self, texto: str) -> None:
        p = self.current
        if p is None or self._loading:
            return
        p.mode = texto
        self.committed.emit(f"Máscara: {texto.lower()}")

    def _invert_changed(self, on: bool) -> None:
        p = self.current
        if p is None or self._loading:
            return
        p.invert = on
        self.committed.emit("Invertir máscara")

    def _animate_changed(self, on: bool) -> None:
        p = self.current
        if p is None or self._loading:
            return
        p.set_animated(self._local, on)
        self.committed.emit("Animar el trazado" if on else "Dejar de animar el trazado")

    def _remove(self) -> None:
        fila = self._list.currentRow()
        if self._item is None or not (0 <= fila < len(self.paths)):
            return
        del self._item.mask.paths[fila]
        self.set_target(self._item, self._local, max(0, fila - 1))
        self.committed.emit("Borrar máscara")
        self.selected.emit(self._list.currentRow())

"""El diálogo «Ganancia de audio» (tecla G en Premiere)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QDoubleSpinBox, QLabel, QRadioButton, QVBoxLayout, QGridLayout,
)

from vortex_studio.media import gain
from vortex_studio.ui import theme


class AudioGainDialog(QDialog):
    """Tres maneras de cambiar la ganancia de los clips seleccionados.

    Como los otros diálogos, expone sus valores con métodos para que las
    pruebas no tengan que abrirlo (`exec()` se quedaría esperando un clic).
    """

    def __init__(self, parent, count: int, peak_db_text: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Ganancia de audio")
        self.setMinimumWidth(380)

        aviso = QLabel(f"{count} clip{'s' if count != 1 else ''} seleccionado"
                       f"{'s' if count != 1 else ''}." + (f"  Pico actual: {peak_db_text}" if peak_db_text else ""))
        aviso.setStyleSheet(f"color:{theme.TENUE};")

        self._radios: dict[str, QRadioButton] = {}
        self._values: dict[str, QDoubleSpinBox] = {}
        rejilla = QGridLayout()
        for fila, (modo, texto) in enumerate(gain.MODES.items()):
            radio = QRadioButton(texto)
            caja = QDoubleSpinBox()
            caja.setRange(-96.0, 24.0)
            caja.setDecimals(1)
            caja.setSingleStep(0.5)
            caja.setSuffix(" dB")
            caja.setValue(-1.0 if modo == gain.PEAK else 0.0)
            caja.valueChanged.connect(lambda _v, m=modo: self._radios[m].setChecked(True))
            self._radios[modo], self._values[modo] = radio, caja
            rejilla.addWidget(radio, fila, 0)
            rejilla.addWidget(caja, fila, 1)
        self._radios[gain.PEAK].setChecked(True)

        botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        capas = QVBoxLayout(self)
        capas.addWidget(aviso)
        capas.addLayout(rejilla)
        capas.addWidget(botones)

    def mode(self) -> str:
        return next(m for m, r in self._radios.items() if r.isChecked())

    def value(self) -> float:
        return self._values[self.mode()].value()

    def set_values(self, mode: str, value: float) -> None:
        self._radios[mode].setChecked(True)
        self._values[mode].setValue(value)

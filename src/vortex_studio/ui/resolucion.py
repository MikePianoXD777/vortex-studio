"""Resolución de reproducción del monitor del programa, como en Premiere.

Premiere tiene dos: la de **reproducción** (Completa, 1/2, 1/4, 1/8) y la de
**pausa**. Con el video corriendo se decodifica y compone a una fracción de
los pixeles, y al pausar el cuadro se rehace completo. Aquí igual: el
decodificador (`VideoSource.scale`) reduce el cuadro *antes* del color y de
la conversión a RGB, que es lo caro.

Solo es del preview. Exportar y «Exportar cuadro» siempre van a escala 1.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QWidget

from vortex_studio.ui.settings import load_settings, save_settings
from vortex_studio.ui.transport import COMBO_STYLE

# (texto, divisor)
RESOLUCIONES = (("Completa", 1), ("1/2", 2), ("1/4", 4), ("1/8", 8))
DIVISORES = tuple(d for _, d in RESOLUCIONES)


def valid_scale(valor, defecto: int = 1) -> int:
    """Un divisor permitido; cualquier otra cosa (ajustes dañados) cae al valor por omisión."""
    try:
        valor = int(valor)
    except (TypeError, ValueError):
        return defecto
    return valor if valor in DIVISORES else defecto


def load_scales() -> tuple[int, int]:
    """(reproducción, pausa) guardadas en los ajustes del editor."""
    datos = load_settings()
    return valid_scale(datos.get("res_reproduccion")), valid_scale(datos.get("res_pausa"))


def save_scales(reproduccion: int, pausa: int) -> None:
    save_settings({"res_reproduccion": reproduccion, "res_pausa": pausa})


class ResolutionBar(QWidget):
    """Dos combos chicos para la barra del monitor: reproducción y pausa."""

    changed = Signal(int, int)      # divisor de reproducción, divisor de pausa

    def __init__(self, reproduccion: int = 1, pausa: int = 1,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.play_combo = self._combo(
            "Resolución de reproducción: con el video corriendo se ve a menos pixeles "
            "para ir más fluido. Exportar siempre sale completo.", "")
        self.pause_combo = self._combo(
            "Resolución de pausa: la del cuadro cuando el video está detenido.", "Pausa ")
        self.set_scales(reproduccion, pausa)
        self.play_combo.currentIndexChanged.connect(self._emit)
        self.pause_combo.currentIndexChanged.connect(self._emit)
        caja = QHBoxLayout(self)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.setSpacing(2)
        caja.addWidget(self.play_combo)
        caja.addWidget(self.pause_combo)

    @staticmethod
    def _combo(tip: str, prefijo: str) -> QComboBox:
        combo = QComboBox()
        combo.setStyleSheet(COMBO_STYLE)
        combo.setToolTip(tip)
        combo.setFocusPolicy(Qt.NoFocus)
        combo.setCursor(Qt.PointingHandCursor)
        for texto, divisor in RESOLUCIONES:
            combo.addItem(prefijo + texto, divisor)
        return combo

    def set_scales(self, reproduccion: int, pausa: int) -> None:
        for combo, valor in ((self.play_combo, reproduccion), (self.pause_combo, pausa)):
            combo.blockSignals(True)
            combo.setCurrentIndex(DIVISORES.index(valid_scale(valor)))
            combo.blockSignals(False)

    def scales(self) -> tuple[int, int]:
        return self.play_combo.currentData(), self.pause_combo.currentData()

    def _emit(self, _=None) -> None:
        self.changed.emit(*self.scales())

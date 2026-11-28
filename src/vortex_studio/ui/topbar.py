"""La barra de arriba: marca, menús, datos de la secuencia y Exportar.

Sustituye a la barra de menús de siempre. Exportar va a la vista, en blanco,
porque es el final de todo trabajo y antes había que buscarlo en Archivo.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenuBar, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from vortex_studio.ui import theme


class _Logo(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(20, 20)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.ACENTO))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 5, 5)
        p.end()


class TopBar(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("barraSuperior")

        self.logo = _Logo()
        self.name = QLabel("Vortex Studio")
        self.name.setStyleSheet(f"color:{theme.TEXTO}; font-size:13px; font-weight:600;")

        self.menu = QMenuBar()
        self.menu.setNativeMenuBar(False)
        # De fábrica un QMenuBar es MinimumExpanding: el layout toma su ancho
        # entero (~760 px) como mínimo y la barra pedía 1260 px. Con fuentes
        # un poco más anchas la ventana se salía de la pantalla y «Exportar»
        # desaparecía. Preferred: si no cabe, muestra el botón «»» con el resto.
        self.menu.setSizePolicy(QSizePolicy.Preferred, self.menu.sizePolicy().verticalPolicy())

        self.info = QLabel("")
        self.info.setStyleSheet(
            f"color:{theme.MUY_TENUE}; font-family:{theme.MONO}; font-size:11px;")
        # El nombre y el formato pueden encogerse (se cortan) antes que empujar
        # el botón Exportar fuera de la ventana.
        self.info.setMinimumWidth(40)

        self.export_button = QPushButton("Exportar")
        self.export_button.setObjectName("primario")
        self.export_button.setCursor(Qt.PointingHandCursor)
        self.export_button.setFocusPolicy(Qt.NoFocus)
        self.export_button.setToolTip("Exportar medios")

        # Dos filas: la de siempre (marca, menús, Exportar) y, debajo, una franja
        # opcional para los espacios de trabajo (`add_strip`).
        pila = QVBoxLayout(self)
        pila.setContentsMargins(0, 0, 0, 0)
        pila.setSpacing(0)
        principal = QWidget()
        pila.addWidget(principal)
        self._stack = pila
        layout = QHBoxLayout(principal)
        layout.setContentsMargins(16, 10, 12, 8)
        layout.setSpacing(10)
        layout.addWidget(self.logo)
        layout.addWidget(self.name)
        layout.addSpacing(8)
        layout.addWidget(self.menu)
        layout.addStretch(1)
        layout.addWidget(self.info)
        layout.addSpacing(8)
        layout.addWidget(self.export_button)

    def add_strip(self, widget: QWidget) -> None:
        """Una franja centrada bajo la barra: la de los espacios de trabajo."""
        fila = QWidget()
        caja = QHBoxLayout(fila)
        caja.setContentsMargins(16, 0, 12, 4)
        caja.addStretch(1)
        caja.addWidget(widget)
        caja.addStretch(1)
        self._stack.addWidget(fila)

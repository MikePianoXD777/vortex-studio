"""Los dos controles gráficos de Lumetri: la rueda de color y la curva con puntos.

Ninguno sabe de clips ni de proyectos: se les da un valor, avisan cuando el
usuario lo mueve. Quien los conecta con el color del clip es
`ui/lumetri_panel.py`.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QLabel, QSlider, QVBoxLayout, QHBoxLayout, QWidget, QSizePolicy

from vortex_studio.model.lumetri import identity_points, sample_curve
from vortex_studio.ui import theme


class ColorWheel(QWidget):
    """Un disco de color donde se arrastra un punto: el centro es «sin cambio».

    El ángulo es el tono (rojo a la derecha, y gira en contra del reloj) y la
    distancia al centro, cuánto se empuja hacia ese tono. Doble clic regresa el
    punto al centro. `x` e `y` van de -1 a 1 con y hacia arriba, igual que las
    toma `media/lumetri.wheel_vector`.
    """

    changed = Signal(float, float)      # mientras se arrastra
    committed = Signal()                # al soltar
    reset = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._x = 0.0
        self._y = 0.0
        self._fondo: QImage | None = None
        self._arrastrando = False
        self.setMinimumSize(96, 96)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.CrossCursor)
        self.setToolTip("Arrastra el punto hacia el color que quieres.\nDoble clic: reiniciar")

    def sizeHint(self):
        from PySide6.QtCore import QSize

        return QSize(132, 132)

    def heightForWidth(self, w: int) -> int:
        return w

    def hasHeightForWidth(self) -> bool:
        return True

    # --- valor ---------------------------------------------------------------

    def value(self) -> tuple[float, float]:
        return self._x, self._y

    def set_value(self, x: float, y: float) -> None:
        """Pone el punto sin avisar, para reflejar el estado del clip."""
        self._x, self._y = self._clip(x, y)
        self.update()

    @staticmethod
    def _clip(x: float, y: float) -> tuple[float, float]:
        radio = math.hypot(x, y)
        if radio > 1.0:
            return x / radio, y / radio
        return x, y

    # --- geometría -----------------------------------------------------------

    def _disc(self) -> tuple[QPointF, float]:
        lado = min(self.width(), self.height())
        return QPointF(self.width() / 2, self.height() / 2), max(4.0, lado / 2 - 5)

    def _from_pos(self, pos) -> tuple[float, float]:
        centro, radio = self._disc()
        return self._clip((pos.x() - centro.x()) / radio, (centro.y() - pos.y()) / radio)

    # --- dibujo --------------------------------------------------------------

    def _build_background(self) -> QImage:
        centro, radio = self._disc()
        lado = int(radio * 2 + 2)
        dpr = self.devicePixelRatioF()
        imagen = QImage(int(lado * dpr), int(lado * dpr), QImage.Format_ARGB32_Premultiplied)
        imagen.setDevicePixelRatio(dpr)
        imagen.fill(Qt.transparent)
        p = QPainter(imagen)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(lado / 2, lado / 2)
        cono = QConicalGradient(c, 0.0)         # 0° es la derecha y crece contra el reloj
        for i in range(13):
            cono.setColorAt(i / 12.0, QColor.fromHsvF((i % 12) / 12.0, 0.92, 0.95))
        p.setPen(Qt.NoPen)
        p.setBrush(cono)
        p.drawEllipse(c, radio, radio)
        # El blanco del centro apaga el color: así la saturación crece con la distancia.
        radial = QRadialGradient(c, radio)
        radial.setColorAt(0.0, QColor(235, 235, 235, 255))
        radial.setColorAt(0.55, QColor(200, 200, 200, 120))
        radial.setColorAt(1.0, QColor(128, 128, 128, 0))
        p.setBrush(radial)
        p.drawEllipse(c, radio, radio)
        p.end()
        return imagen

    def resizeEvent(self, event) -> None:
        self._fondo = None

    def paintEvent(self, event) -> None:
        if self._fondo is None:
            self._fondo = self._build_background()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        centro, radio = self._disc()
        lado = self._fondo.width() / self._fondo.devicePixelRatio()
        p.drawImage(QPointF(centro.x() - lado / 2, centro.y() - lado / 2), self._fondo)
        # Un aro fino alrededor, como el borde de una rueda de verdad.
        p.setPen(QPen(QColor(theme.BORDE_FUERTE), 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(centro, radio, radio)
        # Cruz tenue en el centro: marca el «sin cambio».
        p.setPen(QPen(QColor(0, 0, 0, 70), 1))
        p.drawLine(QPointF(centro.x() - 5, centro.y()), QPointF(centro.x() + 5, centro.y()))
        p.drawLine(QPointF(centro.x(), centro.y() - 5), QPointF(centro.x(), centro.y() + 5))
        # El punto.
        punto = QPointF(centro.x() + self._x * radio, centro.y() - self._y * radio)
        if self._x or self._y:
            p.setPen(QPen(QColor(0, 0, 0, 90), 1))
            p.drawLine(centro, punto)
        p.setPen(QPen(QColor("#0b0b0c"), 3))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(punto, 6.0, 6.0)
        p.setPen(QPen(QColor("#ffffff"), 1.8))
        p.drawEllipse(punto, 6.0, 6.0)
        p.end()

    # --- ratón ---------------------------------------------------------------

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._arrastrando = True
            self._mover(event.position())

    def mouseMoveEvent(self, event) -> None:
        if self._arrastrando:
            self._mover(event.position())

    def mouseReleaseEvent(self, event) -> None:
        if self._arrastrando:
            self._arrastrando = False
            self.committed.emit()

    def mouseDoubleClickEvent(self, event) -> None:
        self._arrastrando = False
        self.set_value(0.0, 0.0)
        self.changed.emit(0.0, 0.0)
        self.reset.emit()
        self.committed.emit()

    def _mover(self, pos) -> None:
        self._x, self._y = self._from_pos(pos)
        self.update()
        self.changed.emit(self._x, self._y)


class WheelBox(QWidget):
    """Una rueda con su título y, al lado, el deslizador de luminancia."""

    changed = Signal()

    def __init__(self, titulo: str) -> None:
        super().__init__()
        self.wheel = ColorWheel()
        self.lum = QSlider(Qt.Vertical)
        self.lum.setRange(-100, 100)
        self.lum.setValue(0)
        self.lum.setToolTip("Luminancia de esta zona. Doble clic en el título: reiniciar")
        self._titulo = QLabel(titulo)
        self._titulo.setAlignment(Qt.AlignCenter)
        self._titulo.setStyleSheet(f"color:{theme.TENUE}; font-size:11px;")
        self._valor = QLabel("0")
        self._valor.setAlignment(Qt.AlignCenter)
        self._valor.setStyleSheet(f"color:{theme.MUY_TENUE}; font-size:10px;")

        cuerpo = QHBoxLayout()
        cuerpo.setContentsMargins(0, 0, 0, 0)
        cuerpo.setSpacing(6)
        cuerpo.addWidget(self.wheel, 1)
        cuerpo.addWidget(self.lum)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(0, 2, 0, 2)
        caja.setSpacing(3)
        caja.addWidget(self._titulo)
        caja.addLayout(cuerpo)
        caja.addWidget(self._valor)

        self.wheel.changed.connect(lambda *_: self.changed.emit())
        self.wheel.reset.connect(lambda: self.lum.setValue(0))
        self.lum.valueChanged.connect(self._lum_changed)
        self._titulo.mouseDoubleClickEvent = lambda e: self.reset()

    def _lum_changed(self, v: int) -> None:
        self._valor.setText(f"{v:+d}" if v else "0")
        self.changed.emit()

    def reset(self) -> None:
        self.wheel.set_value(0.0, 0.0)
        self.lum.setValue(0)
        self.changed.emit()

    def set_values(self, x: float, y: float, lum: float) -> None:
        """Muestra los valores del clip sin disparar `changed`."""
        self.wheel.set_value(x, y)
        self.lum.blockSignals(True)
        self.lum.setValue(int(round(lum)))
        self.lum.blockSignals(False)
        self._valor.setText(f"{int(round(lum)):+d}" if round(lum) else "0")

    def values(self) -> tuple[float, float, float]:
        x, y = self.wheel.value()
        return x, y, float(self.lum.value())


class PointCurveEditor(QWidget):
    """Una curva con puntos que se agregan y se arrastran, como en Lumetri.

    - Clic en un lugar vacío: agrega un punto y lo arrastra.
    - Arrastrar un punto: lo mueve (entre sus vecinos; los de los extremos solo suben y bajan).
    - Doble clic (o clic derecho) sobre un punto del medio: lo quita.

    `periodic` es para las curvas de tono: el tono es un círculo, así que los dos
    extremos son el mismo valor y se mueven juntos, y la recta de reposo está
    en 0.5 (la mitad del rango es «sin cambio»). Lo que se dibuja es la curva
    que de verdad se aplica (`model.lumetri.sample_curve`).
    """

    changed = Signal()

    HIT = 9.0

    def __init__(self, periodic: bool = False, fondo: str = "plano",
                 flat: bool | None = None) -> None:
        super().__init__()
        self.periodic = periodic
        # `flat`: la curva neutra es la recta en 0.5 (las de tono y Luma vs
        # Saturación) y no la diagonal. Lo manda el modelo, no el dibujo.
        self.flat = periodic if flat is None else flat
        self.fondo = fondo              # "plano", "tono" o "luma"
        self.color = QColor("#e6e6e6")
        self._puntos = identity_points(self.flat)
        self._activo = -1
        self.setMinimumHeight(168)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.MinimumExpanding)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.setToolTip("Clic para agregar un punto, arrastra para moverlo.\n"
                        "Doble clic en un punto: quitarlo")

    # --- valor ---------------------------------------------------------------

    def points(self) -> list[list[float]]:
        return [list(p) for p in self._puntos]

    def set_points(self, puntos: list | None) -> None:
        self._puntos = ([list(map(float, p)) for p in sorted(puntos)] if puntos
                        else identity_points(self.flat))
        self._activo = -1
        self.update()

    def reset(self) -> None:
        self.set_points(None)
        self.changed.emit()

    # --- geometría -----------------------------------------------------------

    def _caja(self) -> QRectF:
        return QRectF(self.rect()).adjusted(8, 8, -8, -8)

    def _to_px(self, x: float, y: float) -> QPointF:
        c = self._caja()
        return QPointF(c.left() + c.width() * x, c.bottom() - c.height() * y)

    def _from_px(self, pos) -> tuple[float, float]:
        c = self._caja()
        return (min(1.0, max(0.0, (pos.x() - c.left()) / c.width())),
                min(1.0, max(0.0, (c.bottom() - pos.y()) / c.height())))

    def _nearest(self, pos) -> int:
        mejor, dist = -1, self.HIT
        for i, (x, y) in enumerate(self._puntos):
            d = math.hypot(self._to_px(x, y).x() - pos.x(), self._to_px(x, y).y() - pos.y())
            if d <= dist:
                mejor, dist = i, d
        return mejor

    # --- dibujo --------------------------------------------------------------

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        marco = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#15171a"))
        p.drawRoundedRect(marco, 6, 6)
        c = self._caja()

        if self.fondo == "tono":
            # Una franja con los tonos detrás: se ve a qué color le toca cada punto.
            for i in range(60):
                p.setBrush(QColor.fromHsvF(i / 60.0, 0.75, 0.55, 0.28))
                p.drawRect(QRectF(c.left() + c.width() * i / 60.0, c.top(),
                                  c.width() / 60.0 + 1, c.height()))
        elif self.fondo == "luma":
            for i in range(40):
                g = int(20 + 70 * i / 39)
                p.setBrush(QColor(g, g, g, 140))
                p.drawRect(QRectF(c.left() + c.width() * i / 40.0, c.top(),
                                  c.width() / 40.0 + 1, c.height()))

        p.setPen(QPen(QColor("#2e3238"), 1))
        for i in (1, 2, 3):
            f = i / 4
            p.drawLine(QPointF(c.left() + c.width() * f, c.top()),
                       QPointF(c.left() + c.width() * f, c.bottom()))
            p.drawLine(QPointF(c.left(), c.top() + c.height() * f),
                       QPointF(c.right(), c.top() + c.height() * f))
        p.setPen(QPen(QColor("#4a4f57"), 1, Qt.DashLine))
        if self.flat:
            p.drawLine(self._to_px(0, 0.5), self._to_px(1, 0.5))
        else:
            p.drawLine(c.bottomLeft(), c.topRight())

        tabla = sample_curve(self._puntos, self.periodic, 96)
        trazo = QPainterPath()
        for i, y in enumerate(tabla):
            q = self._to_px(i / (len(tabla) - 1), float(y))
            trazo.moveTo(q) if i == 0 else trazo.lineTo(q)
        p.setPen(QPen(self.color, 2.0))
        p.setBrush(Qt.NoBrush)
        p.drawPath(trazo)

        for i, (x, y) in enumerate(self._puntos):
            q = self._to_px(x, y)
            activo = i == self._activo
            p.setPen(QPen(QColor("#0b0b0c"), 2))
            p.setBrush(QColor("#ffffff") if activo else self.color)
            p.drawEllipse(q, 5.0 if activo else 4.0, 5.0 if activo else 4.0)
        p.end()

    # --- ratón ---------------------------------------------------------------

    def mousePressEvent(self, event) -> None:
        pos = event.position()
        i = self._nearest(pos)
        if event.button() == Qt.RightButton:
            if 0 < i < len(self._puntos) - 1:
                del self._puntos[i]
                self._activo = -1
                self.update()
                self.changed.emit()
            return
        if event.button() != Qt.LeftButton:
            return
        if i < 0:
            x, y = self._from_px(pos)
            self._puntos.append([x, y])
            self._puntos.sort()
            i = min(range(len(self._puntos)), key=lambda k: abs(self._puntos[k][0] - x)
                    + abs(self._puntos[k][1] - y))
            self.changed.emit()
        self._activo = i
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if not (event.buttons() & Qt.LeftButton) or self._activo < 0:
            return
        i = self._activo
        x, y = self._from_px(event.position())
        ultimo = len(self._puntos) - 1
        if i == 0 or i == ultimo:
            x = self._puntos[i][0]          # los extremos solo suben y bajan
            self._puntos[i][1] = y
            if self.periodic:               # el tono es un círculo: 0 y 1 son el mismo valor
                self._puntos[ultimo if i == 0 else 0][1] = y
        else:
            izq, der = self._puntos[i - 1][0] + 0.01, self._puntos[i + 1][0] - 0.01
            self._puntos[i] = [min(max(x, izq), max(izq, der)), y]
        self.update()
        self.changed.emit()

    def mouseDoubleClickEvent(self, event) -> None:
        i = self._nearest(event.position())
        if 0 < i < len(self._puntos) - 1:
            del self._puntos[i]
            self._activo = -1
            self.update()
            self.changed.emit()

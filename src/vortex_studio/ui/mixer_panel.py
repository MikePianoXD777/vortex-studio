"""Mezclador de pistas de audio: el «Audio Track Mixer» de Premiere.

Una tira por pista de audio con su nombre, perilla de paneo, botones M y S,
fader de volumen en dB (de −∞ a +6) y medidor de picos en vivo; y a la
derecha la tira **Master**, que manda sobre toda la mezcla.

Los valores viven en el modelo (`Track.volume_db`, `Track.pan`,
`Sequence.master_db`) y se oyen igual al reproducir que al exportar. Mover un
fader cambia el modelo al instante —y se oye en menos de un segundo aunque
esté sonando— y entra al historial al soltarlo. Doble clic en un fader o una
perilla los regresa a 0 dB / al centro.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QDockWidget, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
    QWidget,
)

from vortex_studio.model.strips import FADER_MAX_DB, FADER_MIN_DB
from vortex_studio.ui import theme
from vortex_studio.ui.meters import AMARILLO, APAGADO, FALL_DB_PER_S, FLOOR_DB, ROJO, VERDE, to_db
from vortex_studio.ui.widgets import style_dock

# Posición del fader (0 abajo, 1 arriba) -> dB. Más resolución cerca de 0 dB,
# que es donde se mueve uno de verdad; el fondo es −∞.
_KNOTS = [(0.0, FADER_MIN_DB), (0.12, -40.0), (0.30, -20.0), (0.50, -10.0),
          (0.75, 0.0), (1.0, FADER_MAX_DB)]
MARCAS = (6, 0, -10, -20, -40)


def fraction_to_db(f: float) -> float:
    f = max(0.0, min(1.0, f))
    for (f0, d0), (f1, d1) in zip(_KNOTS, _KNOTS[1:]):
        if f <= f1:
            return d0 + (d1 - d0) * (f - f0) / (f1 - f0)
    return FADER_MAX_DB


def db_to_fraction(db: float) -> float:
    db = max(FADER_MIN_DB, min(FADER_MAX_DB, db))
    for (f0, d0), (f1, d1) in zip(_KNOTS, _KNOTS[1:]):
        if db <= d1:
            return f0 + (f1 - f0) * (db - d0) / (d1 - d0)
    return 1.0


def db_text(db: float) -> str:
    return "−∞" if db <= FADER_MIN_DB + 0.05 else f"{db:+.1f}".replace("-", "−") if db else "0.0"


WHEEL_COMMIT_MS = 400


def _wheel_timer(control) -> QTimer:
    """Junta las muescas de la rueda: `released` sale 400 ms después de la última.

    Sin esto, cada muesca era un paso del historial y un solo gesto llenaba
    el Ctrl+Z de pasos de medio dB.
    """
    timer = QTimer(control)
    timer.setSingleShot(True)
    timer.setInterval(WHEEL_COMMIT_MS)
    timer.timeout.connect(control.released.emit)
    return timer


class Fader(QWidget):
    """Fader vertical con marcas en dB. Arrastrar, rueda, doble clic = 0 dB."""

    moved = Signal(float)       # dB, mientras se arrastra
    released = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.db = 0.0
        self.setMinimumHeight(120)
        self.setFixedWidth(34)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Volumen de la pista. Doble clic: 0 dB")
        self._wheel_done = _wheel_timer(self)

    def set_db(self, db: float) -> None:
        self.db = max(FADER_MIN_DB, min(FADER_MAX_DB, db))
        self.update()

    def _area(self) -> QRectF:
        return QRectF(2, 8, self.width() - 4, self.height() - 16)

    def _from_y(self, y: float) -> float:
        area = self._area()
        return fraction_to_db(1.0 - (y - area.top()) / max(1.0, area.height()))

    def _set_from_mouse(self, y: float) -> None:
        db = self._from_y(y)
        if abs(db) < 0.8:
            db = 0.0                # imán en 0 dB, como en una consola
        self.db = db
        self.moved.emit(self.db)
        self.update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self._set_from_mouse(e.position().y())

    def mouseMoveEvent(self, e) -> None:
        if e.buttons() & Qt.LeftButton:
            self._set_from_mouse(e.position().y())

    def mouseReleaseEvent(self, e) -> None:
        self.released.emit()

    def mouseDoubleClickEvent(self, e) -> None:
        self.db = 0.0
        self.moved.emit(0.0)
        self.released.emit()
        self.update()

    def wheelEvent(self, e) -> None:
        paso = 0.5 if e.angleDelta().y() > 0 else -0.5
        self.db = max(FADER_MIN_DB, min(FADER_MAX_DB, self.db + paso))
        self.moved.emit(self.db)
        self._wheel_done.start()        # un solo paso del historial por tanda de muescas
        self.update()
        e.accept()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        area = self._area()
        centro = area.center().x()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.CAMPO))
        p.drawRoundedRect(QRectF(centro - 2, area.top(), 4, area.height()), 2, 2)

        fuente = QFont()
        fuente.setPixelSize(8)
        p.setFont(fuente)
        for marca in MARCAS:
            y = area.bottom() - db_to_fraction(marca) * area.height()
            p.setPen(QPen(QColor(theme.BORDE_FUERTE), 1))
            p.drawLine(QPointF(centro + 6, y), QPointF(area.right(), y))
            p.setPen(QColor(theme.MUY_TENUE))
            p.drawText(QRectF(0, y - 6, centro - 7, 12), Qt.AlignRight | Qt.AlignVCenter, str(marca).replace("-", "−"))
        y = area.bottom() - db_to_fraction(self.db) * area.height()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.ACENTO))
        p.drawRoundedRect(QRectF(centro - 11, y - 5, 22, 10), 3, 3)
        p.setBrush(QColor(theme.FONDO))
        p.drawRect(QRectF(centro - 8, y - 0.75, 16, 1.5))
        p.end()


class PanKnob(QWidget):
    """Perilla de paneo: arrastrar de lado a lado, rueda, doble clic al centro."""

    moved = Signal(float)       # -1 .. +1
    released = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.value = 0.0
        self.setFixedSize(38, 38)
        self.setCursor(Qt.SizeHorCursor)
        self.setToolTip("Paneo (izquierda / derecha). Doble clic: centro")
        self._press_x = 0.0
        self._press_value = 0.0
        self._wheel_done = _wheel_timer(self)

    def set_value(self, v: float) -> None:
        self.value = max(-1.0, min(1.0, v))
        self.update()

    def mousePressEvent(self, e) -> None:
        self._press_x, self._press_value = e.position().x(), self.value

    def mouseMoveEvent(self, e) -> None:
        if e.buttons() & Qt.LeftButton:
            v = self._press_value + (e.position().x() - self._press_x) / 40.0
            v = max(-1.0, min(1.0, v))
            if abs(v) < 0.04:
                v = 0.0
            self.value = v
            self.moved.emit(v)
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        self.released.emit()

    def mouseDoubleClickEvent(self, e) -> None:
        self.value = 0.0
        self.moved.emit(0.0)
        self.released.emit()
        self.update()

    def wheelEvent(self, e) -> None:
        self.value = max(-1.0, min(1.0, self.value + (0.05 if e.angleDelta().y() > 0 else -0.05)))
        self.moved.emit(self.value)
        self._wheel_done.start()
        self.update()
        e.accept()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(4, 4, 30, 30)
        p.setPen(QPen(QColor(theme.BORDE_FUERTE), 2))
        p.setBrush(QColor(theme.CAMPO))
        p.drawEllipse(r)
        # Aguja: 0 apunta arriba, ±1 a 135° de cada lado.
        ang = math.radians(self.value * 135.0)
        c = r.center()
        fin = QPointF(c.x() + 11 * math.sin(ang), c.y() - 11 * math.cos(ang))
        p.setPen(QPen(QColor(theme.ACENTO), 2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(c, fin)
        p.end()


class StripMeter(QWidget):
    """Medidor de picos estéreo de una tira (el mismo código de colores del medidor general)."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedWidth(20)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.setMinimumHeight(120)
        self.shown = [FLOOR_DB, FLOOR_DB]
        self.target = [FLOOR_DB, FLOOR_DB]
        self.hold = [FLOOR_DB, FLOOR_DB]

    def set_levels(self, left: float, right: float) -> None:
        for i, pico in enumerate((left, right)):
            db = to_db(pico)
            self.target[i] = db
            self.shown[i] = max(self.shown[i], db)      # el ataque es instantáneo
            self.hold[i] = max(self.hold[i], db)
        self.update()

    def fall(self, seconds: float) -> bool:
        """Baja la barra. Devuelve True si todavía se mueve."""
        paso = seconds * FALL_DB_PER_S
        vivo = False
        for i in range(2):
            self.shown[i] = max(self.target[i], self.shown[i] - paso)
            self.hold[i] = max(self.shown[i], self.hold[i] - paso * 0.4)
            vivo = vivo or self.shown[i] > FLOOR_DB or self.hold[i] > FLOOR_DB
        self.update()
        return vivo

    def clear(self) -> None:
        self.target = [FLOOR_DB, FLOOR_DB]

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        area = QRectF(1, 8, self.width() - 2, self.height() - 16)
        ancho = (area.width() - 2) / 2
        p.setPen(Qt.NoPen)
        for i in range(2):
            barra = QRectF(area.left() + i * (ancho + 2), area.top(), ancho, area.height())
            p.setBrush(APAGADO)
            p.drawRoundedRect(barra, 2, 2)
            tope = area.bottom() - (self.shown[i] - FLOOR_DB) / -FLOOR_DB * area.height()
            for desde, hasta, color in ((FLOOR_DB, -18, VERDE), (-18, -6, AMARILLO), (-6, 0, ROJO)):
                y1 = area.bottom() - (desde - FLOOR_DB) / -FLOOR_DB * area.height()
                y0 = max(area.bottom() - (hasta - FLOOR_DB) / -FLOOR_DB * area.height(), tope)
                if y1 > y0:
                    p.fillRect(QRectF(barra.left(), y0, ancho, y1 - y0), color)
            if self.hold[i] > FLOOR_DB:
                y = area.bottom() - (self.hold[i] - FLOOR_DB) / -FLOOR_DB * area.height()
                p.fillRect(QRectF(barra.left(), y - 1, ancho, 2), QColor(theme.TEXTO))
        p.end()


BOTON = f"""
QPushButton {{ background:{theme.CAMPO}; border:1px solid {theme.BORDE}; border-radius:6px;
              color:{theme.TENUE}; font-weight:700; font-size:11px; padding:0; }}
QPushButton:hover {{ background:{theme.PILDORA}; }}
"""


class ChannelStrip(QWidget):
    """Una tira: nombre, paneo, M/S, fader y medidor. La del Master no lleva M/S ni paneo."""

    def __init__(self, name: str, master: bool = False) -> None:
        super().__init__()
        self.master = master
        self.setFixedWidth(84)
        self.setObjectName("tira")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"#tira {{ background:{theme.CAMPO if not master else theme.PILDORA_HOVER};"
                           f" border:1px solid {theme.BORDE}; border-radius:10px; }}"
                           f" QLabel {{ background:transparent; }}")

        self.label = QLabel(name)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setToolTip(name)
        self.label.setStyleSheet(f"color:{theme.TEXTO}; font-size:11px; font-weight:600;")
        self.pan = PanKnob()
        self.pan_text = QLabel("C")
        self.pan_text.setAlignment(Qt.AlignCenter)
        self.pan_text.setStyleSheet(f"color:{theme.MUY_TENUE}; font-size:9px;")
        self.mute = QPushButton("M")
        self.solo = QPushButton("S")
        for b, tip in ((self.mute, "Silenciar la pista"), (self.solo, "Solo esta pista")):
            b.setCheckable(True)
            b.setFixedSize(26, 22)
            b.setToolTip(tip)
        self._style_flags()
        self.fader = Fader()
        self.meter = StripMeter()
        self.readout = QLabel("0.0")
        self.readout.setAlignment(Qt.AlignCenter)
        self.readout.setStyleSheet(f"color:{theme.TEXTO}; font-size:10px; font-family:{theme.MONO};")

        capas = QVBoxLayout(self)
        capas.setContentsMargins(6, 8, 6, 8)
        capas.setSpacing(4)
        capas.addWidget(self.label)
        if not master:
            capas.addWidget(self.pan, 0, Qt.AlignHCenter)
            capas.addWidget(self.pan_text)
            botones = QHBoxLayout()
            botones.setSpacing(4)
            botones.addWidget(self.mute)
            botones.addWidget(self.solo)
            capas.addLayout(botones)
        else:
            self.pan.hide()
            self.pan_text.hide()
            self.mute.hide()
            self.solo.hide()
        fila = QHBoxLayout()
        fila.setSpacing(2)
        fila.addWidget(self.fader)
        fila.addWidget(self.meter)
        capas.addLayout(fila, 1)
        capas.addWidget(self.readout)

    def _style_flags(self) -> None:
        self.mute.setStyleSheet(BOTON + "QPushButton:checked { background:#e8904a; color:#111; }")
        self.solo.setStyleSheet(BOTON + "QPushButton:checked { background:#e0c43c; color:#111; }")

    def set_values(self, db: float, pan: float) -> None:
        self.fader.set_db(db)
        self.readout.setText(db_text(db) + " dB" if db > FADER_MIN_DB + 0.05 else "−∞ dB")
        self.pan.set_value(pan)
        self.pan_text.setText("C" if abs(pan) < 0.005
                              else f"{'Izq' if pan < 0 else 'Der'} {abs(round(pan * 100))}")


class MixerPanel(QDockWidget):
    """El panel acoplable. Edita directo el modelo y avisa para el historial y el play."""

    live = Signal()                     # algo cambió y suena ya (play en marcha)
    committed = Signal(str)             # se soltó el control: un paso del historial
    flag_toggled = Signal(object, str, bool)    # pista, «muted» o «solo», valor

    def __init__(self) -> None:
        super().__init__("Mezclador de audio")
        self.setObjectName("mezclador")
        self.setAllowedAreas(Qt.BottomDockWidgetArea | Qt.TopDockWidgetArea
                             | Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable
                         | QDockWidget.DockWidgetClosable)
        self._sequence = None
        self._signature = None
        self._strips: list[tuple[object, ChannelStrip]] = []     # (pista, tira)
        self._loading = False

        self._row = QHBoxLayout()
        self._row.setContentsMargins(10, 6, 10, 6)
        self._row.setSpacing(8)
        interior = QWidget()
        interior.setLayout(self._row)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.NoFrame)
        self._scroll.setWidget(interior)
        self.setMinimumHeight(300)      # sin esto el dock arranca bajito y aplasta los faders
        self._empty = QLabel("No hay pistas de audio.")
        self._empty.setStyleSheet(f"color:{theme.MUY_TENUE};")

        self.master = ChannelStrip("Master", master=True)
        self.master.fader.moved.connect(self._master_moved)
        self.master.fader.released.connect(lambda: self.committed.emit("Volumen Master"))

        cuerpo = QWidget()
        cuerpo.setStyleSheet(f"QWidget {{ background:{theme.TARJETA}; color:{theme.TEXTO}; }}")
        capas = QHBoxLayout(cuerpo)
        capas.setContentsMargins(0, 0, 8, 0)
        capas.addWidget(self._scroll, 1)
        capas.addWidget(self.master)
        self.setWidget(cuerpo)
        style_dock(self, show_title=True)

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._fall)
        self._last = time.monotonic()

    # --- el modelo ------------------------------------------------------------

    @staticmethod
    def _signature_of(sequence) -> tuple:
        return tuple((id(t), t.name) for t in sequence.audio_tracks())

    def set_sequence(self, sequence) -> None:
        """Muestra las pistas de esta secuencia. Barato: si nada cambió, solo refresca valores."""
        self._sequence = sequence
        firma = self._signature_of(sequence)
        if firma != self._signature:
            self._rebuild(sequence)
            self._signature = firma
        self.refresh()

    def _rebuild(self, sequence) -> None:
        while self._row.count():
            item = self._row.takeAt(0)
            if item.widget() is not None:
                item.widget().setParent(None)
                item.widget().deleteLater()
        self._strips = []
        pistas = sequence.audio_tracks()
        for pista in pistas:
            tira = ChannelStrip(pista.name)
            tira.fader.moved.connect(lambda db, t=pista: self._fader_moved(t, db))
            tira.fader.released.connect(lambda t=pista: self.committed.emit(f"Volumen de {t.name}"))
            tira.pan.moved.connect(lambda v, t=pista: self._pan_moved(t, v))
            tira.pan.released.connect(lambda t=pista: self.committed.emit(f"Paneo de {t.name}"))
            tira.mute.clicked.connect(lambda on, t=pista: self.flag_toggled.emit(t, "muted", on))
            tira.solo.clicked.connect(lambda on, t=pista: self.flag_toggled.emit(t, "solo", on))
            self._row.addWidget(tira)
            self._strips.append((pista, tira))
        if not pistas:
            self._row.addWidget(self._empty)
        self._row.addStretch(1)

    def refresh(self) -> None:
        if self._sequence is None:
            return
        self._loading = True
        for pista, tira in self._strips:
            tira.label.setText(pista.name)
            tira.set_values(pista.volume_db, pista.pan)
            tira.mute.setChecked(pista.muted)
            tira.solo.setChecked(pista.solo)
        self.master.set_values(self._sequence.master_db, 0.0)
        self._loading = False

    # --- cambios del usuario -------------------------------------------------------

    def _fader_moved(self, track, db: float) -> None:
        if self._loading:
            return
        track.volume_db = float(db)
        for pista, tira in self._strips:
            if pista is track:
                tira.set_values(track.volume_db, track.pan)
        self.live.emit()

    def _pan_moved(self, track, valor: float) -> None:
        if self._loading:
            return
        track.pan = float(valor)
        for pista, tira in self._strips:
            if pista is track:
                tira.set_values(track.volume_db, track.pan)
        self.live.emit()

    def _master_moved(self, db: float) -> None:
        if self._loading or self._sequence is None:
            return
        self._sequence.master_db = float(db)
        self.master.set_values(self._sequence.master_db, 0.0)
        self.live.emit()

    # --- medidores -----------------------------------------------------------------

    def set_levels(self, tracks: dict, master: tuple[float, float]) -> None:
        """Picos de este instante: por índice de pista en la secuencia, y el Master."""
        if self._sequence is None:
            return
        todas = self._sequence.tracks
        for pista, tira in self._strips:
            try:
                indice = next(i for i, t in enumerate(todas) if t is pista)
            except StopIteration:
                continue
            izq, der = tracks.get(indice, (0.0, 0.0))
            tira.meter.set_levels(izq, der)
        self.master.meter.set_levels(*master)
        if not self._timer.isActive():
            self._last = time.monotonic()
            self._timer.start()

    def reset_meters(self) -> None:
        """Al pausar: las barras bajan solas."""
        for _p, tira in self._strips:
            tira.meter.clear()
        self.master.meter.clear()
        if not self._timer.isActive():
            self._last = time.monotonic()
            self._timer.start()

    def _fall(self) -> None:
        ahora = time.monotonic()
        dt, self._last = ahora - self._last, ahora
        vivo = self.master.meter.fall(dt)
        for _p, tira in self._strips:
            vivo = tira.meter.fall(dt) or vivo
        if not vivo:
            self._timer.stop()

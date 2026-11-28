"""El monitor de origen de Premiere: ver un archivo, marcarle entrada y salida, y mandarlo.

Doble clic en un archivo del panel de medios lo abre aquí. Se recorre, se
marca con `I` y `O` lo que sirve y se manda a la secuencia con `,`
(insertar: empuja lo de después) o `.` (sobrescribir: pisa lo que haya), en
las pistas de destino. Los botones V y A eligen si va la imagen, el sonido o
los dos, como los indicadores de origen de Premiere.

Tiene su propio hilo de decodificación (`FrameServer`) y su propio sonido:
mirar un archivo aquí no le estorba al preview de la secuencia ni a su búfer.
Las teclas llegan por la ventana: cuando este panel tiene el foco, las de
reproducir y marcar le tocan a él (ver `PremiereEditMixin._source_active`).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from vortex_studio.media.frameserver import READ_AHEAD, FrameJob, FrameServer
from vortex_studio.model.media import AUDIO, IMAGE
from vortex_studio.model.project import Clip, timecode
from vortex_studio.ui import theme
from vortex_studio.ui.compositor import Layer
from vortex_studio.ui.preview import PreviewWidget
from vortex_studio.ui.widgets import IconButton

CACHE = 96 * 1024 * 1024
KEY = 1
BAR_HEIGHT = 30
RANGE = QColor(61, 111, 168, 70)
RANGE_EDGE = QColor("#5f9bd8")
FOCUS = QColor("#5f9bd8")
SHUTTLE = (1.0, 2.0, 4.0)


class _Ready(QObject):
    ready = Signal()


class SourceBar(QWidget):
    """La regla del monitor de origen: dónde va, y qué está marcado."""

    scrubbed = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.duration = 0.0
        self.playhead = 0.0
        self.mark_in: float | None = None
        self.mark_out: float | None = None
        self.setFixedHeight(BAR_HEIGHT)
        self.setCursor(Qt.PointingHandCursor)

    def _x(self, t: float) -> float:
        if self.duration <= 0:
            return 8.0
        return 8 + (self.width() - 16) * max(0.0, min(1.0, t / self.duration))

    def _t(self, x: float) -> float:
        if self.width() <= 16:
            return 0.0
        return max(0.0, min(self.duration, (x - 8) / (self.width() - 16) * self.duration))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        riel = QRectF(8, BAR_HEIGHT / 2 - 3, self.width() - 16, 6)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.BORDE_FUERTE))
        p.drawRoundedRect(riel, 3, 3)
        if self.mark_in is not None or self.mark_out is not None:
            a = self._x(self.mark_in or 0.0)
            b = self._x(self.mark_out if self.mark_out is not None else self.duration)
            p.setBrush(RANGE)
            p.drawRect(QRectF(a, 4, max(1.0, b - a), BAR_HEIGHT - 8))
            p.setPen(QPen(RANGE_EDGE, 2))
            if self.mark_in is not None:
                p.drawLine(int(a), 4, int(a), BAR_HEIGHT - 4)
            if self.mark_out is not None:
                p.drawLine(int(b), 4, int(b), BAR_HEIGHT - 4)
        x = self._x(self.playhead)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.PLAYHEAD))
        p.drawRect(QRectF(x - 1, 2, 2, BAR_HEIGHT - 4))
        p.drawEllipse(QRectF(x - 5, 1, 10, 10))
        p.end()

    def mousePressEvent(self, event) -> None:
        self.scrubbed.emit(self._t(event.position().x()))

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.LeftButton:
            self.scrubbed.emit(self._t(event.position().x()))


class SourceMonitor(QWidget):
    """El panel entero: imagen, regla, tiempos y botones."""

    insert_requested = Signal()
    overwrite_requested = Signal()
    activated = Signal()

    def __init__(self, media_info=None, audio_player=None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._media_info = media_info
        self.path: Path | None = None
        self.info = None
        self.playhead = 0.0
        self.mark_in: float | None = None
        self.mark_out: float | None = None
        self.use_video = True
        self.use_audio = True
        self._playing = False
        self._speed = 1.0
        self._direction = 1
        self._origin = 0.0
        self._elapsed = QElapsedTimer()
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._tick)
        self._audio = audio_player
        self._audio_on = False
        self._focused = False

        self._ready = _Ready(self)
        self._ready.ready.connect(self._show, Qt.QueuedConnection)
        self.frames = FrameServer(on_ready=self._ready.ready.emit, cache_bytes=CACHE,
                                  pool_limit=2)

        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self.title = QLabel("Origen")
        self.title.setStyleSheet(f"color:{theme.TEXTO}; font-weight:600;")
        self.hint = QLabel("doble clic en un archivo del panel de medios")
        self.hint.setStyleSheet(f"color:{theme.MUY_TENUE}; font-size:11px;")
        # Es solo una ayuda: se corta antes que obligar a la ventana a ser más ancha.
        self.hint.setMinimumWidth(1)
        self.hint.setToolTip("Doble clic en un archivo del panel de medios para verlo aquí")
        cabeza = QHBoxLayout()
        cabeza.setContentsMargins(2, 0, 2, 4)
        cabeza.addWidget(self.title)
        cabeza.addSpacing(8)
        cabeza.addWidget(self.hint, 1)

        self.preview = PreviewWidget()
        self.preview.set_message("Monitor de origen\nDoble clic en un archivo del panel de medios")
        self.preview.setMinimumSize(200, 120)
        self.preview.setFocusPolicy(Qt.ClickFocus)

        self.bar = SourceBar()
        self.bar.scrubbed.connect(self.seek)

        mono = f"color:{theme.TENUE}; font-family:{theme.MONO}; font-size:11px;"
        self.time_label = QLabel("00:00:00:00")
        self.time_label.setStyleSheet(f"color:{theme.PLAYHEAD}; font-family:{theme.MONO};"
                                      f" font-size:12px; font-weight:600;")
        self.range_label = QLabel("")
        self.range_label.setStyleSheet(mono)
        self.range_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        botones = QHBoxLayout()
        botones.setContentsMargins(0, 4, 0, 0)
        botones.setSpacing(2)
        botones.addWidget(self.time_label)
        botones.addStretch(1)

        def boton(icono, tip, slot, texto=None):
            b = IconButton(icono, tip, 28)
            b.clicked.connect(slot)
            botones.addWidget(b)
            return b

        boton("inicio", "Marcar entrada  ·  I", self.set_in)
        boton("fin", "Marcar salida  ·  O", self.set_out)
        botones.addSpacing(6)
        boton("anterior", "Cuadro anterior  ·  ←", lambda: self.step(-1))
        self.play_button = boton("play", "Reproducir / detener  ·  Espacio", self.toggle_play)
        boton("siguiente", "Cuadro siguiente  ·  →", lambda: self.step(1))
        botones.addSpacing(6)
        self.insert_button = boton("dividir", "Insertar en la secuencia  ·  ,",
                                   self.insert_requested.emit)
        self.overwrite_button = boton("deslizar", "Sobrescribir en la secuencia  ·  .",
                                      self.overwrite_requested.emit)
        botones.addSpacing(6)
        self.video_button = self._toggle("V", "Mandar la imagen (indicador de origen de video)",
                                         "use_video")
        self.audio_button = self._toggle("A", "Mandar el sonido (indicador de origen de audio)",
                                         "use_audio")
        botones.addWidget(self.video_button)
        botones.addWidget(self.audio_button)
        botones.addStretch(1)
        botones.addWidget(self.range_label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.setSpacing(2)
        layout.addLayout(cabeza)
        layout.addWidget(self.preview, 1)
        layout.addWidget(self.bar)
        layout.addLayout(botones)
        self._update_labels()

    def _toggle(self, texto: str, tip: str, atributo: str) -> QLabel:
        from PySide6.QtWidgets import QToolButton

        b = QToolButton()
        b.setText(texto)
        b.setCheckable(True)
        b.setChecked(True)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedSize(26, 22)
        b.setStyleSheet(
            "QToolButton { border-radius:5px; font-weight:700; font-size:11px;"
            f" color:{theme.MUY_TENUE}; background:{theme.TARJETA};"
            f" border:1px solid {theme.BORDE_FUERTE}; }}"
            "QToolButton:checked { color:#ffffff; background:#3d6fa8; border-color:#5f9bd8; }")
        b.toggled.connect(lambda on: setattr(self, atributo, on))
        return b

    # --- cargar ----------------------------------------------------------

    @property
    def duration(self) -> float:
        return float(getattr(self.info, "duration", 0.0) or 0.0)

    @property
    def has_video(self) -> bool:
        return self.info is not None and self.info.kind not in (AUDIO,)

    @property
    def has_audio(self) -> bool:
        return self.info is not None and bool(getattr(self.info, "has_audio", False))

    def load(self, path, info=None) -> bool:
        """Abre un archivo. Las marcas se reinician, como en Premiere al abrir otro."""
        path = Path(path)
        if info is None and self._media_info is not None:
            try:
                info = self._media_info(path)
            except Exception:
                info = None
        if info is None:
            return False
        if info.kind == IMAGE:
            self.preview.set_message("Las imágenes van directo a la secuencia\n"
                                     "(arrástrala desde el panel de medios)")
            return False
        self.pause()
        self.frames.reset()
        self.path, self.info = path, info
        self.mark_in = self.mark_out = None
        self.playhead = 0.0
        self.title.setText(path.name)
        partes = []
        if self.has_video and info.width:
            partes.append(f"{info.width}×{info.height}")
        if info.fps:
            partes.append(f"{info.fps:g} fps")
        if self.has_audio:
            partes.append("con sonido")
        self.hint.setText("  ·  ".join(partes))
        self.video_button.setEnabled(self.has_video)
        self.audio_button.setEnabled(self.has_audio)
        if self.has_video and info.width and info.height:
            self.preview.set_canvas(info.width, info.height)
        self.bar.duration = self.duration
        self.seek(0.0)
        self.show()
        return True

    # --- tiempo ----------------------------------------------------------

    @property
    def fps(self) -> float:
        return float(getattr(self.info, "fps", 0.0) or 30.0)

    def seek(self, t: float) -> None:
        if self.info is None:
            return
        t = max(0.0, min(float(t), max(0.0, self.duration - 1.0 / self.fps)))
        self.playhead = t
        self._request(t)
        self._update_labels()

    def step(self, frames: int) -> None:
        self.pause()
        self.seek(self.playhead + frames / self.fps)

    def go_in(self) -> None:
        self.seek(self.mark_in or 0.0)

    def go_out(self) -> None:
        self.seek(self.mark_out if self.mark_out is not None else self.duration)

    def set_in(self) -> None:
        if self.info is None:
            return
        if self.mark_out is not None and self.playhead >= self.mark_out:
            self.mark_out = None
        self.mark_in = self.playhead
        self._update_labels()

    def set_out(self) -> None:
        if self.info is None:
            return
        if self.mark_in is not None and self.playhead <= self.mark_in:
            self.mark_in = None
        # La salida incluye el cuadro donde está el playhead, como en Premiere.
        self.mark_out = min(self.duration, self.playhead + 1.0 / self.fps)
        self._update_labels()

    def clear_in(self) -> None:
        self.mark_in = None
        self._update_labels()

    def clear_out(self) -> None:
        self.mark_out = None
        self._update_labels()

    def clear_marks(self) -> None:
        self.mark_in = self.mark_out = None
        self._update_labels()

    def selected_range(self) -> tuple[float, float]:
        a = self.mark_in if self.mark_in is not None else 0.0
        b = self.mark_out if self.mark_out is not None else self.duration
        return a, max(a, b)

    def _update_labels(self) -> None:
        fps = self.fps
        self.time_label.setText(timecode(self.playhead, fps))
        if self.info is not None:
            a, b = self.selected_range()
            self.range_label.setText(f"Duración {timecode(b - a, fps)}")
        self.bar.playhead = self.playhead
        self.bar.mark_in, self.bar.mark_out = self.mark_in, self.mark_out
        self.bar.update()

    # --- lo que se manda ----------------------------------------------------

    def clips(self) -> tuple[Clip | None, Clip | None]:
        """(video, audio) del tramo marcado, empezando en 0, listos para insertar."""
        if self.info is None:
            return None, None
        a, b = self.selected_range()
        if b - a <= 1e-6:
            return None, None
        video = audio = None
        if self.has_video and self.use_video:
            video = Clip(self.path, 0.0, b - a, a)
        if self.has_audio and self.use_audio:
            audio = Clip(self.path, 0.0, b - a, a)
        return video, audio

    # --- reproducir ------------------------------------------------------

    @property
    def playing(self) -> bool:
        return self._playing

    def toggle_play(self) -> None:
        if self._playing:
            self.pause()
        else:
            self.play()

    def shuttle(self, direction: int) -> None:
        """J o L: hacia ese lado; otra vez, más rápido (1×, 2×, 4×)."""
        if self._playing and self._direction == direction:
            indice = SHUTTLE.index(self._speed) if self._speed in SHUTTLE else 0
            self._speed = SHUTTLE[min(len(SHUTTLE) - 1, indice + 1)]
        else:
            self._speed = 1.0
        self._direction = direction
        self.play(restart=True)

    def play(self, restart: bool = False) -> None:
        if self.info is None:
            return
        if self._playing and not restart:
            return
        # Reiniciar conserva lo que pidió J/L: `pause` lo regresa a 1× adelante.
        velocidad, direccion = self._speed, self._direction
        self.pause()
        self._speed, self._direction = velocidad, direccion
        a, b = self.selected_range()
        if self._direction > 0 and self.playhead >= b - 1e-3:
            self.seek(a)
        self._playing = True
        self._origin = self.playhead
        self._elapsed.start()
        self._audio_on = False
        if self._audio is not None and self.has_audio:
            sonido = [Clip(self.path, 0.0, self.duration)]
            if self._direction > 0:
                self._audio_on = self._audio.start(sonido, self.playhead, b, rate=self._speed)
            else:
                self._audio_on = self._audio.start(sonido, a, self.playhead, rate=self._speed,
                                                   reverse=True)
        self._clock.start(max(4, int(1000 / (self.fps * self._speed) / 3)))
        self.play_button.set_icon("pausa")

    def pause(self) -> None:
        if not self._playing:
            return
        self._playing = False
        self._clock.stop()
        if self._audio is not None and self._audio_on:
            self._audio.stop()
        self._audio_on = False
        self._speed, self._direction = 1.0, 1
        self.play_button.set_icon("play")

    def _tick(self) -> None:
        if self._audio_on:
            avance = self._audio.position()
        else:
            avance = self._elapsed.elapsed() / 1000.0 * self._speed
        t = self._origin + self._direction * avance
        a, b = self.selected_range()
        if self._direction > 0 and t >= b:
            self.pause()
            self.seek(b - 1.0 / self.fps)
            return
        if self._direction < 0 and t <= a:
            self.pause()
            self.seek(a)
            return
        self.playhead = max(0.0, t)
        self._request(self.playhead, ahead=True)
        self._update_labels()

    # --- imagen ----------------------------------------------------------

    def _job(self, t: float) -> FrameJob:
        cuadro = int(t * self.fps + 1e-6) / self.fps
        return FrameJob.make(KEY, self.path, cuadro)

    def _request(self, t: float, ahead: bool = False) -> None:
        if self.path is None or not self.has_video:
            self.preview.set_layers([])
            return
        trabajo = self._job(t)
        adelante = []
        if ahead:
            paso = self._direction / self.fps
            adelante = [self._job(t + paso * i) for i in range(1, READ_AHEAD + 1)
                        if 0 <= t + paso * i < self.duration]
        self.frames.request([trabajo], adelante)
        self._show()

    def _show(self) -> None:
        if self.path is None or not self.has_video:
            return
        trabajo = self._job(self.playhead)
        frame = self.frames.get(trabajo) or self.frames.latest(KEY)
        self.preview.set_time(self.playhead)
        self.preview.set_layers([Layer(frame)] if frame is not None else [])

    def wait_for_frame(self, timeout: float = 10.0) -> bool:
        """Para las pruebas: espera a que llegue el cuadro del playhead."""
        if self.path is None:
            return False
        ok = self.frames.wait_for([self._job(self.playhead)], timeout)
        self._show()
        return ok

    # --- foco ------------------------------------------------------------

    def focusInEvent(self, event) -> None:
        self._set_focused(True)
        super().focusInEvent(event)

    def mousePressEvent(self, event) -> None:
        self.setFocus()
        super().mousePressEvent(event)

    def set_active(self, activo: bool) -> None:
        """El borde azul de panel activo, como en Premiere."""
        self._set_focused(activo)

    def _set_focused(self, activo: bool) -> None:
        if activo != self._focused:
            self._focused = activo
            self.update()
            if activo:
                self.activated.emit()

    @property
    def active(self) -> bool:
        return self._focused

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(FOCUS if self._focused else QColor(theme.BORDE_FUERTE),
                      1.6 if self._focused else 1))
        p.setBrush(QColor(theme.TARJETA))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        p.end()

    def close_server(self) -> None:
        self.pause()
        self.frames.close()

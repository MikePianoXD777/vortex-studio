"""Reproducción de sonido durante la edición.

Funciona en modo empuje: se le pide a Qt el canal de escritura y se le van
metiendo bloques desde un temporizador. La alternativa —heredar de QIODevice
y dejar que Qt jale— exige acertarle a `bytesAvailable` y a los tamaños
exactos, y cualquier error ahí se oye como chasquidos.

La posición se lee del propio dispositivo, no del reloj de la interfaz: el
audio no se puede acelerar ni saltar sin que se note, así que mandarlo él y
que la imagen lo siga es lo que mantiene la sincronía.
"""

from __future__ import annotations

import traceback
from collections import deque

import av
import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

from vortex_studio.media.audio import LAYOUT, RATE, silence
from vortex_studio.media.mixer import AudioMixer
from vortex_studio.media.strips import LevelTap

CHUNK_MS = 120          # cuánto audio se adelanta en cada empujón
REVERSE_CHUNK = 0.5     # de cuántos segundos son los trozos al tocar hacia atrás
BYTES_PER_FRAME = 4     # estéreo, 16 bits
METER_WINDOW = RATE // 50   # el medidor mide de 20 en 20 ms


class AudioPlayer(QObject):
    """Reproduce la mezcla de las pistas de audio mientras corre el playhead."""

    unavailable = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._sink: QAudioSink | None = None
        self._io = None
        self._frames = None
        self._pending = b""
        self._volume = 1.0
        self._mix: AudioMixer | None = None
        self._tap: LevelTap | None = None   # picos por pista, para el mezclador
        # Para el medidor: (muestra donde empieza la ventana, pico izq, pico der)
        # de lo que ya se mandó a la tarjeta, en orden.
        self._levels: deque = deque(maxlen=50 * 20)
        self._queued = 0            # muestras mandadas desde el arranque
        self._reported = -1         # hasta qué muestra ya se le contó al medidor
        self._total = 0             # muestras que dura el tramo que se está tocando
        self._rate = 1.0            # a qué velocidad suena (J/K/L): 2.0 = el doble

        self._pump = QTimer(self)
        self._pump.setInterval(CHUNK_MS // 2)
        self._pump.timeout.connect(self._push)

        self._format = QAudioFormat()
        self._format.setSampleRate(RATE)
        self._format.setChannelCount(2)
        self._format.setSampleFormat(QAudioFormat.Int16)

    # --- disponibilidad ---------------------------------------------------

    @property
    def available(self) -> bool:
        """Puede no haber tarjeta de sonido: la app tiene que correr igual."""
        device = QMediaDevices.defaultAudioOutput()
        return not device.isNull() and device.isFormatSupported(self._format)

    @property
    def playing(self) -> bool:
        return self._sink is not None

    # --- control ----------------------------------------------------------

    def start(self, clips: list, desde: float, hasta: float, options: dict | None = None,
              rate: float = 1.0, reverse: bool = False) -> bool:
        """Toca la mezcla de `desde` a `hasta`.

        `rate` y `reverse` son el J/K/L de Premiere: a 2× o a 4× el sonido va
        más rápido **sin cambiar el tono** (`atempo`), y hacia atrás suena al
        revés, desde `hasta` hasta `desde`. `position()` sigue contando en
        tiempo de la secuencia, así que la imagen sigue al sonido igual.
        """
        self.stop()
        if not clips or not self.available or hasta <= desde or rate <= 0:
            return False

        try:
            # Mezclador y no un solo `AudioRenderer`: si la voz y la música
            # están encimadas, al editar se tiene que oír lo mismo que va a
            # salir en el archivo final.
            # Los medidores por pista miden la mezcla en el orden en que se
            # arma: hacia atrás los trozos van volteados y no cuadran.
            self._tap = None if reverse else LevelTap(RATE)
            mezcla = AudioMixer(clips, rate=RATE, layout=LAYOUT, fmt="s16", tap=self._tap,
                                **(options or {}))
            cuadros = (_backwards(mezcla, desde, hasta) if reverse
                       else mezcla.stream(desde, hasta))
            if abs(rate - 1.0) > 1e-6:
                cuadros = _tempo(cuadros, rate)
            self._frames = cuadros
            self._rate = rate
            self._mix = mezcla
            self._sink = QAudioSink(QMediaDevices.defaultAudioOutput(), self._format)
            self._sink.setVolume(self._volume)
            self._io = self._sink.start()
        except Exception as error:      # sin permiso, sin servidor de sonido…
            self._sink = None
            self.unavailable.emit(str(error))
            return False

        self._pending = b""
        self._levels.clear()
        self._queued = 0
        self._reported = -1
        self._total = int(round((hasta - desde) / rate * RATE))
        self._push()                    # llenar antes de arrancar el reloj
        self._pump.start()
        return True

    def stop(self) -> None:
        self._pump.stop()
        if self._sink is not None:
            self._sink.stop()
            self._sink = None
        self._io = None
        self._frames = None
        self._mix = None
        self._tap = None
        self._pending = b""
        self._levels.clear()
        self._queued = 0
        self._reported = -1

    def set_volume(self, volume: float) -> None:
        self._volume = max(0.0, min(1.0, volume))
        if self._sink is not None:
            self._sink.setVolume(self._volume)

    def position(self) -> float:
        """Segundos de la secuencia que ya sonaron (a 2×, dos por segundo)."""
        if self._sink is None:
            return 0.0
        return self._sink.processedUSecs() / 1_000_000.0 * self._rate

    def levels(self) -> tuple[float, float, bool]:
        """(pico izquierdo, pico derecho, ¿el limitador actuó?) de lo que suena ahora.

        Los picos van de 0 a 1 y son de la mezcla, antes del volumen del
        monitor: lo que mide un medidor es lo que va a salir en el archivo,
        no cuánto le subiste a tus bocinas.

        Es el más alto de **todo lo que sonó desde la lectura anterior**, no
        solo de la ventana donde cae la posición. Antes era esa ventana y ya:
        la tarjeta avanza a saltos de 21.3 ms —más que los 20 ms de una
        ventana— y la interfaz a veces tarda más entre lectura y lectura, así
        que un golpe corto en una ventana que quedaba en medio nunca llegaba a
        la barra ni a la rayita del pico. Lo mismo para la luz del limitador.
        """
        if self._sink is None or not self._levels:
            return 0.0, 0.0, False
        # Lo que ya salió por la tarjeta, en muestras de salida: `position`
        # cuenta en tiempo de la secuencia (a 2×, el doble), así que se divide.
        ahora = int(self.position() / (getattr(self, "_rate", 1.0) or 1.0) * RATE)
        # Lo que sonó en (previo, ahora]. Si no se avanzó, al menos la muestra
        # de ahora: sin eso la barra se caería a cero entre salto y salto.
        previo = min(self._reported, ahora - 1)
        self._reported = ahora
        izquierdo = derecho = 0.0
        actual = True
        for inicio, izq, der in reversed(self._levels):
            if inicio > ahora:
                continue        # ya se mandó a la tarjeta, pero todavía no suena
            if inicio <= previo and not actual:
                break           # esta ya se contó en la lectura anterior
            izquierdo, derecho = max(izquierdo, izq), max(derecho, der)
            actual = False
        limitado = False
        if self._mix is not None:
            limitado = any(desde <= ahora and desde + largo > previo + 1
                           for desde, largo, _ in self._mix.reductions)
        return izquierdo, derecho, limitado

    def track_levels(self) -> dict[int, tuple[float, float]]:
        """Picos por pista (índice en la secuencia -> (izq, der)) de lo que suena ahora.

        Ya con el fader y el paneo de la pista, como el medidor de una tira
        de Premiere. Mismo criterio que `levels()`: lo más alto desde la
        lectura anterior, para no perder golpes cortos.
        """
        if self._sink is None or self._tap is None:
            return {}
        return self._tap.poll(int(self.position() * RATE))

    def update_strips(self, options: dict) -> None:
        """Mueve fader, paneo y Master con la mezcla andando (se oye en ~1 s)."""
        if self._mix is None:
            return
        self._mix.strips.clear()
        self._mix.strips.update(options.get("strips") or {})
        self._mix.master_db = float(options.get("master_db", 0.0))

    # --- alimentación -----------------------------------------------------

    def _push(self) -> None:
        if self._sink is None or self._io is None:
            return

        libre = self._sink.bytesFree()
        while libre > 0:
            if not self._pending:
                bloque = self._next_block()
                if bloque is None:
                    return              # se acabó la mezcla
                self._pending = bloque

            trozo = self._pending[:libre]
            escritos = self._io.write(trozo)
            if escritos <= 0:
                return
            self._pending = self._pending[escritos:]
            libre -= escritos

    def _next_block(self) -> bytes | None:
        try:
            frame = next(self._frames, None)
        except Exception:
            frame = self._mute_rest()
        if frame is None:
            return None
        # Con formato `s16` el plano ya viene entrelazado; hay que recortar
        # el relleno del final o se cuelan muestras basura entre bloques.
        datos = bytes(frame.planes[0])[: frame.samples * BYTES_PER_FRAME]
        self._measure(datos)
        return datos

    def _mute_rest(self):
        """La mezcla tronó a medio play: lo que falta del tramo va en silencio.

        El error se escapaba por aquí hacia el temporizador o hacia `start()`,
        y de ahí a `MainWindow._play`, que ya había puesto `_playing` y nunca
        arrancaba su reloj: el playhead se quedaba quieto y la barra
        espaciadora solo «pausaba». Cerrar la tarjeta tampoco sirve: la
        ventana sigue tomando la posición de ella, y sin tarjeta el playhead
        regresaría al principio. Con silencio la tarjeta sigue corriendo y el
        play termina donde debía. El error se apunta igual, para saber qué fue.
        """
        traceback.print_exc()
        faltan = max(0, self._total - self._queued)
        self._frames = silence(faltan / RATE, RATE, LAYOUT, "s16")
        return next(self._frames, None)

    def _measure(self, datos: bytes) -> None:
        """Picos por ventana de 20 ms, para el medidor."""
        muestras = np.frombuffer(datos, dtype=np.int16).reshape(-1, 2)
        for inicio in range(0, len(muestras), METER_WINDOW):
            trozo = np.abs(muestras[inicio:inicio + METER_WINDOW].astype(np.int32))
            if len(trozo):
                picos = trozo.max(axis=0) / 32768.0
                self._levels.append((self._queued + inicio, float(picos[0]), float(picos[1])))
        self._queued += len(muestras)


# --- J/K/L -----------------------------------------------------------------

def _backwards(mezcla: AudioMixer, desde: float, hasta: float):
    """La mezcla de `hasta` hacia `desde`, al revés, en trozos de medio segundo.

    No hay forma de decodificar audio hacia atrás: se mezcla cada trozo hacia
    adelante y se voltea. Medio segundo es poco para que la espera de cada
    trozo no se note y mucho para no pagar un salto del decodificador a cada
    rato.
    """
    fin = hasta
    while fin > desde + 1e-6:
        inicio = max(desde, fin - REVERSE_CHUNK)
        partes = []
        for frame in mezcla.stream(inicio, fin):
            datos = np.frombuffer(bytes(frame.planes[0])[: frame.samples * BYTES_PER_FRAME],
                                  dtype=np.int16)
            partes.append(datos.reshape(-1, 2))
        if partes:
            bloque = np.ascontiguousarray(np.concatenate(partes)[::-1])
            salida = av.AudioFrame.from_ndarray(bloque.reshape(1, -1), format="s16",
                                                layout=LAYOUT)
            salida.sample_rate = RATE
            yield salida
        fin = inicio


def _tempo(cuadros, rate: float):
    """Cambia la velocidad del sonido sin cambiar el tono (`atempo`).

    `atempo` va de 0.5 a 100 por instancia: para 0.25× se encadenan dos de
    0.5, como en `media/audio.py`.
    """
    graph = av.filter.Graph()
    entrada = graph.add("abuffer", f"sample_rate={RATE}:sample_fmt=s16"
                                   f":channel_layout={LAYOUT}:time_base=1/{RATE}")
    cadena = [entrada]
    resto = rate
    while resto < 0.5 - 1e-9:
        cadena.append(graph.add("atempo", "0.5"))
        resto /= 0.5
    cadena.append(graph.add("atempo", f"{resto:.6f}"))
    cadena.append(graph.add("aformat", f"sample_fmts=s16:channel_layouts={LAYOUT}"
                                       f":sample_rates={RATE}"))
    sink = graph.add("abuffersink")
    cadena.append(sink)
    for a, b in zip(cadena, cadena[1:]):
        a.link_to(b)
    graph.configure()

    def jalar():
        while True:
            try:
                frame = sink.pull()
            except (av.error.BlockingIOError, av.error.EOFError):
                return
            frame.pts = None
            yield frame

    for frame in cuadros:
        frame.pts = None
        entrada.push(frame)
        yield from jalar()
    try:
        entrada.push(None)
    except Exception:
        return
    yield from jalar()

"""Escribe la secuencia a un archivo de video.

La parte fina es el paso de pixeles: Qt alinea cada renglón de una QImage a
4 bytes y FFmpeg alinea los suyos a su propio `line_size`. Casi nunca
coinciden, así que hay que copiar renglón por renglón. Copiar el buffer
completo de un jalón produce la imagen inclinada clásica.
"""

from __future__ import annotations

import itertools
import os
from fractions import Fraction
from pathlib import Path
from typing import Callable, Iterator

try:
    import av
    from av.audio.fifo import AudioFifo

    HAS_PYAV = True
except ImportError:  # pragma: no cover - depende del entorno
    av = None
    HAS_PYAV = False

# Perfiles de calidad, del más liviano al más pesado.
QUALITY = {
    "Borrador": 28,
    "Normal": 23,
    "Alta": 19,
    "Máxima": 15,
}
DEFAULT_QUALITY = "Normal"


def frame_rate(fps: float) -> Fraction:
    """Los fps como fracción exacta: 29.97 es 30000/1001, no 30.

    Antes se redondeaba a entero. Una secuencia a 29.97 salía a 30 cuadros
    por segundo mientras el audio seguía el reloj real, y la imagen se iba
    adelantando al sonido 67 ms por minuto.
    """
    fps = float(fps) if fps and fps > 0 else 30.0
    ntsc = round(fps * 1.001)
    if abs(fps - ntsc / 1.001) < 0.005 and abs(fps - ntsc) > 0.005:
        return Fraction(ntsc * 1000, 1001)
    return Fraction(fps).limit_denominator(1000)


def image_to_frame(image, width: int, height: int):
    """Convierte una QImage RGB888 en un cuadro de FFmpeg."""
    frame = av.VideoFrame(width, height, "rgb24")
    plane = frame.planes[0]

    source_stride = image.bytesPerLine()
    target_stride = plane.line_size
    source = image.constBits()

    if source_stride == target_stride:
        plane.update(bytes(source)[: target_stride * height])
        return frame

    # Rellenamos hasta el ancho de renglón que pide FFmpeg; lo que sobra de
    # cada renglón es relleno que nadie lee.
    row_bytes = width * 3
    buffer = bytearray(target_stride * height)
    view = memoryview(source)
    for y in range(height):
        start = y * source_stride
        buffer[y * target_stride: y * target_stride + row_bytes] = \
            view[start: start + row_bytes]
    plane.update(bytes(buffer))
    return frame


def _abrir_salida(temporal: Path, codec: str, hardware: bool, quality: str,
                  bitrate_mbps: float | None, rate: Fraction, width: int, height: int,
                  options: dict | None, audio: Iterator | None, audio_rate: int,
                  audio_layout: str, audio_kbps: int):
    """Abre el archivo con el codificador que toca. Devuelve (contenedor, flujo, audio, nombre)."""
    from vortex_studio.media import codecs

    nombre = codecs.codificador(codec, hardware)
    cfg = codecs.configurar(nombre, codec, quality, bitrate_mbps, options)
    container = av.open(str(temporal), mode="w")
    try:
        stream = container.add_stream(nombre, rate=rate)
        stream.width = width
        stream.height = height
        stream.pix_fmt = cfg.pix_fmt
        stream.options = cfg.opciones
        if cfg.bit_rate:
            stream.bit_rate = cfg.bit_rate
        if cfg.etiqueta and temporal.suffix.lower() in (".mp4", ".mov"):
            try:
                stream.codec_context.codec_tag = cfg.etiqueta
            except Exception:       # sin la etiqueta el video sirve igual
                pass
        sound = None
        if audio and codec != codecs.GIF:
            sound = _AudioWriter(container, audio, audio_rate, audio_layout,
                                 codec=codecs.audio_codec_for(temporal.suffix),
                                 kbps=audio_kbps)
    except BaseException:
        container.close()
        raise
    return container, stream, sound, nombre


def export_video(
    path: str | Path,
    frames: Iterator,
    total: int,
    width: int,
    height: int,
    fps: float,
    quality: str = DEFAULT_QUALITY,
    progress: Callable[[int, int], bool] | None = None,
    audio: Iterator | None = None,
    audio_rate: int = 48000,
    audio_layout: str = "stereo",
    options: dict | None = None,
    codec: str = "h264",
    hardware: bool = False,
    bitrate_mbps: float | None = None,
    audio_kbps: int = 192,
    info: dict | None = None,
) -> Path:
    """Codifica los cuadros que entregue `frames` con el códec pedido (H.264 por omisión).

    `options` se suma a las del codificador; el render por segmentos lo usa
    para codificar sin cuadros B (ver `media/segments.py`).

    `hardware` pide la tarjeta NVIDIA si el códec la tiene y de verdad abre. Si
    el codificador falla al abrir (sin NVIDIA, driver ocupado, tamaño que no
    acepta) se vuelve a empezar con el de software, sin que el usuario pierda
    la exportación. `info` (un dict) recibe `encoder` (el que se usó) y
    `fallback` (True si hubo que caer a software).

    `progress` recibe (hechos, total) y devuelve False para cancelar. Si se
    cancela, el archivo a medias se borra: un video truncado que parece
    terminado es peor que no tener archivo.
    """
    if not HAS_PYAV:
        raise RuntimeError("PyAV no está instalado: no se puede exportar")
    from vortex_studio.media import codecs

    path = Path(path)
    # H.264 necesita dimensiones pares; si son impares, el codificador falla.
    width -= width % 2
    height -= height % 2
    if width < 2 or height < 2:
        raise ValueError(f"El cuadro de salida es demasiado chico ({width}×{height}).")

    # Se escribe a un archivo aparte y se mueve al final: cancelar o tronar a
    # medias no debe llevarse el archivo que ya estaba ahí, que bien puede ser
    # la entrega anterior.
    temporal = path.with_name(f"{path.stem}.{os.getpid()}.parte{path.suffix}")
    rate = frame_rate(fps)
    fps = float(rate)
    if codec == codecs.GIF:
        if info is not None:
            info.update(encoder="gif", fallback=False)
        fuente = frames() if callable(frames) else frames
        return _export_gif(path, temporal, iter(fuente), total, width, height, rate, progress)

    if hardware:
        codecs.reintentar_nvenc(codec)      # si la última falló, esta vez se vuelve a probar
    usar_hw = bool(hardware) and codecs.nvenc_available(codec)
    if info is not None:
        info["fallback"] = False

    # Con una función en `frames` y `audio` se puede volver a empezar desde cero
    # si NVENC falla a media exportación; con un iterador solo si falló antes de
    # gastar más que el primer cuadro (lo común: el codificador ni abre).
    primero = _VACIO
    resto = None
    if not callable(frames):
        resto = iter(frames)
        primero = next(resto, _VACIO)

    while True:
        if callable(frames):
            cuadros = iter(frames())
        else:
            cuadros = itertools.chain([] if primero is _VACIO else [primero], resto)
        sonido = audio() if callable(audio) else audio
        try:
            _pasada(temporal, cuadros, total, width, height, rate, quality, progress, sonido,
                    audio_rate, audio_layout, options, codec, usar_hw, bitrate_mbps, audio_kbps,
                    info)
            break
        except _FalloNvenc as fallo:
            temporal.unlink(missing_ok=True)
            reintentable = callable(frames) or fallo.cuadros <= 1
            if reintentable and not callable(audio) and audio is not None and fallo.cuadros > 1:
                reintentable = False
            if not reintentable:
                raise fallo.causa from None
            codecs.marcar_nvenc_roto(codec)
            usar_hw = False
            if info is not None:
                info["fallback"] = True

    os.replace(temporal, path)
    return path


_VACIO = object()


class _FalloNvenc(Exception):
    """El codificador de la tarjeta falló (al abrir o a medias): se puede seguir con software."""

    def __init__(self, causa: BaseException, cuadros: int) -> None:
        super().__init__(str(causa))
        self.causa = causa
        self.cuadros = cuadros       # cuántos cuadros se sacaron de la fuente


def _codificar(stream, frame):
    """Único lugar donde se llama al codificador (así las pruebas pueden hacerlo fallar)."""
    return stream.encode(frame)


def _pasada(temporal, cuadros, total, width, height, rate, quality, progress, audio, audio_rate,
            audio_layout, options, codec, usar_hw, bitrate_mbps, audio_kbps, info) -> None:
    """Una exportación completa al archivo temporal. Lanza `_FalloNvenc` si NVENC se cayó.

    Solo cuentan como falla de la tarjeta los errores del codificador de FFmpeg:
    un error al armar el cuadro, o del disco, no la marca como rota.
    """
    from vortex_studio.media import codecs

    fps = float(rate)
    try:
        container, stream, sound, nombre = _abrir_salida(
            temporal, codec, usar_hw, quality, bitrate_mbps, rate, width, height, options,
            audio, audio_rate, audio_layout, audio_kbps)
    except Exception as error:
        if usar_hw and isinstance(error, (av.error.FFmpegError, ValueError)):
            raise _FalloNvenc(error, 0) from error
        raise
    es_nvenc = usar_hw and nombre in codecs.NVENC.values()
    if info is not None:
        info["encoder"] = nombre

    def codificar(frame, vistos):
        try:
            return list(_codificar(stream, frame))
        except (av.error.FFmpegError, ValueError) as error:
            if es_nvenc:
                raise _FalloNvenc(error, vistos) from error
            raise

    closed = False
    try:
        hechos = 0
        for image in cuadros:
            hechos += 1
            frame = image_to_frame(image, width, height)
            for packet in codificar(frame, hechos):
                container.mux(packet)

            # El audio se va escribiendo al parejo del video en vez de al
            # final: así el muxer no tiene que retener en memoria todos los
            # paquetes de imagen esperando a que llegue el sonido.
            if sound is not None:
                sound.advance(hechos / fps)

            if progress is not None and not progress(hechos, total):
                container.close()
                closed = True
                temporal.unlink(missing_ok=True)
                raise Cancelled()

        if sound is not None:
            sound.finish()
        for packet in codificar(None, max(hechos, 2)):   # vaciar lo que quede en el buffer
            container.mux(packet)
    except BaseException:
        if not closed:
            container.close()
            closed = True
        temporal.unlink(missing_ok=True)
        raise
    finally:
        if not closed:
            container.close()


def _export_gif(path: Path, temporal: Path, cuadros: Iterator, total: int, width: int,
                height: int, rate: Fraction, progress) -> Path:
    """GIF animado con una paleta pensada para todo el clip, en dos pasadas.

    La conversión a 256 colores que hace FFmpeg por su cuenta sale con bandas y
    ruido; con una paleta calculada sobre todo el clip se ve limpio. Pero juntar
    todos los cuadros en memoria para eso crecía sin límite:

    1. los cuadros se van guardando en un archivo temporal (en disco, sin
       comprimir) mientras `palettegen` solo acumula estadísticas de color;
    2. se leen de vuelta de uno en uno y `paletteuse` los codifica con la paleta
       ya hecha.

    La memoria queda en un puñado de cuadros, dure lo que dure el GIF.
    """
    import tempfile

    base = Fraction(1) / rate
    g1 = av.filter.Graph()
    ent1 = g1.add_buffer(width=width, height=height, format="rgb24", time_base=base)
    gen = g1.add("palettegen", args="stats_mode=diff")
    sal1 = g1.add("buffersink")
    ent1.link_to(gen)
    gen.link_to(sal1)
    g1.configure()

    contenedor = None
    cerrado = False
    with tempfile.TemporaryFile(prefix="vortex-gif-") as spool:
        try:
            # --- pasada 1: paleta + cuadros a disco
            hechos = 0
            tamano_cuadro = 0
            for imagen in cuadros:
                cuadro = image_to_frame(imagen, width, height)
                datos = bytes(cuadro.planes[0])
                tamano_cuadro = len(datos)
                spool.write(datos)
                cuadro.pts, cuadro.time_base = hechos, base
                g1.push(cuadro)
                try:
                    sal1.pull()         # sin pedir salida, FFmpeg deja los cuadros en cola
                except (av.error.EOFError, av.error.BlockingIOError):
                    pass
                hechos += 1
                if progress is not None and not progress(hechos, total * 2):
                    raise Cancelled()
            if hechos == 0:
                raise ValueError("No hay cuadros que escribir en el GIF.")
            g1.push(None)
            paleta = sal1.pull()

            # --- pasada 2: leer de disco y pintar con esa paleta
            g2 = av.filter.Graph()
            ent_v = g2.add_buffer(width=width, height=height, format="rgb24", time_base=base)
            ent_p = g2.add_buffer(width=paleta.width, height=paleta.height,
                                  format=paleta.format.name, time_base=base)
            pintar = g2.add("paletteuse", args="dither=bayer:bayer_scale=5")
            sal2 = g2.add("buffersink")
            ent_v.link_to(pintar, 0, 0)
            ent_p.link_to(pintar, 0, 1)
            pintar.link_to(sal2)
            g2.configure()

            contenedor = av.open(str(temporal), mode="w")
            flujo = contenedor.add_stream("gif", rate=rate)
            flujo.width, flujo.height, flujo.pix_fmt = width, height, "pal8"

            salida_n = 0

            def sacar():
                nonlocal salida_n
                while True:
                    try:
                        listo = sal2.pull()
                    except (av.error.EOFError, av.error.BlockingIOError):
                        return
                    listo.pts, listo.time_base = salida_n, base
                    salida_n += 1
                    for paquete in flujo.encode(listo):
                        contenedor.mux(paquete)

            paleta.pts = 0
            paleta.time_base = base
            ent_p.push(paleta)
            ent_p.push(None)
            spool.seek(0)
            for i in range(hechos):
                cuadro = av.VideoFrame(width, height, "rgb24")
                cuadro.planes[0].update(spool.read(tamano_cuadro))
                cuadro.pts, cuadro.time_base = i, base
                ent_v.push(cuadro)
                sacar()
                if progress is not None and not progress(hechos + i + 1, total * 2):
                    raise Cancelled()
            ent_v.push(None)
            sacar()
            for paquete in flujo.encode():
                contenedor.mux(paquete)
        except BaseException:
            if contenedor is not None:
                contenedor.close()
                cerrado = True
            temporal.unlink(missing_ok=True)
            raise
        finally:
            if contenedor is not None and not cerrado:
                contenedor.close()
    os.replace(temporal, path)
    return path


def export_audio(
    path: str | Path,
    audio: Iterator,
    seconds: float,
    progress: Callable[[int, int], bool] | None = None,
    rate: int = 48000,
    layout: str = "stereo",
    codec: str = "aac",
    audio_kbps: int = 192,
) -> Path:
    """Escribe solo el sonido: AAC dentro de un .m4a, o WAV sin comprimir.

    `progress` recibe milisegundos (hechos, total) y devuelve False para
    cancelar. Igual que con el video: si se cancela, el archivo a medias se
    borra.

    Se escribe de medio segundo en medio segundo y no de un jalón, para que
    la barra de progreso se mueva y el botón de cancelar responda.
    """
    if not HAS_PYAV:
        raise RuntimeError("PyAV no está instalado: no se puede exportar")

    path = Path(path)
    total = max(1, int(round(seconds * 1000)))
    # Se escribe a un archivo aparte y se mueve al final: cancelar o tronar a
    # medias no debe llevarse el archivo que ya estaba ahí, que bien puede ser
    # la entrega anterior.
    temporal = path.with_name(f"{path.stem}.{os.getpid()}.parte{path.suffix}")
    container = av.open(str(temporal), mode="w")
    closed = False
    try:
        sound = _AudioWriter(container, audio, rate, layout,
                             codec="pcm_s16le" if codec == "wav" else "aac", kbps=audio_kbps)
        hecho = 0
        while hecho < total:
            hecho = min(total, hecho + 500)
            sound.advance(hecho / 1000.0)
            if progress is not None and not progress(hecho, total):
                container.close()
                closed = True
                temporal.unlink(missing_ok=True)
                raise Cancelled()
        sound.finish()
    except BaseException:
        if not closed:
            container.close()
            closed = True
        temporal.unlink(missing_ok=True)
        raise
    finally:
        if not closed:
            container.close()
    os.replace(temporal, path)
    return path


class Cancelled(Exception):
    """La exportación se detuvo a petición del usuario."""


class _AudioWriter:
    """Escribe la pista de audio en paralelo con la de video.

    El codificador de AAC pide bloques de un tamaño fijo, que casi nunca
    coincide con el de los cuadros que entrega el decodificador. Un FIFO en
    medio absorbe la diferencia; sin él, el codificador rechaza los bloques
    o mete silencios entre uno y otro.
    """

    def __init__(self, container, source: Iterator, rate: int, layout: str,
                 codec: str = "aac", kbps: int | None = None) -> None:
        self.container = container
        self.source = source
        self.rate = rate

        self.stream = container.add_stream(codec, rate=rate)
        self.stream.layout = layout
        if kbps and codec == "aac":
            self.stream.bit_rate = int(kbps) * 1000

        self._fifo = AudioFifo()
        self._written = 0          # muestras ya codificadas
        self._pulled = 0.0         # segundos ya sacados de la fuente
        self._done = False

    def advance(self, until: float) -> None:
        """Asegura que haya audio escrito hasta el segundo `until`."""
        while not self._done and self._pulled < until:
            frame = next(self.source, None)
            if frame is None:
                self._done = True
                break
            self._pulled += frame.samples / float(frame.sample_rate or self.rate)
            frame.pts = None       # el FIFO reasigna las marcas de tiempo
            self._fifo.write(frame)

        self._drain(self.stream.codec_context.frame_size or 1024)

    def _drain(self, size: int) -> None:
        while True:
            chunk = self._fifo.read(size)
            if chunk is None:
                break
            self._emit(chunk)

    def _emit(self, chunk) -> None:
        chunk.pts = self._written
        chunk.time_base = Fraction(1, self.rate)
        self._written += chunk.samples
        for packet in self.stream.encode(chunk):
            self.container.mux(packet)

    def finish(self) -> None:
        for frame in self.source:      # lo que quedara pendiente
            frame.pts = None
            self._fifo.write(frame)

        self._drain(self.stream.codec_context.frame_size or 1024)
        resto = self._fifo.read()
        if resto is not None:
            self._emit(resto)
        for packet in self.stream.encode():
            self.container.mux(packet)

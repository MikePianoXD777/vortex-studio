"""Códecs de exportación: qué codificador usar, con qué opciones y cuánto va a pesar.

Premiere / Media Encoder deja elegir el códec y si se codifica con la tarjeta
de video («Codificación por hardware») o con el procesador («Solo software»).
Aquí está esa decisión, separada del encoder para poder probarla sin escribir
un solo archivo.

Lo importante es la **detección real** de NVENC: que PyAV traiga `h264_nvenc`
no quiere decir que sirva (una máquina sin NVIDIA lo trae igual, y con el
driver ocupado también falla al abrir). Por eso se abre el codificador una vez
con un cuadro de prueba, y el resultado se guarda.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from fractions import Fraction

try:
    import av

    HAS_PYAV = True
except ImportError:  # pragma: no cover - depende del entorno
    av = None
    HAS_PYAV = False

# --- nombres de códec (los que guarda un preset) ---------------------------------
H264 = "h264"
HEVC = "hevc"
AV1 = "av1"
PRORES = "prores"
DNXHR = "dnxhr"
GIF = "gif"
AAC = "aac"
WAV = "wav"

VIDEO_CODECS = (H264, HEVC, AV1, PRORES, DNXHR, GIF)
AUDIO_CODECS = (AAC, WAV)

NOMBRES = {
    H264: "H.264", HEVC: "H.265 (HEVC)", AV1: "AV1", PRORES: "Apple ProRes 422 HQ",
    DNXHR: "DNxHR HQ", GIF: "GIF animado", AAC: "AAC", WAV: "WAV (sin compresión)",
}

# Los que la tarjeta NVIDIA sabe codificar y el nombre de su codificador.
NVENC = {H264: "h264_nvenc", HEVC: "hevc_nvenc", AV1: "av1_nvenc"}
SOFTWARE = {H264: "libx264", HEVC: "libx265", AV1: "libsvtav1",
            PRORES: "prores_ks", DNXHR: "dnxhd", GIF: "gif"}

# Contenedores que aceptan cada códec, y el primero es el de siempre.
CONTENEDORES = {
    H264: (".mp4", ".mov", ".mkv"), HEVC: (".mp4", ".mov", ".mkv"), AV1: (".mp4", ".mkv"),
    PRORES: (".mov",), DNXHR: (".mov",), GIF: (".gif",),
    AAC: (".m4a",), WAV: (".wav",),
}

FORMATOS = {   # lo que ve el usuario en «Formato»
    ".mp4": "MP4", ".mov": "QuickTime (MOV)", ".mkv": "Matroska (MKV)",
    ".gif": "GIF animado", ".m4a": "AAC (M4A)", ".wav": "WAV",
}

# Calidad de siempre (CRF de x264). Las otras escalas se derivan de ella.
CRF = {"Borrador": 28, "Normal": 23, "Alta": 19, "Máxima": 15}


def audio_codec_for(extension: str) -> str:
    """El códec de audio que va bien con ese contenedor (MOV y WAV: sin comprimir)."""
    return "pcm_s16le" if extension.lower() in (".mov", ".wav") else "aac"


# --- detección de NVENC ----------------------------------------------------------

_cache: dict[str, bool] = {}      # solo se guarda lo que ya se vio funcionar
_ausentes: set[str] = set()       # el FFmpeg de esta máquina ni trae ese codificador
_rotos: set[str] = set()          # falló en una exportación: se reintenta al empezar la siguiente
_candado = threading.Lock()


def nvenc_enabled() -> bool:
    """`VORTEX_NVENC=0` lo apaga a la fuerza (máquinas raras, pruebas)."""
    return os.environ.get("VORTEX_NVENC", "1").strip().lower() not in ("0", "no", "false", "off")


def _existe(nombre: str) -> bool:
    if not HAS_PYAV:
        return False
    try:
        av.codec.Codec(nombre, "w")
        return True
    except Exception:
        return False


def _abrir_de_prueba(nombre: str) -> bool:
    """Abre el codificador y le da un cuadro: lo único que dice si de verdad sirve."""
    if not _existe(nombre):
        return False
    try:
        contexto = av.CodecContext.create(nombre, "w")
        contexto.width, contexto.height = 256, 256
        contexto.pix_fmt = "yuv420p"
        contexto.time_base = Fraction(1, 30)
        contexto.framerate = Fraction(30, 1)
        contexto.open()
        cuadro = av.VideoFrame(256, 256, "yuv420p")
        cuadro.pts = 0
        cuadro.time_base = Fraction(1, 30)
        contexto.encode(cuadro)
        contexto.encode(None)
        return True
    except Exception:
        return False


def nvenc_available(codec: str = H264) -> bool:
    """¿Se puede codificar `codec` con la tarjeta NVIDIA?

    Un «sí» se recuerda. Un «no» solo se recuerda si el codificador ni existe:
    que el driver estuviera ocupado un momento no debe dejar la tarjeta
    apagada hasta cerrar el editor, así que ahí se vuelve a probar.
    """
    nombre = NVENC.get(codec)
    if nombre is None or not nvenc_enabled():
        return False
    with _candado:
        if nombre in _rotos or nombre in _ausentes:
            return False
        if _cache.get(nombre):
            return True
    if not _existe(nombre):
        with _candado:
            _ausentes.add(nombre)
        return False
    funciona = _abrir_de_prueba(nombre)
    if funciona:
        with _candado:
            _cache[nombre] = True
    return funciona


def marcar_nvenc_roto(codec: str) -> None:
    """Falló a media exportación: no se vuelve a usar hasta que empiece otra (`reintentar_nvenc`)."""
    nombre = NVENC.get(codec)
    if nombre:
        with _candado:
            _cache.pop(nombre, None)
            _rotos.add(nombre)


def reintentar_nvenc(codec: str) -> None:
    """Al empezar una exportación: si la última falló, se le da otra oportunidad."""
    nombre = NVENC.get(codec)
    if nombre:
        with _candado:
            _rotos.discard(nombre)
            _cache.pop(nombre, None)


def olvidar_deteccion() -> None:
    with _candado:
        _cache.clear()
        _ausentes.clear()
        _rotos.clear()


def codificador(codec: str, hardware: bool) -> str:
    """El nombre del codificador de FFmpeg que se va a usar."""
    if hardware and codec in NVENC and nvenc_available(codec):
        return NVENC[codec]
    return SOFTWARE[codec]


def etiqueta_codificador(codec: str, hardware: bool) -> str:
    """«H.264 NVIDIA» o «H.264»: para el resumen del diálogo."""
    base = NOMBRES.get(codec, codec)
    return f"{base} NVIDIA" if codificador(codec, hardware) in NVENC.values() else base


# --- opciones del codificador ----------------------------------------------------

@dataclass
class ConfigVideo:
    nombre: str
    pix_fmt: str = "yuv420p"
    opciones: dict = field(default_factory=dict)
    bit_rate: int | None = None
    etiqueta: str | None = None         # `hvc1` en MP4 para que QuickTime lo abra


def configurar(nombre: str, codec: str, quality: str = "Normal",
               bitrate_mbps: float | None = None, extra: dict | None = None) -> ConfigVideo:
    """Opciones del codificador `nombre` para `quality` (CRF/CQ) o una tasa de bits.

    Con `bitrate_mbps` la calidad es la tasa que se pide; sin ella, la
    calidad constante (CRF en software y CQ en NVENC), que es lo que Premiere
    llama «VBR de una pasada con calidad objetivo».
    """
    crf = CRF.get(quality, CRF["Normal"])
    bps = int(bitrate_mbps * 1_000_000) if bitrate_mbps else None
    cfg = ConfigVideo(nombre)

    if nombre == "libx264":
        cfg.opciones = {"preset": "medium"}
        if bps:
            cfg.bit_rate = bps
        else:
            cfg.opciones["crf"] = str(crf)
    elif nombre == "libx265":
        cfg.opciones = {"preset": "medium"}
        if bps:
            cfg.bit_rate = bps
        else:
            cfg.opciones["crf"] = str(crf + 5)      # x265 pide ~5 más para verse igual
        cfg.etiqueta = "hvc1"
    elif nombre == "libsvtav1":
        cfg.opciones = {"preset": "8"}
        if bps:
            cfg.bit_rate = bps
        else:
            cfg.opciones["crf"] = str(crf + 12)     # escala 0-63 de AV1
    elif nombre in NVENC.values():
        # p5 + hq: el punto medio de las siete velocidades de NVENC.
        cfg.opciones = {"preset": "p5", "tune": "hq"}
        if bps:
            cfg.bit_rate = bps
            cfg.opciones.update(rc="vbr", maxrate=str(int(bps * 1.5)))
        else:
            cfg.opciones.update(rc="vbr", cq=str(crf + (12 if codec == AV1 else 2)), b="0")
        if codec == HEVC:
            cfg.etiqueta = "hvc1"
    elif nombre == "prores_ks":
        cfg.pix_fmt = "yuv422p10le"
        cfg.opciones = {"profile": "3", "vendor": "apl0"}
    elif nombre == "dnxhd":
        cfg.pix_fmt = "yuv422p"
        cfg.opciones = {"profile": "dnxhr_hq"}
    elif nombre == "gif":
        cfg.pix_fmt = "pal8"
    else:
        raise ValueError(f"Códec desconocido: {nombre}")

    cfg.opciones.update(extra or {})
    return cfg


# --- tamaño estimado --------------------------------------------------------------

# Bits por pixel por cuadro de H.264 en software a cada calidad. Es una cuenta
# gorda: el peso real depende de cuánto se mueva la imagen.
_BPP_H264 = {"Borrador": 0.035, "Normal": 0.07, "Alta": 0.11, "Máxima": 0.18}
_RELATIVO = {H264: 1.0, HEVC: 0.65, AV1: 0.55}
# Mbps de los códecs de edición a 1080p30 (ProRes 422 HQ ≈ 147, DNxHR HQ ≈ 145 en 1080p29.97).
_BPP_EDICION = {PRORES: 147e6 / (1920 * 1080 * 30), DNXHR: 145e6 / (1920 * 1080 * 30)}


def estimar_video_bps(codec: str, ancho: int, alto: int, fps: float, quality: str = "Normal",
                      bitrate_mbps: float | None = None, hardware: bool = False) -> float:
    """Bits por segundo del video."""
    if bitrate_mbps:
        return bitrate_mbps * 1e6
    pixeles = max(1, ancho * alto) * max(1.0, fps)
    if codec in _BPP_EDICION:
        return pixeles * _BPP_EDICION[codec]
    if codec == GIF:
        return pixeles * 0.9        # paleta de 256 colores por cuadro, LZW
    bpp = _BPP_H264.get(quality, _BPP_H264["Normal"]) * _RELATIVO.get(codec, 1.0)
    if hardware and codec in NVENC:
        bpp *= 1.2                  # NVENC pesa algo más que x264 a igual calidad
    return pixeles * bpp


def estimar_audio_bps(codec: str, audio_kbps: int = 192) -> float:
    return 48000 * 2 * 16.0 if codec == WAV else audio_kbps * 1000.0


def estimar_bytes(codec: str, ancho: int, alto: int, fps: float, segundos: float,
                  quality: str = "Normal", bitrate_mbps: float | None = None,
                  hardware: bool = False, con_audio: bool = True,
                  audio_kbps: int = 192) -> int:
    """Tamaño aproximado del archivo, en bytes."""
    segundos = max(0.0, segundos)
    if codec in AUDIO_CODECS:
        return int(estimar_audio_bps(codec, audio_kbps) * segundos / 8)
    bps = estimar_video_bps(codec, ancho, alto, fps, quality, bitrate_mbps, hardware)
    if con_audio and codec != GIF:
        bps += estimar_audio_bps(WAV if codec in (PRORES, DNXHR) else AAC, audio_kbps)
    return int(bps * segundos / 8)


def texto_tamano(n: int) -> str:
    """«120 MB», «1.4 GB»: lo que se ve en el resumen."""
    if n < 1024 * 1024:
        return f"{max(1, round(n / 1024))} KB"
    if n < 1024 ** 3:
        mb = n / 1024 ** 2
        return f"{mb:.0f} MB" if mb >= 10 else f"{mb:.1f} MB"
    return f"{n / 1024 ** 3:.1f} GB"


# --- extensión de la ruta de salida ----------------------------------------------

_EXTENSIONES_CONOCIDAS = set(FORMATOS) | {".avi", ".webm", ".m4v", ".mpg", ".mpeg", ".mxf", ".wmv",
                                          ".flv", ".mp3", ".ogg", ".flac", ".aac", ".ts"}


def con_extension(path, extension: str):
    """Le pone la extensión del formato sin comerse el nombre ni duplicarla.

    «video.mov» con MP4 da «video.mp4». Pero «corte final v1.2» no pierde el
    «.2»: solo se reemplaza lo que de verdad es una extensión de video o audio.
    """
    from pathlib import Path

    path = Path(path)
    extension = extension.lower()
    sufijo = path.suffix.lower()
    if sufijo == extension:
        return path
    if sufijo in _EXTENSIONES_CONOCIDAS:
        return path.with_suffix(extension)
    return Path(f"{path}{extension}")

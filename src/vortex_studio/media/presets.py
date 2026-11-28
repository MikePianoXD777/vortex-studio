"""Presets de exportación: los que se usan, no un panel de cuarenta opciones.

Premiere abre la exportación con decenas de parámetros, y casi todos se
dejan como vienen. Aquí hay cuatro básicos (y abajo los de Media Encoder), y cada uno dice para qué sirve:

- **Tamaño de la secuencia**: sale igual que lo que ves;
- **H.264 1080p** y **H.264 4K**: los dos tamaños que piden redes y
  pantallas;
- **Solo audio**: el sonido en AAC, para un podcast o para mandarle la
  mezcla a alguien.

"1080p" quiere decir **el lado corto** mide 1080. Así un video vertical de
TikTok sale de 1080 × 1920 y no de 608 × 1080, que es lo que daría leerlo
como "1080 de alto".

Python puro: la cuenta de tamaños se prueba sin codificar nada.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

VIDEO = "video"
AUDIO = "audio"


@dataclass(frozen=True)
class ExportPreset:
    name: str
    kind: str = VIDEO
    short_side: int | None = None       # None: el tamaño de la secuencia
    extension: str = ".mp4"
    description: str = ""
    quality: str | None = None      # None: la que se elija en el diálogo
    fps: float | None = None        # None: la de la secuencia
    user: bool = False              # lo guardó el usuario: se puede borrar
    # --- lo de Media Encoder (todo con valor por omisión: los presets.json viejos abren igual)
    codec: str = "h264"             # h264, hevc, av1, prores, dnxhr, gif; o aac / wav si es audio
    width: int | None = None        # tamaño fijo (TikTok 1080×1920); manda sobre short_side
    height: int | None = None
    bitrate_mbps: float | None = None   # None: calidad constante (CRF en CPU, CQ en NVIDIA)
    hardware: str = "auto"          # auto: NVIDIA si hay; hardware; software
    audio_kbps: int = 192


PRESETS = (
    ExportPreset("Tamaño de la secuencia", VIDEO, None, ".mp4",
                 "Igual que el formato de la secuencia."),
    ExportPreset("H.264 1080p", VIDEO, 1080, ".mp4",
                 "Para redes y la mayoría de las pantallas."),
    ExportPreset("H.264 4K", VIDEO, 2160, ".mp4",
                 "Para pantallas grandes o para guardar. Tarda bastante más."),
    ExportPreset("Solo audio (AAC)", AUDIO, None, ".m4a",
                 "Nada más el sonido, con todas las pistas mezcladas.", codec="aac"),
    # --- como los de Premiere / Media Encoder -------------------------------
    ExportPreset("Coincidir con la secuencia (alta calidad)", VIDEO, None, ".mp4",
                 "Mismo tamaño y cuadros que la secuencia, H.264 con calidad alta.",
                 quality="Alta"),
    ExportPreset("YouTube 1080p", VIDEO, 1080, ".mp4",
                 "H.264 Full HD a 16 Mbps, lo que recomienda YouTube.", bitrate_mbps=16.0),
    ExportPreset("YouTube 4K", VIDEO, 2160, ".mp4",
                 "H.264 UHD a 45 Mbps para subir en 4K.", bitrate_mbps=45.0),
    ExportPreset("TikTok / Reels / Shorts 9:16", VIDEO, None, ".mp4",
                 "Vertical 1080×1920 a 12 Mbps.", bitrate_mbps=12.0, width=1080, height=1920),
    ExportPreset("Instagram 4:5", VIDEO, None, ".mp4",
                 "Retrato 1080×1350 a 10 Mbps para el feed.", bitrate_mbps=10.0,
                 width=1080, height=1350),
    ExportPreset("H.265 (HEVC) 4K", VIDEO, 2160, ".mp4",
                 "UHD con la mitad del peso de H.264 a 25 Mbps.", codec="hevc",
                 bitrate_mbps=25.0),
    ExportPreset("ProRes 422 HQ", VIDEO, None, ".mov",
                 "Para seguir editando o entregar a posproducción. Pesa mucho.",
                 codec="prores", hardware="software"),
    ExportPreset("DNxHR HQ", VIDEO, None, ".mov",
                 "Intermedio de Avid, ligero de decodificar. Pesa mucho.",
                 codec="dnxhr", hardware="software"),
    ExportPreset("GIF animado", VIDEO, 480, ".gif",
                 "Imagen en movimiento sin sonido, 480 de lado corto a 20 cuadros.",
                 codec="gif", fps=20.0, hardware="software"),
    ExportPreset("Solo audio (AAC 320 kbps)", AUDIO, None, ".m4a",
                 "El sonido mezclado en AAC de alta calidad.", codec="aac", audio_kbps=320),
    ExportPreset("Solo audio (WAV)", AUDIO, None, ".wav",
                 "El sonido mezclado sin comprimir, para masterizar.", codec="wav"),
)

DEFAULT = PRESETS[0]


# --- presets del usuario --------------------------------------------------------
#
# Los cuatro de fábrica cubren lo común, pero cada quien tiene los suyos: el
# vertical a 60 fps para TikTok, el borrador para mandar a revisión. Se guardan
# en `presets.json`, junto a los atajos, y aparecen en la misma lista.

def presets_path() -> Path:
    from vortex_studio.ui.shortcuts import config_dir
    return config_dir() / "presets.json"


def user_presets() -> list[ExportPreset]:
    try:
        filas = json.loads(presets_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    salida = []
    nombres_fabrica = {p.name for p in PRESETS}
    usados = set(nombres_fabrica)
    for fila in filas if isinstance(filas, list) else []:
        try:
            preset = ExportPreset(**{**fila, "user": True})
        except TypeError:
            continue            # un preset de una versión futura con campos raros
        if preset.name in usados:
            # Uno propio con nombre de fábrica (de antes de los presets de Media
            # Encoder) no se pierde ni pisa al de fábrica: pasa a llamarse «… (propio)».
            nombre = f"{preset.name} (propio)"
            while nombre in usados:
                nombre += " (propio)"
            preset = ExportPreset(**{**asdict(preset), "name": nombre})
        usados.add(preset.name)
        salida.append(preset)
    return salida


def all_presets() -> list[ExportPreset]:
    return list(PRESETS) + user_presets()


def save_user_preset(preset: ExportPreset) -> ExportPreset:
    """Guarda o reemplaza un preset propio. Los de fábrica no se pisan."""
    nombre = preset.name.strip()
    if not nombre:
        raise ValueError("El preset necesita nombre.")
    if nombre in {p.name for p in PRESETS}:
        raise ValueError(f"«{nombre}» es un preset de fábrica; ponle otro nombre.")
    nuevo = ExportPreset(**{**asdict(preset), "name": nombre, "user": True})
    lista = [p for p in user_presets() if p.name != nombre] + [nuevo]
    _write(lista)
    return nuevo


def delete_user_preset(name: str) -> bool:
    lista = user_presets()
    quedan = [p for p in lista if p.name != name]
    if len(quedan) == len(lista):
        return False
    _write(quedan)
    return True


def _write(lista: list[ExportPreset]) -> None:
    ruta = presets_path()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    filas = [{k: v for k, v in asdict(p).items() if k != "user"} for p in lista]
    ruta.write_text(json.dumps(filas, indent=2, ensure_ascii=False), encoding="utf-8")


def by_name(name: str) -> ExportPreset:
    """El preset con ese nombre, de fábrica o propio; el de siempre si no existe."""
    return next((p for p in all_presets() if p.name == name), DEFAULT)


def output_size(preset: ExportPreset, width: int, height: int) -> tuple[int, int]:
    """El tamaño del archivo para una secuencia de `width` × `height`.

    Se escala manteniendo la proporción, y los dos lados quedan pares: H.264
    no acepta lados impares y el codificador truena.
    """
    if preset.kind == AUDIO:
        return 0, 0

    if preset.width and preset.height:
        return max(2, preset.width - preset.width % 2), max(2, preset.height - preset.height % 2)

    if preset.short_side is None or min(width, height) <= 0:
        ancho, alto = width, height
    else:
        factor = preset.short_side / min(width, height)
        ancho, alto = round(width * factor), round(height * factor)

    return max(2, ancho - ancho % 2), max(2, alto - alto % 2)


# --- lo que el encoder necesita saber de un preset ------------------------------

def wants_hardware(preset: ExportPreset) -> bool:
    """¿El preset prefiere la tarjeta de video? (Después se comprueba que sirva.)"""
    return getattr(preset, "hardware", "auto") in ("auto", "hardware")


def encode_args(preset: ExportPreset) -> dict:
    """Los parámetros de `export_video` que salen del preset. Lo usan la cola y la exportación directa."""
    codec = getattr(preset, "codec", "h264") or "h264"
    if preset.kind == AUDIO and codec not in ("aac", "wav"):
        codec = "aac"           # un preset propio de audio guardado antes de que hubiera códecs
    return dict(
        codec=codec,
        hardware=wants_hardware(preset),
        bitrate_mbps=getattr(preset, "bitrate_mbps", None),
        audio_kbps=getattr(preset, "audio_kbps", 192) or 192,
    )


def supports_parallel(preset: ExportPreset) -> bool:
    """El render por segmentos solo sabe H.264 en MP4 con calidad constante (ver `segments.py`)."""
    return (preset.kind == VIDEO and preset.codec == "h264" and preset.extension == ".mp4"
            and not preset.bitrate_mbps)

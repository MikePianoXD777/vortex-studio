"""El catálogo de transiciones de video: nombres, direcciones y carpetas.

Python puro, sin Qt ni NumPy: lo comparten el modelo (qué se guarda en el
clip), el panel de propiedades, el panel Efectos y las pruebas. Cómo se pinta
cada una vive en `ui/transition_fx.py`.

Las tres de siempre —cruzada, a negro y a blanco— las resuelve la pila de
capas con opacidades y un color liso. Las demás (`FX_KINDS`) no se pueden
hacer con opacidad: hay que mezclar los dos cuadros píxel por píxel, y eso
lo hace el compositor.
"""

from __future__ import annotations

from dataclasses import dataclass

CROSS = "Cruzada"
DIP_BLACK = "A negro"
DIP_WHITE = "A blanco"

PUSH = "Empujar"
SLIDE = "Deslizar"
WIPE = "Barrido"
IRIS = "Iris"
ZOOM = "Zoom"
BLUR_CROSS = "Desenfoque cruzado"
SPIN = "Giro"
CLOCK = "Barrido de reloj"
FILM = "Fundido de película"
FLASH = "Destello"

# Direcciones: hacia dónde se mueve la imagen (o el borde del barrido).
LEFT, RIGHT, UP, DOWN = "izquierda", "derecha", "arriba", "abajo"
FOUR_WAYS = (LEFT, RIGHT, UP, DOWN)
CIRCLE, DIAMOND = "círculo", "rombo"
CLOCKWISE, COUNTER = "horario", "antihorario"

# Qué direcciones admite cada una; la primera es la de omisión. Sin entrada =
# no tiene dirección.
DIRECTIONS: dict[str, tuple[str, ...]] = {
    PUSH: FOUR_WAYS,
    SLIDE: FOUR_WAYS,
    WIPE: FOUR_WAYS,
    IRIS: (CIRCLE, DIAMOND),
    SPIN: (CLOCKWISE, COUNTER),
    CLOCK: (CLOCKWISE, COUNTER),
}

FX_KINDS = (PUSH, SLIDE, WIPE, IRIS, ZOOM, BLUR_CROSS, SPIN, CLOCK, FILM, FLASH)
TRANSITIONS = (CROSS, DIP_BLACK, DIP_WHITE) + FX_KINDS

# Para la carpeta del panel Efectos: (carpeta, tipos).
VIDEO_FOLDERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Disolver", (CROSS, DIP_BLACK, DIP_WHITE, BLUR_CROSS, FILM, FLASH)),
    ("Empujar y deslizar", (PUSH, SLIDE)),
    ("Barrido", (WIPE, CLOCK)),
    ("Iris", (IRIS,)),
    ("Zoom", (ZOOM,)),
    ("Movimiento", (SPIN,)),
)

# Transiciones de audio (como las del Premiere): las dos curvas del cruce.
AUDIO_CONSTANT_POWER = "Potencia constante"
AUDIO_CONSTANT_GAIN = "Ganancia constante"
AUDIO_KINDS = (AUDIO_CONSTANT_POWER, AUDIO_CONSTANT_GAIN)

DEFAULT_DURATION = 1.0


def is_fx(kind: str) -> bool:
    return kind in FX_KINDS


def directions_of(kind: str) -> tuple[str, ...]:
    return DIRECTIONS.get(kind, ())


def default_direction(kind: str) -> str:
    opciones = DIRECTIONS.get(kind)
    return opciones[0] if opciones else ""


def valid_direction(kind: str, direction: str) -> str:
    """La dirección si sirve para ese tipo; si no, la de omisión."""
    return direction if direction in DIRECTIONS.get(kind, ()) else default_direction(kind)


@dataclass(frozen=True)
class TransitionOp:
    """Una transición viva dentro de la pila de capas.

    Va **encima** del par que mezcla: las dos capas anteriores de la pila son
    la que sale y la que entra. `progress` va de 0 a 1.
    """

    kind: str
    direction: str
    progress: float


# --- arrastrar y soltar --------------------------------------------------------

TRANSITION_MIME = "application/x-vortex-transition"


def encode_drag(kind: str, direction: str = "", audio: bool = False) -> bytes:
    """Lo que viaja en un arrastre desde el panel Efectos: `audio|tipo|dirección`."""
    return f"{'audio' if audio else 'video'}|{kind}|{direction}".encode("utf-8")


def decode_drag(datos: bytes) -> tuple[str, str, bool] | None:
    """(tipo, dirección, es_de_audio) o None si el arrastre no es válido."""
    try:
        quien, kind, direction = bytes(datos).decode("utf-8").split("|", 2)
    except (ValueError, UnicodeDecodeError):
        return None
    audio = quien == "audio"
    if kind not in (AUDIO_KINDS if audio else TRANSITIONS):
        return None
    return kind, (direction if audio else valid_direction(kind, direction)), audio

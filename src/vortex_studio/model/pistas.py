"""Manejo de pistas como en Premiere: agregar, quitar, alto y huecos.

Python puro, sin Qt. Opera sobre la secuencia en vivo; la ventana registra
el resultado en el historial.

Numeración. Las de video se numeran de abajo hacia arriba (V1 es la de abajo
y la de más arriba del timeline es la última); las de audio y texto, de arriba
hacia abajo. Al agregar o quitar, las pistas que aún llevan su nombre de
fábrica (`V3`, `A2`…) se renumeran para seguir en orden; las que el usuario
renombró no se tocan.
"""

from __future__ import annotations

import math
import re

from vortex_studio.model.project import Sequence, Track
from vortex_studio.model.trims import EPS, _room_left, shift_after

HEIGHT_DEFAULT = 40
HEIGHT_MIN = 20          # minimizada: solo la cabecera
HEIGHT_MAX = 240
HEIGHT_THUMBS = 56       # desde aquí los clips muestran miniaturas / onda grande
HEIGHT_STEP = 16

# Dónde cae una pista nueva.
LAST = "ultima"          # después de la última (arriba en video, abajo en audio)
FIRST = "primera"        # antes de la primera (V1 / A1)
AFTER = "despues"        # después de la pista de referencia

PREFIX = {"video": "V", "audio": "A", "texto": "T"}
_DEFAULT_NAME = re.compile(r"^[VAT]\d+$")


def clamp_height(valor) -> int:
    """El alto dentro de los topes; algo que no es un número finito cae al de fábrica."""
    try:
        valor = float(valor)
    except (TypeError, ValueError):
        return HEIGHT_DEFAULT
    if not math.isfinite(valor):
        return HEIGHT_DEFAULT
    return int(max(HEIGHT_MIN, min(HEIGHT_MAX, round(valor))))


# --- numeración -----------------------------------------------------------

def _in_number_order(sequence: Sequence, kind: str) -> list[Track]:
    pistas = [t for t in sequence.tracks if t.kind == kind]
    return list(reversed(pistas)) if kind == "video" else pistas


def renumber(sequence: Sequence) -> None:
    """Vuelve a poner V1, V2… A1, A2… solo a las pistas con nombre de fábrica."""
    for kind, letra in PREFIX.items():
        for numero, pista in enumerate(_in_number_order(sequence, kind), start=1):
            if not pista.custom_name and _DEFAULT_NAME.match(pista.name or ""):
                pista.name = f"{letra}{numero}"


# --- agregar y quitar -----------------------------------------------------

def _insert_index(sequence: Sequence, kind: str, where: str, ref: Track | None) -> int:
    """Posición en `sequence.tracks` de una pista nueva de ese tipo."""
    mismas = [i for i, t in enumerate(sequence.tracks) if t.kind == kind]
    if where == AFTER and ref is not None and any(ref is t for t in sequence.tracks):
        indice = next(i for i, t in enumerate(sequence.tracks) if t is ref)
        # «Después» es en el orden de numeración: en video eso es hacia arriba.
        return indice if (kind == "video" and ref.kind == "video") else indice + 1
    if kind == "video":
        # La última (arriba) va antes de todas las de video; la primera (V1), después.
        if where == FIRST:
            return (mismas[-1] + 1) if mismas else len(sequence.tracks)
        return mismas[0] if mismas else _fallback_index(sequence, kind)
    if where == FIRST:
        return mismas[0] if mismas else _fallback_index(sequence, kind)
    return (mismas[-1] + 1) if mismas else _fallback_index(sequence, kind)


def _fallback_index(sequence: Sequence, kind: str) -> int:
    """Sin pistas de ese tipo: texto arriba de todo, video después, audio al final."""
    if kind == "texto":
        return 0
    if kind == "video":
        textos = [i for i, t in enumerate(sequence.tracks) if t.kind == "texto"]
        return (textos[-1] + 1) if textos else 0
    return len(sequence.tracks)


def add_track(sequence: Sequence, kind: str = "video", where: str = LAST,
              ref: Track | None = None, name: str | None = None) -> Track:
    nueva = Track(name or f"{PREFIX.get(kind, 'V')}0", kind=kind)
    if kind == "audio":
        nueva.height = HEIGHT_DEFAULT
    sequence.tracks.insert(_insert_index(sequence, kind, where, ref), nueva)
    renumber(sequence)
    return nueva


def add_tracks(sequence: Sequence, video: int = 0, audio: int = 0, where: str = LAST,
               ref: Track | None = None) -> list[Track]:
    """Varias pistas de golpe (el diálogo «Agregar pistas…»). Devuelve las nuevas."""
    nuevas: list[Track] = []
    for kind, cuantas in (("video", video), ("audio", audio)):
        anterior = ref if (ref is not None and ref.kind == kind) else None
        for _ in range(max(0, int(cuantas))):
            donde = where if where != AFTER or anterior is not None else LAST
            pista = add_track(sequence, kind, donde, anterior)
            nuevas.append(pista)
            anterior = pista if where == AFTER else None
    return nuevas


def has_clips(track: Track) -> bool:
    return bool(track.clips)


def remove_track(sequence: Sequence, track: Track) -> bool:
    """Quita la pista con todo lo que lleva. Siempre queda al menos una."""
    if len(sequence.tracks) <= 1 or not any(track is t for t in sequence.tracks):
        return False
    sequence.tracks = [t for t in sequence.tracks if t is not track]
    renumber(sequence)
    return True


# --- alto -----------------------------------------------------------------

def set_height(track: Track, alto) -> int:
    track.height = clamp_height(alto)
    return track.height


def bump_heights(sequence: Sequence, delta: int, kinds=("video", "audio", "texto")) -> bool:
    """Agranda o achica las pistas de esos tipos. Devuelve si algo cambió."""
    cambio = False
    for pista in sequence.tracks:
        if pista.kind in kinds:
            nuevo = clamp_height(pista.height + delta)
            cambio = cambio or nuevo != pista.height
            pista.height = nuevo
    return cambio


def minimize_all(sequence: Sequence) -> None:
    for pista in sequence.tracks:
        pista.height = HEIGHT_MIN


def expand_all(sequence: Sequence) -> None:
    """Todas a un alto con miniaturas y onda grande."""
    for pista in sequence.tracks:
        pista.height = 72 if pista.kind == "video" else 64 if pista.kind == "audio" else HEIGHT_DEFAULT


# --- huecos ---------------------------------------------------------------

def gap_at(track: Track, t: float) -> tuple[float, float] | None:
    """El hueco vacío de la pista que contiene `t`, o None.

    Solo cuenta si hay un clip después: el espacio libre tras el último clip
    no es un hueco, es el resto del timeline. Antes del primer clip, el hueco
    empieza en 0.
    """
    previos = [c for c in track.clips if c.end <= t + EPS]
    siguientes = [c for c in track.clips if c.start >= t - EPS]
    if any(c.start < t - EPS and c.end > t + EPS for c in track.clips):
        return None
    if not siguientes:
        return None
    inicio = max((c.end for c in previos), default=0.0)
    fin = min(c.start for c in siguientes)
    return (inicio, fin) if fin - inicio > EPS else None


def closable(sequence: Sequence, track: Track, inicio: float, fin: float) -> float:
    """Cuánto del hueco se puede cerrar con sync lock: lo que quepa en todas las pistas.

    Como en Premiere: si otra pista tiene un clip pegado al hueco, solo se
    cierra el tramo vacío en todas. Con 0 no hay nada que hacer.
    """
    largo = fin - inicio
    for otra in sequence.tracks:
        if otra.locked and otra is not track:
            continue
        if not any(c.start >= fin - EPS for c in otra.clips):
            continue
        largo = min(largo, _room_left(otra, fin))
    return max(0.0, largo)


def close_gap(sequence: Sequence, track: Track, inicio: float, fin: float) -> float:
    """Borra el hueco con rizo: lo de después se recorre. Devuelve cuánto cerró."""
    if track.locked:
        return 0.0
    cerrado = closable(sequence, track, inicio, fin)
    if cerrado <= EPS:
        return 0.0
    shift_after(sequence, fin, -cerrado)
    return cerrado

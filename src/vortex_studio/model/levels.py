"""Las bandas de volumen y de opacidad: el nivel de un clip, con o sin keyframes.

Es la «banda elástica» de Premiere: en un clip de audio la línea es el volumen
(en dB) y en uno de video, la opacidad. Aquí no hay modelo nuevo: el volumen
vive en `clip.gain` y sus keyframes en `clip.anim["gain"]`, y la opacidad en
`clip.transform.opacity` con sus keyframes en `transform.keys["opacity"]`. Los
mismos que usan «Controles de efectos» y el editor de keyframes; este módulo
solo los lee y escribe con las reglas de la banda.

Python puro, sin Qt: la parte que dibuja y arrastra está en
`ui/timeline_bands.py`.
"""

from __future__ import annotations

import math

from vortex_studio.model import animate
from vortex_studio.model import keyframes as kf

VOLUME = "volumen"
OPACITY = "opacidad"

PATHS = {VOLUME: "gain", OPACITY: "transform.opacity"}

# El volumen de un clip llega a 4.0 lineal (+12 dB); abajo del piso es silencio.
# El tope sale de `animate.PARAMS["gain"]`: una sola constante para la banda, el
# panel y el editor de keyframes.
GAIN_MAX = animate.PARAMS["gain"].maximum
DB_MIN = -40.0
DB_MAX = 20.0 * math.log10(GAIN_MAX)


def gain_to_db(gain: float) -> float:
    return -math.inf if gain <= 1e-6 else 20.0 * math.log10(gain)


def db_to_gain(db: float) -> float:
    """De dB a lineal, con el mismo piso de la banda: por abajo es silencio."""
    if db <= DB_MIN:
        return 0.0
    return min(GAIN_MAX, 10 ** (db / 20.0))


def values_to_fraction(kind: str, valores):
    """Lo mismo que `value_to_y` de la banda pero para todo un arreglo NumPy.

    Devuelve la fracción de arriba (0) a abajo (1) dentro de la banda.
    """
    import numpy as np
    v = np.asarray(valores, dtype=np.float64)
    if kind == VOLUME:
        db = 20.0 * np.log10(np.maximum(v, 1e-6))
        db = np.clip(db, DB_MIN, DB_MAX)
        return (DB_MAX - db) / (DB_MAX - DB_MIN)
    return 1.0 - np.clip(v, 0.0, 1.0)


def band_kind(clip, track_kind: str) -> str | None:
    """Qué banda lleva un clip según su pista; los demás elementos, ninguna."""
    if not hasattr(clip, "transform") or not hasattr(clip, "gain"):
        return None
    return {"audio": VOLUME, "video": OPACITY}.get(track_kind)


def path_of(kind: str) -> str:
    return PATHS[kind]


def clamp(kind: str, value: float) -> float:
    if kind == VOLUME:
        return max(0.0, min(GAIN_MAX, value))
    return max(0.0, min(1.0, value))


def keys(clip, kind: str) -> list:
    return animate.keys_for(clip, PATHS[kind])


def is_animated(clip, kind: str) -> bool:
    return bool(keys(clip, kind))


def value_at(clip, kind: str, local: float) -> float:
    """El nivel en ese instante del clip, lineal para el volumen y 0..1 para la opacidad."""
    return animate.value_at(clip, PATHS[kind], local)


def set_level(clip, kind: str, value: float) -> None:
    """Un solo nivel para todo el clip. Solo vale sin keyframes."""
    animate.set_base(clip, PATHS[kind], clamp(kind, value))


def offset_all(clip, kind: str, originales: list, delta: float) -> None:
    """Sube o baja todos los keyframes por igual, desde sus valores de origen.

    `delta` va en dB para el volumen (subir 3 dB multiplica por igual cada
    punto, aunque estén lejos entre sí) y en fracción de 0 a 1 para la opacidad.
    """
    nuevos = []
    for k in originales:
        valor = kf.value_of(k)
        if kind == VOLUME:
            valor = db_to_gain(gain_to_db(valor) + delta) if valor > 1e-6 else 0.0
        else:
            valor += delta
        nuevos.append([kf.time_of(k), clamp(kind, valor), *k[2:]])
    animate.set_keys_for(clip, PATHS[kind], nuevos)


def add_key(clip, kind: str, local: float, value: float | None = None) -> None:
    """Un keyframe en `local`. Sin valor, el que ya tenía la banda ahí."""
    local = max(0.0, min(clip.duration, local))
    valor = value_at(clip, kind, local) if value is None else clamp(kind, value)
    animate.add_key(clip, PATHS[kind], local, valor)


def move_key(clip, kind: str, old: float, new_local: float, value: float,
             margin: float = 0.01) -> float:
    """Mueve un keyframe sin pasar de sus vecinos. Devuelve su tiempo nuevo."""
    puntos = keys(clip, kind)
    tiempos = [kf.time_of(k) for k in puntos]
    i = next((n for n, t in enumerate(tiempos) if abs(t - old) < 1e-3), None)
    if i is None:
        return old
    bajo = tiempos[i - 1] + margin if i > 0 else 0.0
    alto = tiempos[i + 1] - margin if i + 1 < len(tiempos) else clip.duration
    nuevo = max(bajo, min(alto, new_local))
    animate.set_keys_for(clip, PATHS[kind], kf.move_key(
        puntos, tiempos[i], nuevo, clamp(kind, value), 1e-3))
    return nuevo

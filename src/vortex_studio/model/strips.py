"""La tira de una pista del mezclador: ganancia y paneo.

Python puro. Los «carriles» de `media/mixer.py` no son las pistas del
timeline (dos clips de una misma pista pueden caer en carriles distintos y
viceversa), así que el volumen y el paneo de una pista no se pueden aplicar
al carril. Se aplican **por clip**, según la pista de donde viene, antes de
que el carril se mezcle: `Sequence.audio_mix_options()` arma el mapa
`uid del clip -> Strip`.
"""

from __future__ import annotations

from typing import NamedTuple

FADER_MIN_DB = -60.0        # abajo de esto el fader dice «−∞» y la pista calla
FADER_MAX_DB = 6.0
WINDOW_MS = 20


class Strip(NamedTuple):
    gain: float = 1.0       # lineal
    pan: float = 0.0        # -1 izquierda … +1 derecha
    key: int = 0            # índice de la pista en la secuencia (para el medidor); -1 = sin medidor
    # Paneos de afuera, en orden, para el audio de una anidada: primero va `pan`
    # (el de adentro) y después cada uno de estos (el de la pista que la contiene).
    extra: tuple = ()


def db_to_gain(db: float) -> float:
    """Del fader a lineal. Por debajo del piso es silencio (−∞)."""
    if db <= FADER_MIN_DB:
        return 0.0
    return 10 ** (min(db, FADER_MAX_DB) / 20.0)


def pan_gains(pan: float) -> tuple[float, float]:
    """(izquierda, derecha) de un paneo de −1 a +1.

    Balance, como el paneo de una pista estéreo de Premiere: al centro no
    cambia nada, y hacia un lado el contrario baja hasta callar.
    """
    pan = max(-1.0, min(1.0, float(pan)))
    return min(1.0, 1.0 - pan), min(1.0, 1.0 + pan)

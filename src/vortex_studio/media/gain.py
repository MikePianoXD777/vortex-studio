"""Ganancia de audio: el diálogo «Ganancia de audio» de Premiere (tecla G).

Tres modos sobre los clips seleccionados:

- **Ajustar ganancia a X dB**: el clip queda en X dB (0 dB = volumen original);
- **Ajustar ganancia en X dB**: se suma X dB a lo que ya tenga;
- **Normalizar pico máximo a X dB**: el pico más alto del clip llega a X dB.

El pico se mide renderizando el clip con sus efectos pero sin su volumen ni
sus fundidos —igual que `normalize_loudness`—: lo que se normaliza es el
material, no el resultado de una mezcla anterior.
"""

from __future__ import annotations

import copy
import math

import numpy as np

from vortex_studio.media.audio import AudioRenderer

SET, ADJUST, PEAK = "a", "en", "pico"
MODES = {SET: "Ajustar ganancia a", ADJUST: "Ajustar ganancia en", PEAK: "Normalizar pico máximo a"}
LIMIT_DB = (-96.0, 24.0)            # topes de la ganancia total del clip


def clip_peak(clip) -> float:
    """El pico absoluto (0 a …) del material del clip, a volumen 1. 0 si es mudo."""
    prueba = copy.copy(clip)
    prueba.gain, prueba.fade_in, prueba.fade_out = 1.0, 0.0, 0.0
    prueba.anim = {k: v for k, v in (clip.anim or {}).items() if k != "gain"}
    prueba._xfade = []
    maximo = 0.0
    for frame in AudioRenderer([prueba], measure=True).stream(clip.start, clip.end):
        datos = frame.to_ndarray()
        if datos.size:
            maximo = max(maximo, float(np.max(np.abs(datos))))
    return maximo


def peak_db(clip) -> float:
    """Pico del clip en dB; −inf si es silencio."""
    pico = clip_peak(clip)
    return -math.inf if pico <= 1e-9 else 20.0 * math.log10(pico)


def current_db(clip) -> float:
    return -math.inf if clip.gain <= 0 else 20.0 * math.log10(clip.gain)


def new_gain(clip, mode: str, value: float, peak: float | None = None) -> float | None:
    """La ganancia lineal nueva del clip, o None si no se puede (clip mudo al normalizar)."""
    if mode == SET:
        db = value
    elif mode == ADJUST:
        db = current_db(clip) + value if clip.gain > 0 else value
    elif mode == PEAK:
        pico = clip_peak(clip) if peak is None else peak
        if pico <= 1e-9:
            return None
        db = value - 20.0 * math.log10(pico)
    else:
        raise ValueError(f"modo de ganancia desconocido: {mode}")
    db = max(LIMIT_DB[0], min(LIMIT_DB[1], db))
    return 10 ** (db / 20.0)


def apply(clips: list, mode: str, value: float) -> dict:
    """Aplica la ganancia a cada clip. Devuelve `{clip: ganancia dB nueva}`; los que no se pudieron no salen."""
    hechos = {}
    for clip in clips:
        ganancia = new_gain(clip, mode, value)
        if ganancia is None:
            continue
        clip.gain = ganancia
        hechos[clip] = 20.0 * math.log10(ganancia) if ganancia > 0 else -math.inf
    return hechos

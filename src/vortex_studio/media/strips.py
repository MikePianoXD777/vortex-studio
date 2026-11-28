"""Medidor por pista del mezclador: picos de cada tira mientras suena.

Lo llena el `AudioRenderer` (ya con fader y paneo, como el medidor de una
tira de Premiere) y lo lee el reproductor con la posición de la tarjeta de
sonido. La ganancia y el paneo viven en `model/strips.py`.
"""

from __future__ import annotations

import math
from collections import OrderedDict

import numpy as np

from vortex_studio.model.strips import (  # noqa: F401  (se reexportan)
    FADER_MAX_DB, FADER_MIN_DB, WINDOW_MS, Strip, db_to_gain, pan_gains)


class LevelTap:
    """Picos por pista, en ventanas de 20 ms contadas desde el arranque del play.

    Lo llena el `AudioRenderer` (ya con fader y paneo, como el medidor de una
    tira) y lo lee el reproductor con la posición de la tarjeta de sonido.
    """

    def __init__(self, rate: int, keep_seconds: float = 20.0) -> None:
        self.rate = rate
        self.window = max(1, int(rate * WINDOW_MS / 1000))
        self._max = int(keep_seconds * 1000 / WINDOW_MS)
        self._data: dict[int, OrderedDict] = {}
        self._reported = -1
        self.peak: dict[int, list] = {}         # el pico más alto de toda la corrida

    def record(self, key: int, first_sample: int, datos: np.ndarray) -> None:
        """`datos` es `(canales, n)` en flotante; `first_sample` desde el arranque."""
        n = datos.shape[1]
        if n == 0:
            return
        por_clave = self._data.setdefault(key, OrderedDict())
        maximo = self.peak.setdefault(key, [0.0, 0.0])
        absoluto = np.abs(datos)
        izq = absoluto[0]
        der = absoluto[1] if absoluto.shape[0] > 1 else absoluto[0]
        a = 0
        while a < n:
            ventana = (first_sample + a) // self.window
            b = min(n, (ventana + 1) * self.window - first_sample)
            pl, pr = float(izq[a:b].max()), float(der[a:b].max())
            viejo = por_clave.get(ventana)
            if viejo is not None:
                pl, pr = max(pl, viejo[0]), max(pr, viejo[1])
            por_clave[ventana] = (pl, pr)
            maximo[0], maximo[1] = max(maximo[0], pl), max(maximo[1], pr)
            a = b
        while len(por_clave) > self._max:
            por_clave.popitem(last=False)

    def poll(self, position: int) -> dict[int, tuple[float, float]]:
        """Lo más alto de cada pista desde la lectura anterior hasta `position`."""
        previo = min(self._reported, position - 1)
        self._reported = position
        primera = max(0, previo) // self.window
        ultima = position // self.window
        salida = {}
        for key, ventanas in self._data.items():
            izq = der = 0.0
            for w in range(primera, ultima + 1):
                valor = ventanas.get(w)
                if valor is not None:
                    izq, der = max(izq, valor[0]), max(der, valor[1])
            salida[key] = (izq, der)
        return salida

    def reset(self) -> None:
        self._data.clear()
        self.peak.clear()
        self._reported = -1


def peak_db(pico: float) -> float:
    return -math.inf if pico <= 1e-9 else 20.0 * math.log10(pico)

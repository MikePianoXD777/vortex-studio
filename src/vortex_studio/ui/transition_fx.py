"""Cómo se pintan las transiciones de mezcla (empujar, barrido, iris…).

Cada una recibe el cuadro que sale (`a`), el que entra (`b`) y el avance
`p` de 0 a 1, y devuelve el cuadro mezclado. Todo es NumPy sobre arreglos
`alto × ancho × 3` de `uint8`, sin ciclos por píxel:

- empujar, deslizar y barrido son **rebanadas**: se copian bloques enteros y
  solo la orilla suave del barrido se mezcla;
- iris y reloj usan una cuadrícula de distancias o ángulos que se calcula una
  vez por tamaño y se guarda; en cada cuadro solo se compara con el avance;
- desenfoque y giro se apoyan en Qt (reducir y agrandar con suavizado, o
  rotar con `QPainter`), que ya es C++.

El preview y la exportación pasan por la misma función (`blend_images`, desde
el compositor), así que lo que se ve es lo que sale. En 0 devuelve `a` tal
cual y en 1 devuelve `b`.

Python + NumPy; solo `blend_images` y las ayudas de Qt tocan `QImage`.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QTransform

from vortex_studio.model.transitions import (
    BLUR_CROSS, CIRCLE, CLOCK, CLOCKWISE, DIAMOND, DOWN, FILM, FLASH, IRIS, LEFT, PUSH,
    RIGHT, SLIDE, SPIN, UP, WIPE, ZOOM, valid_direction,
)

SOFT_EDGE = 0.06        # ancho de la orilla suave del barrido, en fracción del cuadro
IRIS_SOFT = 0.08
CLOCK_SOFT = 0.03


def ease(p: float) -> float:
    """Arranque y llegada suaves (smoothstep): el movimiento no se siente seco."""
    p = min(1.0, max(0.0, p))
    return p * p * (3.0 - 2.0 * p)


# --- ayudas ----------------------------------------------------------------

CHUNK = 48      # filas por tanda: las cuentas intermedias caben en la caché del procesador


def _mix(a: np.ndarray, b: np.ndarray, w) -> np.ndarray:
    """a·(1-w) + b·w con w en 0..256 (entero), escalar o un peso por píxel (alto × ancho)."""
    escalar = np.isscalar(w)
    if escalar:
        w = int(w)
        if w <= 0:
            return a
        if w >= 256:
            return b
    out = np.empty_like(a)
    for y in range(0, a.shape[0], CHUNK):
        sa, sb = a[y:y + CHUNK], b[y:y + CHUNK]
        wy = w if escalar else w[y:y + CHUNK, :, None].astype(np.uint16)
        out[y:y + CHUNK] = (sa.astype(np.uint16) * (256 - wy) + sb.astype(np.uint16) * wy) >> 8
    return out


def _axis_blend(a: np.ndarray, b: np.ndarray, w1d: np.ndarray, axis: int) -> np.ndarray:
    """Mezcla con un peso por fila (axis 0) o por columna (axis 1).

    Fuera de la orilla es copiar rebanadas; solo la franja con peso
    intermedio se mezcla de verdad.
    """
    n = w1d.shape[0]
    nada = np.nonzero(w1d > 0)[0]
    if nada.size == 0:
        return a
    lleno = np.nonzero(w1d < 256)[0]
    if lleno.size == 0:
        return b
    lo = int(nada[0])                  # de aquí en adelante hay algo de b
    hi = int(lleno[-1]) + 1            # de aquí en adelante es b entero
    out = a.copy()
    sl = [slice(None)] * 3

    def poner(desde, hasta, origen):
        sl[axis] = slice(desde, hasta)
        out[tuple(sl)] = origen[tuple(sl)]

    if hi < n:
        poner(hi, n, b)
    if hi > lo:
        sl[axis] = slice(lo, hi)
        zona = tuple(sl)
        w = w1d[lo:hi].astype(np.uint16)
        w = w[:, None, None] if axis == 0 else w[None, :, None]
        m = (a[zona].astype(np.uint16) * (256 - w) + b[zona].astype(np.uint16) * w) >> 8
        out[zona] = m.astype(np.uint8)
    return out


def _qimage(arr: np.ndarray) -> QImage:
    h, w = arr.shape[:2]
    buf = np.ascontiguousarray(arr)
    img = QImage(buf.data, w, h, w * 3, QImage.Format_RGB888)
    img._buf = buf          # el QImage no es dueño de los bytes: que no se liberen
    return img


def _array(img: QImage) -> np.ndarray:
    img = img if img.format() == QImage.Format_RGB888 else img.convertToFormat(QImage.Format_RGB888)
    h, w = img.height(), img.width()
    bruto = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.bytesPerLine() * h)
    return bruto.reshape(h, img.bytesPerLine())[:, :w * 3].reshape(h, w, 3)


# --- las transiciones --------------------------------------------------------

def cross(a, b, p):
    return _mix(a, b, round(p * 256))


def push(a, b, p, direction):
    h, w = a.shape[:2]
    out = np.empty_like(a)
    if direction in (LEFT, RIGHT):
        s = int(round(ease(p) * w))
        if direction == LEFT:       # todo se corre a la izquierda; b entra por la derecha
            out[:, :w - s] = a[:, s:]
            out[:, w - s:] = b[:, :s]
        else:
            out[:, s:] = a[:, :w - s]
            out[:, :s] = b[:, w - s:]
    else:
        s = int(round(ease(p) * h))
        if direction == UP:
            out[:h - s] = a[s:]
            out[h - s:] = b[:s]
        else:
            out[s:] = a[:h - s]
            out[:s] = b[h - s:]
    return out


def slide(a, b, p, direction):
    """b se desliza encima de a, que se queda quieto."""
    h, w = a.shape[:2]
    out = a.copy()
    if direction in (LEFT, RIGHT):
        s = int(round(ease(p) * w))
        if s:
            if direction == LEFT:   # entra por la derecha
                out[:, w - s:] = b[:, :s]
            else:
                out[:, :s] = b[:, w - s:]
    else:
        s = int(round(ease(p) * h))
        if s:
            if direction == UP:
                out[h - s:] = b[:s]
            else:
                out[:s] = b[h - s:]
    return out


def wipe(a, b, p, direction):
    """El borde recorre el cuadro; detrás de él se ve b, con orilla suave."""
    h, w = a.shape[:2]
    horizontal = direction in (LEFT, RIGHT)
    n = w if horizontal else h
    suave = max(2, int(n * SOFT_EDGE))
    # Posición del borde: de -suave a n, para empezar y terminar limpios.
    borde = ease(p) * (n + suave) - suave
    x = np.arange(n, dtype=np.float32)
    # El peso crece detrás del borde: b donde x < borde (dirección derecha).
    w1d = np.rint(np.clip((borde + suave - x) / suave * 256.0, 0.0, 256.0)).astype(np.int32)
    if direction in (LEFT, UP):     # el borde viaja hacia el origen: b entra por el final
        w1d = w1d[::-1]
    return _axis_blend(a, b, w1d, 1 if horizontal else 0)


_grids: dict[tuple, np.ndarray] = {}


def _grid(kind: str, h: int, w: int) -> np.ndarray:
    """Distancia (0..1) de cada píxel al centro, o ángulo desde las 12.

    Se calcula a **un cuarto** del tamaño y se guarda: la orilla es suave
    (muchos píxeles de ancho), así que al agrandar la máscara no se nota, y
    se ahorran 16 veces las cuentas por cuadro.
    """
    clave = (kind, h, w)
    g = _grids.get(clave)
    if g is None:
        if len(_grids) > 12:
            _grids.clear()
        qh, qw = max(2, h // 4), max(2, w // 4)
        y = (np.arange(qh, dtype=np.float32) + 0.5 - qh / 2)[:, None] * (h / qh)
        x = (np.arange(qw, dtype=np.float32) + 0.5 - qw / 2)[None, :] * (w / qw)
        if kind == CIRCLE:
            g = np.sqrt(x * x + y * y) / math.hypot(w / 2, h / 2)
        elif kind == DIAMOND:
            g = (np.abs(x) / (w / 2) + np.abs(y) / (h / 2)) / 2
        else:                       # ángulo, desde arriba y en sentido horario
            g = (np.arctan2(x, -y) / (2 * math.pi)) % 1.0
        g = np.ascontiguousarray(g, dtype=np.float32)
        _grids[clave] = g
    return g


def _mask_blend(a, b, g, umbral, suave):
    """b donde `g` queda por debajo del umbral, con orilla suave."""
    h, w = a.shape[:2]
    chico = np.clip((umbral - g) * (256.0 / suave), 0.0, 256.0).astype(np.uint16)
    peso = np.repeat(np.repeat(chico, 4, axis=0), 4, axis=1)
    if peso.shape[0] < h:
        peso = np.pad(peso, ((0, h - peso.shape[0]), (0, 0)), mode="edge")
    if peso.shape[1] < w:
        peso = np.pad(peso, ((0, 0), (0, w - peso.shape[1])), mode="edge")
    peso = peso[:h, :w]
    if not peso.any():
        return a
    if peso.min() >= 256:
        return b
    return _mix(a, b, peso)


def iris(a, b, p, direction):
    h, w = a.shape[:2]
    forma = DIAMOND if direction == DIAMOND else CIRCLE
    g = _grid(forma, h, w)
    # El círculo mide hasta la esquina (1.0); con la orilla suave se sigue un poco.
    return _mask_blend(a, b, g, ease(p) * (1.0 + IRIS_SOFT), IRIS_SOFT)


def clock(a, b, p, direction):
    h, w = a.shape[:2]
    g = _grid("angulo", h, w)
    if direction != CLOCKWISE:
        g = 1.0 - g
    return _mask_blend(a, b, g, p * (1.0 + CLOCK_SOFT), CLOCK_SOFT)


def zoom(a, b, p, direction=""):
    """Acercar y cruzar: a se acerca mientras se funde y b llega acercado y se asienta."""
    e = ease(p)
    h, w = a.shape[:2]
    lienzo = QImage(w, h, QImage.Format_RGB888)
    pintor = QPainter(lienzo)
    pintor.setRenderHint(QPainter.SmoothPixmapTransform)
    for img, escala, opacidad in ((_qimage(a), 1.0 + 0.8 * e, 1.0),
                                  (_qimage(b), 1.0 + 0.8 * (1.0 - e), e)):
        t = QTransform()
        t.translate(w / 2, h / 2)
        t.scale(escala, escala)
        t.translate(-w / 2, -h / 2)
        pintor.setTransform(t)
        pintor.setOpacity(opacidad)
        pintor.drawImage(0, 0, img)
    pintor.end()
    return np.array(_array(lienzo))


def _blur(arr: np.ndarray, f: int) -> np.ndarray:
    if f <= 1:
        return arr
    h, w = arr.shape[:2]
    chico = _qimage(arr).scaled(max(1, w // f), max(1, h // f), Qt.IgnoreAspectRatio,
                                Qt.SmoothTransformation)
    grande = chico.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return np.array(_array(grande))


def blur_cross(a, b, p, direction=""):
    f = 1 + int(round(15 * math.sin(math.pi * p) ** 1.0))
    return _mix(_blur(a, f), _blur(b, f), round(p * 256))


def spin(a, b, p, direction):
    e = ease(p)
    h, w = a.shape[:2]
    signo = 1.0 if direction == CLOCKWISE else -1.0
    fondo = _qimage(_mix(a, b, round(e * 256))).copy()
    pintor = QPainter(fondo)
    pintor.setRenderHint(QPainter.SmoothPixmapTransform)

    def capa(img, angulo, escala, opacidad):
        if opacidad <= 0.0:
            return
        t = QTransform()
        t.translate(w / 2, h / 2)
        t.rotate(angulo)
        t.scale(escala, escala)
        t.translate(-w / 2, -h / 2)
        pintor.setTransform(t)
        pintor.setOpacity(opacidad)
        pintor.drawImage(QRectF(0, 0, w, h), img)

    capa(_qimage(a), signo * 90.0 * e, 1.0 + 0.9 * e, 1.0 - e)
    capa(_qimage(b), -signo * 90.0 * (1.0 - e), 1.0 + 0.9 * (1.0 - e), e)
    pintor.end()
    return np.array(_array(fondo))


_lin = np.arange(256, dtype=np.uint32) ** 2
_sqrt = np.minimum(np.sqrt(np.arange(65026, dtype=np.float32)).round(), 255).astype(np.uint8)


def film(a, b, p, direction=""):
    """Disolver de película: la mezcla se hace en luz (gamma 2), no sobre el código.

    Por eso las sombras no se hunden a la mitad como en una cruzada lineal y
    se parece a lo que hace el celuloide al exponer dos tomas.
    """
    w = round(p * 256)
    if w <= 0:
        return a
    if w >= 256:
        return b
    out = np.empty_like(a)
    for y in range(0, a.shape[0], CHUNK):
        s = (_lin[a[y:y + CHUNK]] * (256 - w) + _lin[b[y:y + CHUNK]] * w) >> 8
        out[y:y + CHUNK] = _sqrt[s]
    return out


def flash(a, b, p, direction=""):
    """Una cruzada rápida con un destello blanco en el corte."""
    base = _mix(a, b, round(ease(min(1.0, max(0.0, (p - 0.2) / 0.6))) * 256))
    fuerza = math.sin(math.pi * p) ** 4 * 0.6
    k = round(fuerza * 256)
    if k <= 0:
        return base
    return _mix(base, np.full_like(base, 255), k)


_RENDERERS = {
    PUSH: push, SLIDE: slide, WIPE: wipe, IRIS: iris, ZOOM: zoom, BLUR_CROSS: blur_cross,
    SPIN: spin, CLOCK: clock, FILM: film, FLASH: flash,
}


def render(kind: str, direction: str, a: np.ndarray, b: np.ndarray, p: float) -> np.ndarray:
    """El cuadro de la transición en el avance `p` (0 = `a`, 1 = `b`)."""
    p = min(1.0, max(0.0, float(p)))
    if a.size == 0 or b.size == 0 or a.shape != b.shape:
        return a            # un cuadro vacío (o de otro tamaño) pasa tal cual
    if p <= 0.0:
        return a
    if p >= 1.0:
        return b
    fn = _RENDERERS.get(kind)
    if fn is None:
        return cross(a, b, p)
    return fn(a, b, p, valid_direction(kind, direction))


def blend_images(kind: str, direction: str, a: QImage, b: QImage, p: float) -> QImage:
    """Lo mismo con `QImage`: lo que llama el compositor."""
    if a.isNull() or b.isNull() or a.width() == 0 or a.height() == 0:
        return a.copy()
    salida = render(kind, direction, _array(a), _array(b), p)
    return _qimage(salida).copy()

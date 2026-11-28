"""Composiciones chicas para las pruebas del modo Diseño."""

import numpy as np

from vortex_studio.design.model import Composition
from vortex_studio.design.render import to_rgba
from vortex_studio.photo.document import KIND_SHAPE, KIND_TEXT, Layer, Transform

ROJO, VERDE, AZUL, BLANCO = "#ff0000", "#00ff00", "#0000ff", "#ffffff"


def comp_vacia(ancho=320, alto=180, duracion=4.0, fps=30.0, **extra) -> Composition:
    return Composition(name="Prueba", width=ancho, height=alto, fps=fps, duration=duracion, **extra)


def caja(comp, cx=160.0, cy=90.0, ancho=80.0, alto=40.0, color=ROJO, nombre="Caja", **extra):
    capa = Layer(kind=KIND_SHAPE, shape="rect", fill=color, name=nombre,
                 transform=Transform(cx, cy, ancho, alto))
    return comp.add(capa, **extra)


def texto(comp, contenido="Hola mundo", cx=160.0, cy=90.0, ancho=280.0, letra=32.0,
          color=BLANCO, **extra):
    capa = Layer(kind=KIND_TEXT, text=contenido, font_family="DejaVu Sans", font_size=letra,
                 bold=True, color=color, align="center", name=contenido[:20],
                 transform=Transform(cx, cy, ancho, letra * 1.2))
    return comp.add(capa, **extra)


def pixeles(imagen) -> np.ndarray:
    """RGBA recto (alto, ancho, 4) de lo que devuelve el compositor."""
    return imagen if isinstance(imagen, np.ndarray) else to_rgba(imagen)


def centro_de_masa(rgba: np.ndarray) -> tuple[float, float]:
    """Dónde está lo pintado (por su alfa)."""
    alfa = rgba[..., 3].astype(float)
    total = alfa.sum()
    if total <= 0:
        return (-1.0, -1.0)
    ys, xs = np.mgrid[0:alfa.shape[0], 0:alfa.shape[1]]
    return float((xs * alfa).sum() / total), float((ys * alfa).sum() / total)

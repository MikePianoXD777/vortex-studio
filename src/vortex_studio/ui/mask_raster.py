"""Rasteriza las máscaras de pluma: del trazado bezier al mapa de opacidad.

Lo usa el compositor, y el compositor lo comparten el preview y la
exportación: por eso lo que se ve en el monitor es lo que sale en el archivo.

El trazado se pinta con `QPainterPath` (antialiasing de Qt, en C++) y el
calado se hace con el mismo truco que ya usaban las máscaras de formas:
encoger y volver a estirar la imagen, que es un desenfoque de caja gratis.
A 1080p con calado tarda unos pocos milisegundos (ver `tests/test_mascara_pluma.py`).

Este módulo no importa el compositor (el compositor lo importa a él); el mapa
de la forma de siempre —rectángulo, círculo, lineal— llega como función.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
)

from vortex_studio.model.mask import (
    MODE_ADD,
    MODE_INTERSECT,
    MODE_SUBTRACT,
    OX,
    OY,
    IX,
    IY,
    VX,
    VY,
    Mask,
    MaskPath,
)

CACHE_LIMIT = 12
CACHE_BYTES = 256 * 1024 * 1024     # tope en memoria, además del de entradas
_cache: dict[tuple, QImage] = {}

_BLANCO = QColor(255, 255, 255)


def clear_cache() -> None:
    _cache.clear()


def _remember(clave: tuple, imagen: QImage) -> None:
    """Guarda el mapa tirando los más viejos hasta caber en entradas y en bytes."""
    peso = imagen.sizeInBytes()
    total = sum(i.sizeInBytes() for i in _cache.values())
    while _cache and (len(_cache) >= CACHE_LIMIT or total + peso > CACHE_BYTES):
        total -= _cache.pop(next(iter(_cache))).sizeInBytes()
    _cache[clave] = imagen


def qpath(path: MaskPath, width: float, height: float, points=None) -> QPainterPath:
    """El trazado como `QPainterPath` en píxeles del cuadro de `width`×`height`."""
    pts = path.points if points is None else points
    salida = QPainterPath()
    if not pts:
        return salida
    salida.setFillRule(Qt.WindingFill)
    salida.moveTo(pts[0][VX] * width, pts[0][VY] * height)
    for i in range(path.n_segments(len(pts))):
        a, b = pts[i % len(pts)], pts[(i + 1) % len(pts)]
        salida.cubicTo(
            QPointF((a[VX] + a[OX]) * width, (a[VY] + a[OY]) * height),
            QPointF((b[VX] + b[IX]) * width, (b[VY] + b[IY]) * height),
            QPointF(b[VX] * width, b[VY] * height))
    if path.closed:
        salida.closeSubpath()
    return salida


def _soften(image: QImage, radio: float) -> QImage:
    """Desenfoque de caja con dos escalados suaves (ver `compositor._soften`)."""
    ancho, alto = image.width(), image.height()
    chico = image.scaled(max(1, int(ancho / radio)), max(1, int(alto / radio)),
                         Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return chico.scaled(ancho, alto, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def _blank(width: int, height: int, fill: bool = False) -> QImage:
    img = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    img.fill(_BLANCO if fill else Qt.transparent)
    return img


def path_alpha(width: int, height: int, path: MaskPath) -> QImage:
    """Mapa de opacidad de **un** trazado: opaco adentro, con su calado,
    expansión, inversión y opacidad ya aplicados."""
    # Mismo tope que las máscaras de formas: un calado absurdo no puede pedir
    # un lienzo de millones de pixeles.
    radio = max(0.0, min(0.5, path.feather)) * height
    if path.feather > 0:
        # Un calado de menos de 1 px (en el preview chico) no se desenfocaba y el
        # preview salía más duro que la exportación: se suaviza como con 1.5 px (con 1 el escalado no cambia nada).
        radio = max(radio, 1.5)
    margen = int(radio * 2) + 2

    forma = qpath(path, width, height)
    forma.translate(margen, margen)
    if abs(path.expansion) > 1e-6:
        trazo = QPainterPathStroker()
        trazo.setWidth(max(1.0, 2.0 * min(0.5, abs(path.expansion)) * height))
        trazo.setJoinStyle(Qt.RoundJoin)
        borde = trazo.createStroke(forma)
        forma = forma.united(borde) if path.expansion > 0 else forma.subtracted(borde)

    lienzo = _blank(width + margen * 2, height + margen * 2)
    painter = QPainter(lienzo)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(_BLANCO)
    painter.drawPath(forma)
    painter.end()

    if radio >= 1.0:
        lienzo = _soften(lienzo, radio)
    recorte = lienzo.copy(margen, margen, width, height)

    if path.invert:
        # `DestinationOut` sobre un lienzo blanco con la forma encima da el negativo.
        negativo = _blank(width, height, fill=True)
        p = QPainter(negativo)
        p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
        p.drawImage(0, 0, recorte)
        p.end()
        recorte = negativo

    if path.opacity < 0.999:
        tenue = _blank(width, height)
        p = QPainter(tenue)
        p.setOpacity(max(0.0, path.opacity))
        p.drawImage(0, 0, recorte)
        p.end()
        recorte = tenue
    return recorte


def mask_image(width: int, height: int, mask: Mask, shape_image=None) -> QImage:
    """El mapa de opacidad de toda la máscara: la forma de siempre y cada
    trazado de pluma combinados en orden, cada uno con su modo.

    `shape_image(width, height, mask)` da el mapa de la forma de siempre;
    esa ya trae su propia inversión, así que aquí se voltea si hace falta.
    Opaco donde la capa se ve: lo recorta `DestinationIn` en el compositor.
    """
    activos = [p for p in mask.paths if p.is_active]
    clave = (width, height, mask.shape if mask.has_shape else None,
             round(mask.x, 4), round(mask.y, 4), round(mask.width, 4),
             round(mask.height, 4), round(mask.rotation, 2),
             round(mask.feather, 4), mask.invert, mask.signature())
    listo = _cache.get(clave)
    if listo is not None:
        return listo

    acc: QImage | None = None
    if mask.has_shape and shape_image is not None:
        # Copia: la imagen es la del caché del compositor y aquí se le pinta encima.
        acc = shape_image(width, height, mask).copy()
        if mask.invert:
            neg = _blank(width, height, fill=True)
            p = QPainter(neg)
            p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
            p.drawImage(0, 0, acc)
            p.end()
            acc = neg

    for trazo in activos:
        m = path_alpha(width, height, trazo)
        if acc is None:
            # Restar o intersecar sin nada antes parten de «toda la capa».
            acc = _blank(width, height, fill=trazo.mode != MODE_ADD)
        p = QPainter(acc)
        p.setCompositionMode({
            MODE_ADD: QPainter.CompositionMode_SourceOver,
            MODE_SUBTRACT: QPainter.CompositionMode_DestinationOut,
            MODE_INTERSECT: QPainter.CompositionMode_DestinationIn,
        }.get(trazo.mode, QPainter.CompositionMode_SourceOver))
        p.drawImage(0, 0, m)
        p.end()

    if acc is None:
        acc = _blank(width, height, fill=True)
    _remember(clave, acc)
    return acc

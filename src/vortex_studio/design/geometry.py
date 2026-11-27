"""Dónde queda cada capa: matrices de la composición, en Python puro.

Una matriz afín es la tupla `(a, b, c, d, tx, ty)`: el punto `(x, y)` de la
capa (medido desde el **centro de su caja**) cae en la composición en
`(a·x + c·y + tx, b·x + d·y + ty)`. Como la escala es pareja, toda matriz de
capa es una semejanza (giro + escala + traslado) y componer padres con hijas
da otra semejanza: por eso una capa con padre se puede «aplanar» a una capa
de Photo (centro, tamaño, giro) sin perder nada.
"""

from __future__ import annotations

import math

from vortex_studio.design import presets
from vortex_studio.design.model import Composition, CompLayer, view
from vortex_studio.model import keyframes as kf

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def compose(m, n):
    """`m ∘ n`: primero `n`, luego `m`."""
    a, b, c, d, tx, ty = m
    e, f, g, h, ux, uy = n
    return (a * e + c * f, b * e + d * f, a * g + c * h, b * g + d * h,
            a * ux + c * uy + tx, b * ux + d * uy + ty)


def invert(m):
    a, b, c, d, tx, ty = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return IDENTITY
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(ia * tx + ic * ty), -(ib * tx + id_ * ty))


def apply(m, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, tx, ty = m
    return a * x + c * y + tx, b * x + d * y + ty


def scale_of(m) -> float:
    return math.hypot(m[0], m[1])


def rotation_of(m) -> float:
    return math.degrees(math.atan2(m[1], m[0]))


def local_matrix(v: CompLayer, off: presets.Offset | None = None, comp_height: float = 1080.0):
    """La matriz de la capa sin su padre. `v` ya es la vista del instante."""
    t = v.layer.transform
    s = v.scale / 100.0
    rot = t.rotation
    x, y = t.cx, t.cy
    if off is not None and not off.neutral:
        s *= off.scale
        rot += off.rotation
        x += off.dx * comp_height
        y += off.dy * comp_height
    r = math.radians(rot)
    a, b = s * math.cos(r), s * math.sin(r)
    c, d = -b, a
    return (a, b, c, d, x - (a * v.anchor_x + c * v.anchor_y), y - (b * v.anchor_x + d * v.anchor_y))


def world_matrix(comp: Composition, cl: CompLayer, t: float, _vistos: frozenset = frozenset(),
                 v: CompLayer | None = None, with_presets: bool = True):
    """La matriz completa de la capa en `t`, con toda su cadena de padres.

    Una hija sigue también la entrada y la salida de su padre: si el fondo
    de un rótulo entra deslizándose, el texto colgado de él entra con él.
    """
    v = v if v is not None else view(cl, t)
    off = presets.layer_offset(v, t) if with_presets else None
    m = local_matrix(v, off, comp.height)
    if cl.parent and cl.parent not in _vistos and cl.id not in _vistos:
        padre = comp.layer(cl.parent)
        if padre is not None:
            m = compose(world_matrix(comp, padre, t, _vistos | {cl.id},
                                     with_presets=with_presets), m)
    return m


def corners(m, width: float, height: float) -> list[tuple[float, float]]:
    w, h = width / 2.0, height / 2.0
    return [apply(m, x, y) for x, y in ((-w, -h), (w, -h), (w, h), (-w, h))]


def reparent(comp: Composition, cl: CompLayer, parent_id: str, t: float) -> bool:
    """Cuelga `cl` de otra capa (o la suelta, con "") **sin que se mueva**.

    Como After Effects: la posición, el giro y la escala de la hija se
    reescriben en el espacio del nuevo padre tal como está en `t`. Si tenía
    keyframes, todos pasan por la misma conversión.
    """
    from vortex_studio.design.model import set_parent

    if parent_id == cl.parent:
        return True
    viejo = comp.layer(cl.parent) if cl.parent else None
    nuevo = comp.layer(parent_id) if parent_id else None
    antes = world_matrix(comp, viejo, t, with_presets=False) if viejo is not None else IDENTITY
    if not set_parent(comp, cl, parent_id):
        return False
    despues = world_matrix(comp, nuevo, t, with_presets=False) if nuevo is not None else IDENTITY
    # hija_mundo = antes ∘ local  →  nueva local = despues⁻¹ ∘ antes ∘ local
    cambio = compose(invert(despues), antes)
    ks, kr = scale_of(cambio), rotation_of(cambio)
    tr = cl.layer.transform

    def puntos(ruta_x, ruta_y):
        px, py = cl.anim.get(ruta_x), cl.anim.get(ruta_y)
        if px and py and len(px) == len(py):
            for kx, ky in zip(px, py):
                kx[1], ky[1] = apply(cambio, kf.value_of(kx), kf.value_of(ky))
    puntos("x", "y")
    tr.cx, tr.cy = apply(cambio, tr.cx, tr.cy)
    for k in cl.anim.get("scale", ()):
        k[1] = kf.value_of(k) * ks
    cl.scale *= ks
    for k in cl.anim.get("rotation", ()):
        k[1] = kf.value_of(k) + kr
    tr.rotation += kr
    return True


def set_anchor(cl: CompLayer, ax: float, ay: float, local: float) -> None:
    """Mueve el punto de anclaje sin mover la capa (compensa la posición)."""
    from vortex_studio.design.model import set_value, value_at

    s = value_at(cl, "scale", local) / 100.0
    r = math.radians(value_at(cl, "rotation", local))
    dx, dy = ax - value_at(cl, "anchor_x", local), ay - value_at(cl, "anchor_y", local)
    a, b = s * math.cos(r), s * math.sin(r)
    mx, my = a * dx - b * dy, b * dx + a * dy
    set_value(cl, "anchor", (ax, ay), local)
    set_value(cl, "position", (value_at(cl, "x", local) + mx, value_at(cl, "y", local) + my), local)

"""Máscaras: dejar ver solo una parte de la capa.

Es lo que en After Effects son las máscaras de capa y en CapCut el botón
"Máscara". La versión de aquí tiene cuatro formas y seis controles, no un
editor de trazados con puntos bezier: con eso se cubre lo que de verdad se
usa —tapar una cara, revelar media pantalla, encerrar algo en un círculo—
sin volverse un programa aparte.

Todo va en fracciones del cuadro, como las posiciones de los títulos, para
que una máscara puesta en 1080p siga en su lugar si la secuencia cambia
de formato.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field, fields

from vortex_studio.model import keyframes as kf

NONE = "Ninguna"
SHAPES = (NONE, "Rectángulo", "Círculo", "Lineal")

# Qué controles tienen sentido en cada forma. La `Lineal` es un corte recto:
# no tiene tamaño, se define por dónde pasa la línea y hacia dónde apunta.
USES_SIZE = {"Rectángulo", "Círculo"}


@dataclass
class Mask:
    """Qué parte de la capa se ve.

    `feather` es el ancho del degradado del borde, también en fracciones
    del cuadro. Con 0 el borde queda duro y se nota el recorte; el valor por
    omisión trae un poco de suavizado porque es lo que se ve bien casi
    siempre y ahorra tener que buscarlo.
    """

    shape: str = NONE
    x: float = 0.50           # centro de la forma, 0 a 1
    y: float = 0.50
    width: float = 0.60       # ancho como fracción del cuadro
    height: float = 0.60
    rotation: float = 0.0     # grados
    feather: float = 0.03     # ancho del degradado del borde
    invert: bool = False      # tapar lo de dentro en vez de lo de fuera
    # Máscaras libres dibujadas con la pluma (ver `MaskPath`). Van junto a la
    # forma de siempre: un proyecto viejo no las trae y se abre igual.
    paths: list = field(default_factory=list)

    @property
    def has_shape(self) -> bool:
        """¿Hay una de las formas de siempre (rectángulo, círculo, lineal)?"""
        return self.shape != NONE and self.shape in SHAPES

    @property
    def has_paths(self) -> bool:
        """¿Hay alguna máscara de pluma ya cerrada, que de verdad recorte?"""
        return any(p.is_active for p in self.paths)

    @property
    def is_off(self) -> bool:
        """Sin forma ni trazado no hay máscara, y el compositor se salta el trabajo."""
        return not self.has_shape and not self.has_paths

    @property
    def uses_size(self) -> bool:
        return self.shape in USES_SIZE

    def reset(self) -> None:
        self.shape = NONE
        self.x, self.y = 0.50, 0.50
        self.width, self.height = 0.60, 0.60
        self.rotation, self.feather = 0.0, 0.03
        self.invert = False
        self.paths = []

    def copy(self) -> "Mask":
        return Mask(self.shape, self.x, self.y, self.width, self.height,
                    self.rotation, self.feather, self.invert,
                    [p.copy() for p in self.paths])

    @classmethod
    def from_dict(cls, data: dict) -> "Mask":
        """Lee una máscara guardada. Lo que falte toma su valor por omisión."""
        base = cls()
        for nombre in ("x", "y", "width", "height", "rotation", "feather"):
            if nombre in data:
                setattr(base, nombre, _num(data[nombre], getattr(base, nombre)))
        if isinstance(data.get("shape"), str):
            base.shape = data["shape"]
        if isinstance(data.get("invert"), (bool, int)):
            base.invert = bool(data["invert"])
        crudas = data.get("paths")
        if isinstance(crudas, list):
            base.paths = [p for p in (MaskPath.from_dict(d) for d in crudas
                                      if isinstance(d, dict)) if p is not None]
        return base

    def signature(self) -> tuple:
        """Algo comparable que cambia si cambia el recorte: la clave del caché."""
        return tuple(p.signature() for p in self.paths if p.is_active)


# --- máscara libre con pluma ------------------------------------------------------

MODE_ADD, MODE_SUBTRACT, MODE_INTERSECT = "Sumar", "Restar", "Intersecar"
MODES = (MODE_ADD, MODE_SUBTRACT, MODE_INTERSECT)

# Un vértice es `[x, y, ix, iy, ox, oy]`: su posición y los manejadores de
# entrada y de salida **relativos a él**, todo en fracciones del cuadro (igual
# que el resto de las máscaras). Manejadores en cero = esquina.
VX, VY, IX, IY, OX, OY = range(6)
MIN_VERTICES = 3


def _num(valor, defecto: float = 0.0, lo: float = -1e3, hi: float = 1e3) -> float:
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return defecto
    return max(lo, min(hi, v)) if math.isfinite(v) else defecto


def vertex(x: float, y: float, ix=0.0, iy=0.0, ox=0.0, oy=0.0) -> list:
    return [float(x), float(y), float(ix), float(iy), float(ox), float(oy)]


@dataclass
class MaskPath:
    """Una máscara libre: un trazado de vértices con curvas bezier.

    Es la máscara de la herramienta Pluma de Premiere. `feather` (calado),
    `expansion` y los trazos van en fracciones de la **altura** del cuadro, así
    una máscara hecha en 1080p sale igual en 4K. `keys` es el trazado animado:
    `[[tiempo, puntos], …]` (o con una interpolación al final); entre dos
    keyframes con el mismo número de vértices los puntos se interpolan.
    """

    name: str = "Máscara"
    points: list = field(default_factory=list)
    closed: bool = False
    mode: str = MODE_ADD
    feather: float = 0.01
    opacity: float = 1.0
    expansion: float = 0.0
    invert: bool = False
    keys: list = field(default_factory=list)

    @property
    def is_active(self) -> bool:
        """Solo una forma cerrada recorta; la que aún se está dibujando no."""
        return self.closed and len(self.points) >= MIN_VERTICES

    @property
    def is_animated(self) -> bool:
        return bool(self.keys)

    def copy(self) -> "MaskPath":
        return copy.deepcopy(self)

    def signature(self) -> tuple:
        return (tuple(tuple(round(c, 5) for c in v) for v in self.points),
                round(self.feather, 5), round(self.opacity, 4),
                round(self.expansion, 5), self.invert, self.mode)

    @classmethod
    def from_dict(cls, d: dict) -> "MaskPath | None":
        puntos = []
        for v in d.get("points") or []:
            if isinstance(v, (list, tuple)) and len(v) >= 2:
                fila = [_num(c) for c in list(v)[:6]]
                puntos.append(fila + [0.0] * (6 - len(fila)))
        claves = []
        for k in d.get("keys") or []:
            if isinstance(k, (list, tuple)) and len(k) >= 2 and isinstance(k[1], (list, tuple)):
                fila = [[_num(c) for c in (list(v) + [0.0] * 6)[:6]]
                        for v in k[1] if isinstance(v, (list, tuple)) and len(v) >= 2]
                claves.append([_num(k[0]), fila] + list(k[2:3]))
        modo = d.get("mode")
        return cls(
            name=str(d.get("name") or "Máscara"),
            points=puntos, closed=bool(d.get("closed")),
            mode=modo if modo in MODES else MODE_ADD,
            feather=_num(d.get("feather"), 0.01, 0.0, 0.5),
            opacity=_num(d.get("opacity"), 1.0, 0.0, 1.0),
            expansion=_num(d.get("expansion"), 0.0, -0.5, 0.5),
            invert=bool(d.get("invert")), keys=claves)

    # --- animación del trazado ---

    def points_at(self, local: float) -> list:
        """Los vértices en ese instante: los fijos, o los interpolados entre keyframes."""
        if not self.keys:
            return self.points
        claves = sorted(self.keys, key=lambda k: k[0])
        if local <= claves[0][0]:
            return claves[0][1]
        if local >= claves[-1][0]:
            return claves[-1][1]
        for a, b in zip(claves, claves[1:]):
            if a[0] <= local <= b[0]:
                if len(a[1]) != len(b[1]) or b[0] - a[0] < 1e-9:
                    return a[1]         # distinto número de vértices: no se mezcla
                interp = kf.interp_of(a, kf.LINEAR)
                p = float(kf.progress((local - a[0]) / (b[0] - a[0]), interp))
                return [[ca + (cb - ca) * p for ca, cb in zip(va, vb)]
                        for va, vb in zip(a[1], b[1])]
        return claves[-1][1]

    def resolved(self, local: float) -> "MaskPath":
        """Copia ya sin animación, con los vértices de ese instante."""
        copia = self.copy()
        copia.points = [list(v) for v in self.points_at(local)]
        copia.keys = []
        return copia

    def set_points_at(self, local: float, points: list) -> None:
        """Cambia el trazado en ese instante. Con animación, es un keyframe."""
        nuevos = [list(v) for v in points]
        if not self.keys:
            self.points = nuevos
            return
        for k in self.keys:
            if abs(k[0] - local) <= kf.TIME_TOLERANCE * 10:
                k[1] = nuevos
                break
        else:
            self.keys.append([local, nuevos])
            self.keys.sort(key=lambda k: k[0])
        self.points = [list(v) for v in self.keys[0][1]]

    def set_animated(self, local: float, on: bool) -> None:
        """El cronómetro del trazado: prendido deja un keyframe con la forma de ahora."""
        if on and not self.keys:
            self.keys = [[local, [list(v) for v in self.points]]]
        elif not on and self.keys:
            self.points = [list(v) for v in self.points_at(local)]
            self.keys = []

    def shift_keys(self, delta: float) -> None:
        for k in self.keys:
            k[0] = round(k[0] + delta, 4)

    # --- geometría ---

    def n_segments(self, n: int | None = None) -> int:
        """Cuántos tramos hay con `n` vértices (los del instante que se mira).

        Con el trazado animado los vértices de ahora pueden ser otro número
        que `self.points`: quien conoce los puntos de su instante pasa `n`.
        """
        n = len(self.points) if n is None else n
        return n if self.closed and n >= 2 else max(0, n - 1)

    @property
    def segment_count(self) -> int:
        return self.n_segments()

    def segment(self, i: int, points: list | None = None):
        """Los cuatro puntos bezier del tramo `i`: inicio, control, control, fin."""
        pts = self.points if points is None else points
        a, b = pts[i % len(pts)], pts[(i + 1) % len(pts)]
        return ((a[VX], a[VY]), (a[VX] + a[OX], a[VY] + a[OY]),
                (b[VX] + b[IX], b[VY] + b[IY]), (b[VX], b[VY]))


def cubic_point(seg, t: float) -> tuple[float, float]:
    p0, c1, c2, p1 = seg
    u = 1.0 - t
    a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
    return (a * p0[0] + b * c1[0] + c * c2[0] + d * p1[0],
            a * p0[1] + b * c1[1] + c * c2[1] + d * p1[1])


def flatten(path: MaskPath, points: list | None = None, steps: int = 16) -> list:
    """El trazado como una poligonal de puntos `(x, y)`, para tocar y medir."""
    pts = path.points if points is None else points
    if len(pts) < 2:
        return [(v[VX], v[VY]) for v in pts]
    salida = []
    for i in range(path.n_segments(len(pts))):
        seg = path.segment(i, pts)
        salida.extend(cubic_point(seg, k / steps) for k in range(steps))
    if not path.closed:
        salida.append((pts[-1][VX], pts[-1][VY]))
    return salida


def point_in_polygon(x: float, y: float, poly: list) -> bool:
    dentro = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            dentro = not dentro
        j = i
    return dentro


def split_segment(points: list, closed: bool, i: int, t: float) -> int:
    """Mete un vértice en el tramo `i` sin cambiar la forma (de Casteljau).

    Devuelve el índice del vértice nuevo.
    """
    n = len(points)
    j = (i + 1) % n
    a, b = points[i], points[j]
    p0, p3 = (a[VX], a[VY]), (b[VX], b[VY])
    c1, c2 = (p0[0] + a[OX], p0[1] + a[OY]), (p3[0] + b[IX], p3[1] + b[IY])

    def mezcla(u, v):
        return (u[0] + (v[0] - u[0]) * t, u[1] + (v[1] - u[1]) * t)

    q0, q1, q2 = mezcla(p0, c1), mezcla(c1, c2), mezcla(c2, p3)
    r0, r1 = mezcla(q0, q1), mezcla(q1, q2)
    s = mezcla(r0, r1)
    a[OX], a[OY] = q0[0] - p0[0], q0[1] - p0[1]
    b[IX], b[IY] = q2[0] - p3[0], q2[1] - p3[1]
    nuevo = vertex(s[0], s[1], r0[0] - s[0], r0[1] - s[1], r1[0] - s[0], r1[1] - s[1])
    points.insert(i + 1, nuevo)
    return i + 1


def can_edit_structure(path: MaskPath) -> bool:
    """¿Se puede agregar o quitar un vértice en todos los keyframes a la vez?
    Sí si el trazado no se anima, o si todos los keyframes tienen los mismos vértices."""
    return not path.keys or len({len(k[1]) for k in path.keys}) == 1


def edit_structure(path: MaskPath, local: float, fn) -> bool:
    """Aplica `fn(puntos)` —que agrega o quita vértices en su lugar— a los vértices
    de ahora y, si el trazado está animado, a los de **cada** keyframe, para que
    la animación siga en pie. Devuelve `False` si los keyframes no tienen los
    mismos vértices: ahí el trazado queda fijo con la forma de ahora y se pierde
    la animación (quien llama avisa)."""
    if not path.keys:
        pts = [list(v) for v in path.points]
        fn(pts)
        path.points = pts
        return True
    if not can_edit_structure(path):
        pts = [list(v) for v in path.points_at(local)]
        fn(pts)
        path.points, path.keys = pts, []
        return False
    for k in path.keys:
        k[1] = [list(v) for v in k[1]]
        fn(k[1])
    path.points = [list(v) for v in path.keys[0][1]]
    return True


def toggle_corner(points: list, closed: bool, i: int) -> bool:
    """Esquina <-> curva (Alt+clic). Devuelve `True` si quedó con curva."""
    v = points[i]
    if any(abs(v[k]) > 1e-9 for k in (IX, IY, OX, OY)):
        v[IX] = v[IY] = v[OX] = v[OY] = 0.0
        return False
    n = len(points)
    prev = points[i - 1] if (i > 0 or closed) else None
    sig = points[(i + 1) % n] if (i < n - 1 or closed) else None
    if prev is not None and sig is not None:
        tx, ty = (sig[VX] - prev[VX]) / 6.0, (sig[VY] - prev[VY]) / 6.0
    elif sig is not None:
        tx, ty = (sig[VX] - v[VX]) / 3.0, (sig[VY] - v[VY]) / 3.0
    elif prev is not None:
        tx, ty = (v[VX] - prev[VX]) / 3.0, (v[VY] - prev[VY]) / 3.0
    else:
        return False
    v[OX], v[OY], v[IX], v[IY] = tx, ty, -tx, -ty
    return True

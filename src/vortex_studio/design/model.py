"""La composición del modo Diseño: capas de Vortex Photo con tiempo.

Una composición es lo que After Effects llama «comp»: un lienzo con tamaño,
cuadros por segundo y duración, y una pila de capas. Cada capa es una capa de
Vortex Photo (`photo.document.Layer`: imagen, texto, forma o ajuste, con sus
filtros, máscara, efectos y modo de fusión) envuelta en un `CompLayer`, que le
agrega lo que hace falta para animarla: cuándo entra y sale, escala, punto de
anclaje, padre, keyframes por propiedad y animaciones listas.

Todo es dato puro (sin Qt): una composición entera cabe en un diccionario de
JSON, igual que un diseño de Photo, y por eso deshacer, guardar y copiar son
triviales. Los píxeles viven en el almacén (`design.link.STORE`).

Tiempos: `inp` y `out` son segundos de la composición. Los keyframes van en
segundos **de la capa** (`t - offset`): mover la barra de la capa mueve
`offset`, `inp` y `out` y los keyframes viajan con ella; recortar una orilla
solo cambia `inp` u `out`, como en After Effects.

Geometría: la caja de la capa mide `transform.width × transform.height`.
«Posición» (`transform.cx`, `transform.cy`) es dónde queda su **punto de
anclaje**, que se mide en píxeles de la capa desde el centro de la caja
(0, 0 = el centro). La capa gira y escala alrededor de ese punto.
"""

from __future__ import annotations

import copy
import math
import uuid
from dataclasses import dataclass, field

from vortex_studio.model import keyframes as kf
from vortex_studio.photo.document import (
    KIND_ADJUST,
    KIND_IMAGE,
    KIND_SHAPE,
    KIND_TEXT,
    Layer,
    layer_from_dict,
    layer_to_dict,
)

FORMAT_VERSION = 1

UNITS = ("char", "word", "line")
UNIT_NAMES = {"char": "Por letra", "word": "Por palabra", "line": "Por renglón"}


def new_id() -> str:
    return uuid.uuid4().hex[:12]


# --- colores -----------------------------------------------------------------
# Un color animado son cuatro pistas de números (r, g, b, a). En reposo es el
# texto de siempre: «#rrggbb», o «#aarrggbb» si tiene transparencia (el orden
# de Qt, que es el que entiende el motor de Photo).

def parse_hex(texto, omision=(255, 255, 255, 255)) -> tuple[float, float, float, float]:
    if not isinstance(texto, str) or not texto.startswith("#"):
        return omision
    h = texto[1:]
    try:
        if len(h) == 3:
            return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), 255)
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
        if len(h) == 8:
            return (int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16), int(h[0:2], 16))
    except ValueError:
        pass
    return omision


def to_hex(r, g, b, a=255) -> str:
    r, g, b, a = (int(min(255, max(0, round(float(v))))) for v in (r, g, b, a))
    return f"#{r:02x}{g:02x}{b:02x}" if a >= 255 else f"#{a:02x}{r:02x}{g:02x}{b:02x}"


# --- la capa -------------------------------------------------------------------

@dataclass
class TextAnimator:
    """Animador de texto por carácter, como los de After Effects pero de un
    solo control: «Avance» (0…100, animable) barre el texto; las unidades que
    todavía no alcanza están desplazadas, encogidas, giradas o transparentes
    según estos valores, y llegan a su lugar escalonadas."""
    enabled: bool = False
    unit: str = "char"            # "char" | "word" | "line"
    dx: float = 0.0               # px de la composición
    dy: float = 40.0
    scale: float = 100.0          # % de la unidad antes de llegar
    rotation: float = 0.0         # grados
    opacity: float = 0.0          # 0…100
    blur: float = 0.0             # px
    overlap: float = 70.0         # 0 = una por una, 100 = todas a la vez
    progress: float = 100.0       # animable: ruta «ta_progress»
    from_end: bool = False        # barre de la última a la primera


@dataclass
class Counter:
    """Texto que cuenta: muestra el número de «Contador» (animable)."""
    enabled: bool = False
    value: float = 0.0            # animable: ruta «counter»
    decimals: int = 0
    prefix: str = ""
    suffix: str = ""
    thousands: bool = True


@dataclass
class CompLayer:
    layer: Layer = field(default_factory=Layer)
    inp: float = 0.0
    out: float = 5.0
    offset: float = 0.0           # el cero del tiempo de la capa, en la composición
    scale: float = 100.0          # %
    anchor_x: float = 0.0         # px de la capa, desde el centro de la caja
    anchor_y: float = 0.0
    blur: float = 0.0             # desenfoque de la capa entera, px de la composición
    reveal: float = 100.0         # texto: % de caracteres ya escritos
    parent: str = ""              # id de la capa que la lleva (posición, giro y escala)
    motion_blur: bool = True      # solo cuenta si la composición lo tiene encendido
    # Animaciones listas (ver `design/presets.py`): se guarda el nombre y la
    # duración, no los keyframes, igual que `model/animation.py`.
    anim_in: str = ""
    anim_in_time: float = 0.6
    anim_out: str = ""
    anim_out_time: float = 0.5
    anim_unit: str = ""           # "" = la capa entera; "char"/"word"/"line" = escalonado
    animator: TextAnimator = field(default_factory=TextAnimator)
    counter: Counter = field(default_factory=Counter)
    # Ruta → keyframes (`model/keyframes.py`), en segundos de la capa.
    anim: dict = field(default_factory=dict)
    # Gráficos esenciales: lo que la plantilla deja cambiar desde el editor de
    # video. Vacío = todo lo razonable para su tipo.
    label: str = ""               # cómo se llama el campo («Nombre», «Cargo»…)
    solo: bool = False
    # Diseño adaptable: esta capa abraza a un texto (su id). Ver `design/layout.py`.
    hug: str = ""
    hug_pad: float = 0.0          # margen a cada lado, px
    hug_side: str = ""            # "" = lo envuelve; "left"/"right" = se pega a ese lado

    @property
    def id(self) -> str:
        return self.layer.id

    @property
    def name(self) -> str:
        return self.layer.name or default_name(self.layer)

    @property
    def kind(self) -> str:
        return self.layer.kind

    def local(self, t: float) -> float:
        return t - self.offset

    def active(self, t: float) -> bool:
        return self.inp - 1e-9 <= t < self.out - 1e-9

    def copy(self, *, new_identity: bool = False) -> "CompLayer":
        nueva = clayer_from_dict(clayer_to_dict(self))
        if new_identity:
            nueva.layer.id = uuid.uuid4().hex
        return nueva


def default_name(layer: Layer) -> str:
    if layer.kind == KIND_TEXT:
        primero = layer.text.strip().splitlines()[0] if layer.text.strip() else "Texto"
        return primero[:28]
    if layer.kind == KIND_SHAPE:
        return {"rect": "Rectángulo", "ellipse": "Elipse", "triangle": "Triángulo",
                "star": "Estrella", "line": "Línea", "arrow": "Flecha",
                "heart": "Corazón"}.get(layer.shape, "Forma")
    if layer.kind == KIND_ADJUST:
        return "Capa de ajuste"
    return "Imagen"


@dataclass
class Composition:
    name: str = "Composición 1"
    id: str = field(default_factory=new_id)
    width: int = 1920
    height: int = 1080
    fps: float = 30.0
    duration: float = 5.0
    background: str | None = None        # None = transparente (lo normal para un gráfico)
    motion_blur: bool = False
    shutter: float = 180.0               # grados del obturador
    layers: list[CompLayer] = field(default_factory=list)      # layers[0] = la del fondo
    # Plantillas: en qué grupo de «Examinar» sale y su descripción.
    category: str = ""
    note: str = ""

    def layer(self, layer_id: str) -> CompLayer | None:
        return next((c for c in self.layers if c.layer.id == layer_id), None)

    def index(self, layer_id: str) -> int:
        return next((i for i, c in enumerate(self.layers) if c.layer.id == layer_id), -1)

    @property
    def frame(self) -> float:
        return 1.0 / max(1.0, float(self.fps))

    def snap(self, t: float) -> float:
        return round(t * self.fps) / max(1.0, self.fps)

    def assets(self) -> set[str]:
        usados = set()
        for c in self.layers:
            if c.layer.asset:
                usados.add(c.layer.asset)
            if c.layer.mask:
                usados.add(c.layer.mask)
        return usados

    def copy(self, *, new_identity: bool = False) -> "Composition":
        nueva = comp_from_dict(comp_to_dict(self))
        if new_identity:
            nueva.id = new_id()
        return nueva

    def add(self, layer: Layer, **extra) -> CompLayer:
        """Agrega una capa de Photo arriba, viva toda la composición."""
        capa = CompLayer(layer=layer, inp=0.0, out=self.duration, **extra)
        self.layers.append(capa)
        return capa


# --- propiedades animables -----------------------------------------------------
# Cada propiedad de la línea de tiempo (una fila con su cronómetro) son una o
# más **rutas** numéricas: Posición son `x` e `y`; un color, sus cuatro canales.

def _attr(obj_path: str):
    partes = obj_path.split(".")

    def leer(cl: CompLayer) -> float:
        o = cl
        for p in partes:
            o = getattr(o, p)
        return float(o)

    def poner(cl: CompLayer, v: float) -> None:
        o = cl
        for p in partes[:-1]:
            o = getattr(o, p)
        actual = getattr(o, partes[-1])
        setattr(o, partes[-1], int(round(v)) if isinstance(actual, int)
                and not isinstance(actual, bool) else float(v))
    return leer, poner


def _color(obj_path: str, canal: int):
    partes = obj_path.split(".")

    def _dueno(cl):
        o = cl
        for p in partes[:-1]:
            o = getattr(o, p)
        return o

    def leer(cl: CompLayer) -> float:
        return float(parse_hex(getattr(_dueno(cl), partes[-1]))[canal])

    def poner(cl: CompLayer, v: float) -> None:
        o = _dueno(cl)
        c = list(parse_hex(getattr(o, partes[-1])))
        c[canal] = v
        setattr(o, partes[-1], to_hex(*c))
    return leer, poner


def _percent(obj_path: str):
    leer0, poner0 = _attr(obj_path)
    return (lambda cl: leer0(cl) * 100.0), (lambda cl, v: poner0(cl, v / 100.0))


ACCESS: dict[str, tuple] = {
    "x": _attr("layer.transform.cx"),
    "y": _attr("layer.transform.cy"),
    "scale": _attr("scale"),
    "rotation": _attr("layer.transform.rotation"),
    "opacity": _percent("layer.opacity"),
    "anchor_x": _attr("anchor_x"),
    "anchor_y": _attr("anchor_y"),
    "width": _attr("layer.transform.width"),
    "height": _attr("layer.transform.height"),
    "blur": _attr("blur"),
    "font_size": _attr("layer.font_size"),
    "letter_spacing": _attr("layer.letter_spacing"),
    "line_height": _attr("layer.line_height"),
    "reveal": _attr("reveal"),
    "ta_progress": _attr("animator.progress"),
    "counter": _attr("counter.value"),
    "stroke_width": _attr("layer.stroke_width"),
    "corner_radius": _attr("layer.corner_radius"),
    "filter_intensity": _attr("layer.filter.intensity"),
    "shadow_opacity": _percent("layer.effects.shadow.opacity"),
    "shadow_blur": _attr("layer.effects.shadow.blur"),
    "shadow_dx": _attr("layer.effects.shadow.dx"),
    "shadow_dy": _attr("layer.effects.shadow.dy"),
    "outline_width": _attr("layer.effects.outline.width"),
    "glow_radius": _attr("layer.effects.glow.radius"),
    "glow_opacity": _percent("layer.effects.glow.opacity"),
}
for _campo in ("exposure", "contrast", "saturation", "vibrance", "temperature", "tint",
               "highlights", "shadows", "blur", "vignette", "clarity"):
    ACCESS[f"adj_{_campo}"] = _attr(f"layer.adjustments.{_campo}")
for _nombre, _ruta in (("color", "layer.color"), ("fill", "layer.fill"), ("stroke", "layer.stroke")):
    for _i, _c in enumerate("rgba"):
        ACCESS[f"{_nombre}.{_c}"] = _color(_ruta, _i)


@dataclass(frozen=True)
class Prop:
    id: str
    label: str
    group: str
    paths: tuple
    kind: str = "num"            # "num" | "xy" | "color"
    lo: float = -1e6
    hi: float = 1e6
    step: float = 1.0
    unit: str = ""
    kinds: tuple = ()            # tipos de capa; vacío = todas
    decimals: int = 1


def _n(id_, label, group, lo, hi, step=1.0, unit="", kinds=(), decimals=1, path=None):
    return Prop(id_, label, group, (path or id_,), "num", lo, hi, step, unit, kinds, decimals)


_TEXTO, _FORMA, _IMAGEN = (KIND_TEXT,), (KIND_SHAPE,), (KIND_IMAGE,)
_CON_EFECTOS = (KIND_TEXT, KIND_SHAPE, KIND_IMAGE)

PROPS: dict[str, Prop] = {p.id: p for p in (
    Prop("position", "Posición", "Transformar", ("x", "y"), "xy", unit="px"),
    _n("scale", "Escala", "Transformar", 0.0, 2000.0, 1.0, "%"),
    _n("rotation", "Rotación", "Transformar", -36000.0, 36000.0, 1.0, "°"),
    _n("opacity", "Opacidad", "Transformar", 0.0, 100.0, 1.0, "%", decimals=0),
    Prop("anchor", "Punto de anclaje", "Transformar", ("anchor_x", "anchor_y"), "xy", unit="px"),
    Prop("size", "Tamaño de la caja", "Transformar", ("width", "height"), "xy", 1.0, 16000.0,
         unit="px", kinds=(KIND_SHAPE, KIND_ADJUST)),
    _n("blur", "Desenfoque", "Transformar", 0.0, 400.0, 1.0, "px"),
    Prop("color", "Color", "Texto", tuple(f"color.{c}" for c in "rgba"), "color", 0, 255,
         kinds=_TEXTO),
    _n("font_size", "Tamaño de letra", "Texto", 1.0, 2000.0, 1.0, "px", _TEXTO),
    _n("letter_spacing", "Espacio entre letras", "Texto", -100.0, 400.0, 0.5, "px", _TEXTO),
    _n("reveal", "Escritura", "Texto", 0.0, 100.0, 1.0, "%", _TEXTO, 0),
    _n("ta_progress", "Animador: avance", "Texto", 0.0, 100.0, 1.0, "%", _TEXTO, 0),
    _n("counter", "Contador", "Texto", -1e12, 1e12, 1.0, "", _TEXTO, 2),
    Prop("fill", "Relleno", "Forma", tuple(f"fill.{c}" for c in "rgba"), "color", 0, 255,
         kinds=_FORMA),
    Prop("stroke", "Color del borde", "Forma", tuple(f"stroke.{c}" for c in "rgba"), "color",
         0, 255, kinds=_FORMA),
    _n("stroke_width", "Grosor del borde", "Forma", 0.0, 400.0, 0.5, "px", _FORMA),
    _n("corner_radius", "Esquinas", "Forma", 0.0, 4000.0, 1.0, "px", _FORMA),
    _n("filter_intensity", "Intensidad del filtro", "Imagen", 0.0, 100.0, 1.0, "%",
       (KIND_IMAGE, KIND_ADJUST), 0),
    _n("adj_exposure", "Exposición", "Imagen", -300.0, 300.0, 1.0, "", (KIND_IMAGE, KIND_ADJUST), 0),
    _n("adj_contrast", "Contraste", "Imagen", -100.0, 100.0, 1.0, "", (KIND_IMAGE, KIND_ADJUST), 0),
    _n("adj_saturation", "Saturación", "Imagen", -100.0, 100.0, 1.0, "", (KIND_IMAGE, KIND_ADJUST), 0),
    _n("adj_vibrance", "Intensidad", "Imagen", -100.0, 100.0, 1.0, "", (KIND_IMAGE, KIND_ADJUST), 0),
    _n("adj_temperature", "Temperatura", "Imagen", -100.0, 100.0, 1.0, "", (KIND_IMAGE, KIND_ADJUST), 0),
    _n("adj_tint", "Tinte", "Imagen", -100.0, 100.0, 1.0, "", (KIND_IMAGE, KIND_ADJUST), 0),
    _n("adj_highlights", "Luces", "Imagen", -100.0, 100.0, 1.0, "", (KIND_IMAGE, KIND_ADJUST), 0),
    _n("adj_shadows", "Sombras", "Imagen", -100.0, 100.0, 1.0, "", (KIND_IMAGE, KIND_ADJUST), 0),
    _n("adj_blur", "Desenfoque de la foto", "Imagen", 0.0, 100.0, 1.0, "", (KIND_IMAGE, KIND_ADJUST), 0),
    _n("adj_vignette", "Viñeta", "Imagen", 0.0, 100.0, 1.0, "", (KIND_IMAGE, KIND_ADJUST), 0),
    _n("shadow_opacity", "Sombra: opacidad", "Efectos", 0.0, 100.0, 1.0, "%", _CON_EFECTOS, 0),
    _n("shadow_blur", "Sombra: suavidad", "Efectos", 0.0, 300.0, 1.0, "px", _CON_EFECTOS),
    Prop("shadow_offset", "Sombra: distancia", "Efectos", ("shadow_dx", "shadow_dy"), "xy",
         unit="px", kinds=_CON_EFECTOS),
    _n("outline_width", "Contorno: grosor", "Efectos", 0.0, 200.0, 0.5, "px", _CON_EFECTOS),
    _n("glow_radius", "Brillo: radio", "Efectos", 0.0, 300.0, 1.0, "px", _CON_EFECTOS),
    _n("glow_opacity", "Brillo: opacidad", "Efectos", 0.0, 100.0, 1.0, "%", _CON_EFECTOS, 0),
)}

# Las que se ven siempre al desplegar una capa; las demás aparecen si están
# animadas o al pedir «Todas las propiedades».
BASIC = ("position", "scale", "rotation", "opacity", "anchor")
BASIC_BY_KIND = {
    KIND_TEXT: ("color", "font_size"),
    KIND_SHAPE: ("fill", "corner_radius", "size"),
    KIND_IMAGE: ("filter_intensity",),
    KIND_ADJUST: ("filter_intensity", "size"),
}


def props_for(cl: CompLayer, todas: bool = False) -> list[Prop]:
    """Las propiedades de una capa, en el orden de la línea de tiempo."""
    salida = []
    basicas = set(BASIC) | set(BASIC_BY_KIND.get(cl.kind, ()))
    for prop in PROPS.values():
        if prop.kinds and cl.kind not in prop.kinds:
            continue
        if prop.id == "stroke" and not cl.layer.stroke and not is_animated(cl, prop.id):
            if not todas:
                continue
        if prop.id == "ta_progress" and not cl.animator.enabled:
            continue
        if prop.id == "counter" and not cl.counter.enabled:
            continue
        if prop.group == "Efectos" and not todas and not is_animated(cl, prop.id):
            continue
        if todas or prop.id in basicas or is_animated(cl, prop.id):
            salida.append(prop)
    return salida


def _default_interp(path: str) -> str:
    return kf.EASE


def base_value(cl: CompLayer, path: str) -> float:
    try:
        return ACCESS[path][0](cl)
    except (AttributeError, TypeError, ValueError):
        return 0.0


def set_base(cl: CompLayer, path: str, value: float) -> None:
    ACCESS[path][1](cl, value)


def value_at(cl: CompLayer, path: str, local: float) -> float:
    puntos = cl.anim.get(path)
    if not puntos:
        return base_value(cl, path)
    return kf.evaluate(puntos, local, _default_interp(path))


def prop_value(cl: CompLayer, prop_id: str, local: float) -> tuple:
    return tuple(value_at(cl, p, local) for p in PROPS[prop_id].paths)


def is_animated(cl: CompLayer, prop_id: str) -> bool:
    return any(cl.anim.get(p) for p in PROPS[prop_id].paths)


def key_times(cl: CompLayer, prop_id: str | None = None) -> list[float]:
    """Los instantes (de la capa) con keyframe, de una propiedad o de todas."""
    rutas = PROPS[prop_id].paths if prop_id else list(cl.anim)
    tiempos: set[float] = set()
    for r in rutas:
        tiempos.update(round(kf.time_of(k), 4) for k in cl.anim.get(r, ()))
    return sorted(tiempos)


def has_key(cl: CompLayer, prop_id: str, local: float, tol: float = 2e-3) -> bool:
    return any(abs(t - local) <= tol for t in key_times(cl, prop_id))


def set_value(cl: CompLayer, prop_id: str, values, local: float, *, force_key: bool = False,
              interp: str | None = None) -> None:
    """Pone el valor de una propiedad. Si está animada (cronómetro prendido)
    el valor se vuelve un keyframe en ese instante; si no, cambia el valor fijo."""
    prop = PROPS[prop_id]
    valores = tuple(values) if isinstance(values, (tuple, list)) else (values,)
    animada = force_key or is_animated(cl, prop_id)
    for ruta, v in zip(prop.paths, valores):
        v = min(prop.hi, max(prop.lo, float(v))) if prop.kind != "xy" or prop.id == "size" \
            else float(v)
        if animada:
            cl.anim[ruta] = kf.set_key(cl.anim.get(ruta, []), local, v, interp)
        set_base(cl, ruta, v)
    if animada:
        # Todas las rutas de la propiedad llevan keyframe en el mismo instante.
        for ruta in prop.paths[len(valores):]:
            cl.anim[ruta] = kf.set_key(cl.anim.get(ruta, []), local, value_at(cl, ruta, local),
                                       interp)


def toggle_stopwatch(cl: CompLayer, prop_id: str, local: float) -> bool:
    """El cronómetro: prenderlo pone el primer keyframe con el valor actual;
    apagarlo quita todos y deja fijo lo que se veía en ese instante."""
    prop = PROPS[prop_id]
    if is_animated(cl, prop_id):
        actuales = prop_value(cl, prop_id, local)
        for ruta, v in zip(prop.paths, actuales):
            cl.anim.pop(ruta, None)
            set_base(cl, ruta, v)
        return False
    for ruta in prop.paths:
        cl.anim[ruta] = kf.set_key([], local, base_value(cl, ruta), kf.EASE)
    return True


def add_key(cl: CompLayer, prop_id: str, local: float) -> None:
    for ruta in PROPS[prop_id].paths:
        cl.anim[ruta] = kf.set_key(cl.anim.get(ruta, []), local, value_at(cl, ruta, local))


def remove_key(cl: CompLayer, prop_id: str, local: float, tol: float = 4e-3) -> None:
    """Quita el keyframe de ese instante. Si era el último, la propiedad queda
    fija en el valor que tenía."""
    prop = PROPS[prop_id]
    actuales = prop_value(cl, prop_id, local)
    for ruta, v in zip(prop.paths, actuales):
        quedan = kf.remove_key(cl.anim.get(ruta, []), local, tol)
        if quedan:
            cl.anim[ruta] = quedan
        else:
            cl.anim.pop(ruta, None)
            set_base(cl, ruta, v)


def move_key(cl: CompLayer, prop_id: str, local: float, nuevo: float, tol: float = 4e-3) -> None:
    for ruta in PROPS[prop_id].paths:
        puntos = cl.anim.get(ruta)
        if not puntos:
            continue
        k = kf.key_near(puntos, local, tol)
        if k is not None:
            cl.anim[ruta] = kf.move_key(puntos, local, nuevo, kf.value_of(k), tol)


def set_interp(cl: CompLayer, prop_id: str, local: float, interp: str, handles=None) -> None:
    for ruta in PROPS[prop_id].paths:
        if cl.anim.get(ruta):
            cl.anim[ruta] = kf.set_interpolation(cl.anim[ruta], local, interp, handles, 4e-3)


def interp_at(cl: CompLayer, prop_id: str, local: float) -> str:
    for ruta in PROPS[prop_id].paths:
        k = kf.key_near(cl.anim.get(ruta, []), local, 4e-3)
        if k is not None:
            return kf.interp_of(k, kf.EASE)
    return kf.EASE


def bake(cl: CompLayer, local: float) -> None:
    """Escribe en los valores fijos lo que vale cada animación en ese instante
    (el valor fijo de algo animado no se usa: sirve para que los paneles
    muestren lo que se ve)."""
    for ruta, puntos in cl.anim.items():
        if puntos and ruta in ACCESS:
            set_base(cl, ruta, kf.evaluate(puntos, local, kf.EASE))


def view(cl: CompLayer, t: float) -> CompLayer:
    """Una copia con los valores de ese instante. Sin animación, la misma capa."""
    rutas = [r for r, p in cl.anim.items() if p and r in ACCESS]
    if not rutas:
        return cl
    local = cl.local(t)
    v = copy.copy(cl)
    capa = v.layer = copy.copy(cl.layer)
    capa.transform = copy.copy(capa.transform)
    if any(r.startswith("adj_") for r in rutas):
        capa.adjustments = copy.copy(capa.adjustments)
    if "filter_intensity" in rutas:
        capa.filter = copy.copy(capa.filter)
    if any(r.startswith(("shadow_", "outline_", "glow_")) for r in rutas):
        e = capa.effects = copy.copy(capa.effects)
        e.shadow, e.outline, e.glow = copy.copy(e.shadow), copy.copy(e.outline), copy.copy(e.glow)
    if "ta_progress" in rutas:
        v.animator = copy.copy(cl.animator)
    if "counter" in rutas:
        v.counter = copy.copy(cl.counter)
    for r in rutas:
        ACCESS[r][1](v, kf.evaluate(cl.anim[r], local, kf.EASE))
    return v


def is_child_of(comp: Composition, layer_id: str, posible_padre: str) -> bool:
    """¿`layer_id` cuelga (directa o indirectamente) de `posible_padre`?"""
    vistos, actual = set(), comp.layer(layer_id)
    while actual is not None and actual.parent and actual.parent not in vistos:
        if actual.parent == posible_padre:
            return True
        vistos.add(actual.parent)
        actual = comp.layer(actual.parent)
    return False


def set_parent(comp: Composition, cl: CompLayer, parent_id: str) -> bool:
    """Cuelga la capa de otra. Se rechaza lo que haría un ciclo."""
    if parent_id and (parent_id == cl.id or comp.layer(parent_id) is None
                      or is_child_of(comp, parent_id, cl.id)):
        return False
    cl.parent = parent_id
    return True


def format_counter(c: Counter, value: float | None = None) -> str:
    v = c.value if value is None else value
    d = max(0, int(c.decimals))
    texto = f"{v:,.{d}f}" if c.thousands else f"{v:.{d}f}"
    return f"{c.prefix}{texto}{c.suffix}"


# --- a diccionario y de vuelta ---------------------------------------------------

_PLANOS = ("inp", "out", "offset", "scale", "anchor_x", "anchor_y", "blur", "reveal", "parent",
           "motion_blur", "anim_in", "anim_in_time", "anim_out", "anim_out_time", "anim_unit",
           "label", "solo", "hug", "hug_pad", "hug_side")


def clayer_to_dict(cl: CompLayer) -> dict:
    d = {k: getattr(cl, k) for k in _PLANOS}
    d["layer"] = layer_to_dict(cl.layer)
    d["animator"] = dict(vars(cl.animator))
    d["counter"] = dict(vars(cl.counter))
    d["anim"] = {r: [list(k) for k in p] for r, p in cl.anim.items() if p}
    return d


def _num(v, omision, lo, hi):
    """Un número finito dentro de su rango, o el de omisión. NaN e infinito
    entran por un JSON editado a mano o dañado, y un NaN en un tiempo hace que
    toda comparación dé falso: la capa ni se pinta ni se puede arreglar."""
    if isinstance(v, bool):
        return omision
    try:
        v = float(v)
    except (TypeError, ValueError):
        return omision
    if not math.isfinite(v):
        return omision
    return min(hi, max(lo, v))


# Campo plano → (mínimo, máximo). Lo que no es número va por su tipo.
_RANGOS = {
    "inp": (-36000.0, 36000.0), "out": (-36000.0, 36000.0), "offset": (-36000.0, 36000.0),
    "scale": (0.0, 100000.0), "anchor_x": (-1e6, 1e6), "anchor_y": (-1e6, 1e6),
    "blur": (0.0, 2000.0), "reveal": (0.0, 100.0), "anim_in_time": (0.01, 600.0),
    "anim_out_time": (0.01, 600.0), "hug_pad": (-10000.0, 10000.0),
}
_RANGOS_ANIMADOR = {"dx": (-1e5, 1e5), "dy": (-1e5, 1e5), "scale": (0.0, 10000.0),
                    "rotation": (-36000.0, 36000.0), "opacity": (0.0, 100.0),
                    "blur": (0.0, 2000.0), "overlap": (0.0, 100.0), "progress": (0.0, 100.0)}
_RANGOS_CONTADOR = {"value": (-1e15, 1e15), "decimals": (0, 6)}


def _clean_fields(obj, data, rangos: dict) -> None:
    """Copia a `obj` lo que venga bien en `data`: cada campo con el tipo que
    ya tiene, los números finitos y en rango."""
    if not isinstance(data, dict):
        return
    for k, v in data.items():
        if not hasattr(obj, k):
            continue
        actual = getattr(obj, k)
        if isinstance(actual, bool):
            if isinstance(v, (bool, int)):
                setattr(obj, k, bool(v))
        elif isinstance(actual, (int, float)):
            lo, hi = rangos.get(k, (-1e9, 1e9))
            limpio = _num(v, actual, lo, hi)
            setattr(obj, k, int(round(limpio)) if isinstance(actual, int) else limpio)
        elif isinstance(actual, str):
            if isinstance(v, str):
                setattr(obj, k, v)


def clayer_from_dict(data: dict) -> CompLayer:
    data = data if isinstance(data, dict) else {}
    from vortex_studio.design.presets import PRESETS      # aquí: presets importa este módulo

    crudo_capa = data.get("layer")
    cl = CompLayer(layer=layer_from_dict(crudo_capa if isinstance(crudo_capa, dict) else {}))
    _sane_layer(cl.layer)
    _clean_fields(cl, {k: data[k] for k in _PLANOS if k in data}, _RANGOS)
    if cl.anim_in not in PRESETS:
        cl.anim_in = ""
    if cl.anim_out not in PRESETS or not PRESETS[cl.anim_out].out:
        cl.anim_out = ""
    _clean_fields(cl.animator, data.get("animator"), _RANGOS_ANIMADOR)
    _clean_fields(cl.counter, data.get("counter"), _RANGOS_CONTADOR)
    if cl.animator.unit not in UNITS:
        cl.animator.unit = "char"
    if cl.anim_unit not in UNITS:
        cl.anim_unit = ""
    if cl.hug_side not in ("", "left", "right"):
        cl.hug_side = ""
    crudo = data.get("anim")
    if isinstance(crudo, dict):
        for ruta, puntos in crudo.items():
            limpios = kf.clean(puntos)      # ya descarta NaN, infinito y basura
            if limpios and ruta in ACCESS:
                cl.anim[ruta] = limpios
    # Escrita al revés para que también atrape lo que no se puede comparar.
    if not (cl.out > cl.inp):
        cl.out = cl.inp + 1.0 / 30.0
    return cl


def _sane_layer(capa: Layer) -> None:
    """La capa de Photo la carga Photo; aquí solo se asegura que su caja y sus
    números básicos sean finitos: con un NaN ahí, la matriz entera es NaN."""
    t = capa.transform
    t.cx, t.cy = _num(t.cx, 0.0, -1e6, 1e6), _num(t.cy, 0.0, -1e6, 1e6)
    t.width, t.height = _num(t.width, 100.0, 1e-3, 1e6), _num(t.height, 100.0, 1e-3, 1e6)
    t.rotation = _num(t.rotation, 0.0, -1e6, 1e6)
    capa.opacity = _num(capa.opacity, 1.0, 0.0, 1.0)
    capa.font_size = _num(capa.font_size, 48.0, 1.0, 5000.0)
    capa.letter_spacing = _num(capa.letter_spacing, 0.0, -1000.0, 1000.0)
    capa.line_height = _num(capa.line_height, 1.2, 0.1, 10.0)
    capa.corner_radius = _num(capa.corner_radius, 0.0, 0.0, 1e5)
    capa.stroke_width = _num(capa.stroke_width, 0.0, 0.0, 1e4)


def comp_to_dict(comp: Composition) -> dict:
    return {
        "format": FORMAT_VERSION,
        "id": comp.id, "name": comp.name,
        "width": comp.width, "height": comp.height, "fps": comp.fps,
        "duration": comp.duration, "background": comp.background,
        "motion_blur": comp.motion_blur, "shutter": comp.shutter,
        "category": comp.category, "note": comp.note,
        "layers": [clayer_to_dict(c) for c in comp.layers],
    }


def comp_from_dict(data: dict) -> Composition:
    data = data if isinstance(data, dict) else {}
    comp = Composition(
        name=str(data.get("name") or "Composición"),
        id=str(data.get("id") or new_id()),
        width=int(_num(data.get("width"), 1920, 1, 16000)),
        height=int(_num(data.get("height"), 1080, 1, 16000)),
        fps=_num(data.get("fps"), 30.0, 1.0, 240.0),
        duration=_num(data.get("duration"), 5.0, 1.0 / 30.0, 3600.0),
        background=data.get("background") if isinstance(data.get("background"), str) else None,
        motion_blur=data.get("motion_blur") is True,
        shutter=_num(data.get("shutter"), 180.0, 1.0, 720.0),
        category=str(data.get("category") or ""),
        note=str(data.get("note") or ""),
    )
    capas = data.get("layers")
    comp.layers = [clayer_from_dict(c) for c in capas if isinstance(c, dict)] \
        if isinstance(capas, list) else []
    ids = {c.id for c in comp.layers}
    for c in comp.layers:
        if c.parent and (c.parent not in ids or c.parent == c.id):
            c.parent = ""
    return comp

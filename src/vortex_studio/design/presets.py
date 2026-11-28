"""Animaciones de un clic: entrar y salir sin tocar un keyframe.

En After Effects una entrada con rebote son tres propiedades con keyframes y
una curva ajustada a mano; aquí se escoge de una lista. Como en
`model/animation.py`, la animación **se calcula, no se guarda**: en la capa van
el nombre y la duración, así cambiar la duración de la capa no descuadra la
salida y mejorar una curva no rompe los proyectos guardados. Se suma a los
keyframes del usuario (desplaza, escala y atenúa lo que ya haya).

En un texto, cualquier entrada puede ir **escalonada** por letra, palabra o
renglón (`CompLayer.anim_unit`): cada unidad hace la misma animación un poco
después que la anterior. El animador propio (`TextAnimator`) usa el mismo
mecanismo con valores elegidos por el usuario y un avance animable.

Python puro: las curvas se prueban sin abrir una ventana.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from vortex_studio.design.model import (
    Composition,
    CompLayer,
    TextAnimator,
    set_value,
    toggle_stopwatch,
)
from vortex_studio.model import keyframes as kf
from vortex_studio.photo.document import KIND_TEXT


@dataclass
class Offset:
    """Cómo se aparta una capa (o una letra) de su lugar en un instante.

    `dx` y `dy` van en fracciones del alto de la composición, para que la
    misma animación se vea igual en 720p y en 4K; `blur`, en píxeles de una
    composición de 1080 de alto. `reveal` es la fracción del texto ya escrita.
    """
    dx: float = 0.0
    dy: float = 0.0
    scale: float = 1.0
    rotation: float = 0.0
    opacity: float = 1.0
    blur: float = 0.0
    reveal: float = 1.0

    @property
    def neutral(self) -> bool:
        return (abs(self.dx) < 1e-7 and abs(self.dy) < 1e-7 and abs(self.scale - 1) < 1e-7
                and abs(self.rotation) < 1e-7 and self.opacity >= 1 - 1e-7
                and self.blur < 1e-7 and self.reveal >= 1 - 1e-7)

    def then(self, otro: "Offset") -> "Offset":
        return Offset(self.dx + otro.dx, self.dy + otro.dy, self.scale * otro.scale,
                      self.rotation + otro.rotation, self.opacity * otro.opacity,
                      self.blur + otro.blur, min(self.reveal, otro.reveal))


NEUTRAL = Offset()


def smooth(p: float) -> float:
    return p * p * (3.0 - 2.0 * p)


def ease_out(p: float) -> float:
    """Entra rápido y frena largo (quíntica): el «expo out» de los motion designers."""
    return 1.0 - (1.0 - p) ** 4


def back_out(p: float, fuerza: float = 1.9) -> float:
    """Se pasa un poco y regresa."""
    q = p - 1.0
    return 1.0 + (fuerza + 1.0) * q ** 3 + fuerza * q ** 2


def spring(p: float) -> float:
    """Un resorte amortiguado: llega, se pasa y se asienta en dos rebotes."""
    if p >= 1.0:
        return 1.0
    return 1.0 - math.exp(-6.5 * p) * math.cos(13.0 * p)


def _fade(p: float, rapido: float = 2.2) -> float:
    return min(1.0, max(0.0, p * rapido))


def _aparecer(p): return Offset(opacity=smooth(p))
def _subir(p): return Offset(dy=0.075 * (1 - ease_out(p)), opacity=_fade(p))
def _bajar(p): return Offset(dy=-0.075 * (1 - ease_out(p)), opacity=_fade(p))
def _izquierda(p): return Offset(dx=-0.32 * (1 - ease_out(p)), opacity=_fade(p, 3.0))
def _derecha(p): return Offset(dx=0.32 * (1 - ease_out(p)), opacity=_fade(p, 3.0))
def _zoom(p): return Offset(scale=0.62 + 0.38 * ease_out(p), opacity=_fade(p))
def _alejar(p): return Offset(scale=1.55 - 0.55 * ease_out(p), opacity=_fade(p))
def _rebote(p): return Offset(scale=max(0.0, spring(p)), opacity=_fade(p, 5.0))
def _pop(p): return Offset(scale=max(0.0, 0.3 + 0.7 * back_out(p)), opacity=_fade(p, 4.0))
def _desenfoque(p): return Offset(blur=38.0 * (1 - ease_out(p)), opacity=smooth(_fade(p, 1.4)))
def _girar(p): return Offset(rotation=-70.0 * (1 - ease_out(p)), scale=0.7 + 0.3 * ease_out(p),
                             opacity=_fade(p))
def _escribirse(p): return Offset(reveal=p)


@dataclass(frozen=True)
class Preset:
    name: str
    fn: object
    time: float = 0.6            # duración sugerida
    text_only: bool = False
    out: bool = True             # también sirve de salida
    hint: str = ""


PRESETS: dict[str, Preset] = {p.name: p for p in (
    Preset("Aparecer", _aparecer, 0.5, hint="Fundido suave"),
    Preset("Subir", _subir, 0.6, hint="Sube a su lugar"),
    Preset("Bajar", _bajar, 0.6, hint="Cae a su lugar"),
    Preset("Deslizar desde la izquierda", _izquierda, 0.7, hint="Entra de lado"),
    Preset("Deslizar desde la derecha", _derecha, 0.7, hint="Entra de lado"),
    Preset("Zoom", _zoom, 0.6, hint="Crece hasta su tamaño"),
    Preset("Alejar", _alejar, 0.6, hint="Llega desde cerca"),
    Preset("Rebote", _rebote, 0.9, hint="Resorte con dos rebotes"),
    Preset("Pop", _pop, 0.45, hint="Salta y se asienta"),
    Preset("Desenfoque", _desenfoque, 0.7, hint="Enfoca al entrar"),
    Preset("Girar", _girar, 0.7, hint="Entra girando"),
    Preset("Escribirse", _escribirse, 1.2, text_only=True, out=False,
           hint="Máquina de escribir"),
)}

IN_PRESETS = tuple(PRESETS)
OUT_PRESETS = tuple(n for n, p in PRESETS.items() if p.out)

# Combinaciones con nombre para el panel «Animar»: (nombre visible, preset, unidad).
GALLERY = (
    ("Aparecer", "Aparecer", ""), ("Subir", "Subir", ""), ("Bajar", "Bajar", ""),
    ("Deslizar ←", "Deslizar desde la derecha", ""), ("Deslizar →", "Deslizar desde la izquierda", ""),
    ("Zoom", "Zoom", ""), ("Alejar", "Alejar", ""), ("Rebote", "Rebote", ""), ("Pop", "Pop", ""),
    ("Desenfoque", "Desenfoque", ""), ("Girar", "Girar", ""),
)
TEXT_GALLERY = (
    ("Máquina de escribir", "Escribirse", "char"),
    ("Palabra por palabra", "Escribirse", "word"),
    ("Letras en cascada", "Subir", "char"),
    ("Letras con rebote", "Pop", "char"),
    ("Letras que enfocan", "Desenfoque", "char"),
    ("Palabras que suben", "Subir", "word"),
    ("Renglones que entran", "Deslizar desde la izquierda", "line"),
)

# Cuánto se enciman las unidades de un escalonado (0 = una por una).
UNIT_OVERLAP = 0.72


def stagger(p: float, index: int, count: int, overlap: float = UNIT_OVERLAP) -> float:
    """El avance de la unidad `index` de `count` cuando el total va en `p`.

    Cada unidad dura una ventana `w` del total y arranca `(1 - overlap) · w`
    después que la anterior; la última termina justo en 1.
    """
    if count <= 1:
        return min(1.0, max(0.0, p))
    overlap = min(0.98, max(0.0, overlap))
    w = 1.0 / (1.0 + (count - 1) * (1.0 - overlap))
    inicio = index * (1.0 - overlap) * w
    return min(1.0, max(0.0, (p - inicio) / w))


def progress(cl: CompLayer, t: float) -> tuple[float, float]:
    """Avance de la entrada y de la salida en `t` (1 = en reposo).

    Si las dos no caben en la capa se reparten a prorrata, la misma cuenta
    que los fundidos: encimadas, la capa nunca llegaría a estar quieta.
    """
    entra = PRESETS.get(cl.anim_in)
    sale = PRESETS.get(cl.anim_out)
    if entra is None and sale is None:
        return 1.0, 1.0
    largo = max(0.0, cl.out - cl.inp)
    t_in = max(0.0, cl.anim_in_time) if entra else 0.0
    t_out = max(0.0, cl.anim_out_time) if sale else 0.0
    if t_in + t_out > largo > 0:
        k = largo / (t_in + t_out)
        t_in, t_out = t_in * k, t_out * k
    p_in = p_out = 1.0
    if entra and t_in > 0:
        p_in = min(1.0, max(0.0, (t - cl.inp) / t_in))
    if sale and t_out > 0:
        p_out = min(1.0, max(0.0, (cl.out - t) / t_out))
    return p_in, p_out


def by_unit(cl: CompLayer) -> bool:
    return bool(cl.anim_unit) and cl.kind == KIND_TEXT


def layer_offset(cl: CompLayer, t: float) -> Offset:
    """Lo que la entrada y la salida le hacen a la capa entera en `t`."""
    if not cl.anim_in and not cl.anim_out:
        return NEUTRAL
    if by_unit(cl):
        return NEUTRAL                       # lo hace cada unidad: ver `unit_offsets`
    p_in, p_out = progress(cl, t)
    o = NEUTRAL
    if p_in < 1.0:
        o = PRESETS[cl.anim_in].fn(p_in)
    if p_out < 1.0:
        o = o.then(PRESETS[cl.anim_out].fn(p_out))
    if cl.kind != KIND_TEXT and o.reveal < 1.0:
        o.reveal = 1.0
    return o


def _animator_offset(a: TextAnimator, p: float) -> Offset:
    """La unidad en `p` (0 = como dice el animador, 1 = en su lugar)."""
    k = 1.0 - ease_out(p)
    return Offset(dx=a.dx * k, dy=a.dy * k, scale=1.0 + (a.scale / 100.0 - 1.0) * k,
                  rotation=a.rotation * k, opacity=1.0 + (a.opacity / 100.0 - 1.0) * k,
                  blur=a.blur * k)


def unit_mode(cl: CompLayer, t: float) -> str:
    """En qué unidad hay que partir el texto en `t`: "" = no hace falta."""
    if cl.kind != KIND_TEXT:
        return ""
    if cl.animator.enabled and cl.animator.progress < 100.0:
        return cl.animator.unit
    if by_unit(cl) and (cl.anim_in or cl.anim_out):
        p_in, p_out = progress(cl, t)
        if p_in < 1.0 or p_out < 1.0:
            return cl.anim_unit
    return ""


def unit_offsets(cl: CompLayer, t: float, count: int, comp_height: float) -> list[Offset]:
    """El desplazamiento de cada unidad del texto en `t`. `dx`/`dy` ya en px."""
    salida = []
    escalonado = by_unit(cl) and (cl.anim_in or cl.anim_out)
    p_in, p_out = progress(cl, t) if escalonado else (1.0, 1.0)
    a = cl.animator
    for i in range(count):
        o = NEUTRAL
        if escalonado:
            if p_in < 1.0:
                solape = 0.0 if cl.anim_in == "Escribirse" else UNIT_OVERLAP
                pi = stagger(p_in, i, count, solape)
                if cl.anim_in == "Escribirse":
                    # Una letra escrita aparece de golpe, como en una máquina.
                    o = Offset(opacity=1.0 if pi > 0.0 else 0.0)
                else:
                    o = PRESETS[cl.anim_in].fn(pi)
            if p_out < 1.0:
                o = o.then(PRESETS[cl.anim_out].fn(stagger(p_out, count - 1 - i, count)))
            o = Offset(o.dx * comp_height, o.dy * comp_height, o.scale, o.rotation, o.opacity,
                       o.blur * comp_height / 1080.0, 1.0)
        if a.enabled and a.progress < 100.0:
            j = count - 1 - i if a.from_end else i
            o = o.then(_animator_offset(a, stagger(a.progress / 100.0, j, count,
                                                   a.overlap / 100.0)))
        salida.append(o)
    return salida


def animated_now(cl: CompLayer, t: float) -> bool:
    """¿La entrada o la salida están moviendo la capa en este instante?"""
    if not cl.anim_in and not cl.anim_out:
        return False
    p_in, p_out = progress(cl, t)
    return p_in < 1.0 or p_out < 1.0


# --- acciones de un clic ---------------------------------------------------------

def apply_in(cl: CompLayer, name: str, unit: str = "", time: float | None = None) -> None:
    preset = PRESETS.get(name)
    cl.anim_in = name if preset else ""
    cl.anim_unit = unit if (cl.kind == KIND_TEXT and preset) else (cl.anim_unit if cl.anim_out else "")
    if preset:
        base = preset.time if time is None else time
        if time is None and unit and cl.kind == KIND_TEXT:
            # Escalonado: que cada unidad tenga tiempo de hacer lo suyo.
            n = max(1, len(cl.layer.text) if unit == "char" else len(cl.layer.text.split()))
            base = min(max(base, 0.35 + 0.045 * n), max(0.4, (cl.out - cl.inp) * 0.6))
        cl.anim_in_time = base


def apply_out(cl: CompLayer, name: str, time: float | None = None) -> None:
    preset = PRESETS.get(name)
    cl.anim_out = name if preset and preset.out else ""
    if cl.anim_out:
        cl.anim_out_time = (min(preset.time, 0.5) if time is None else time)


def parse_number(texto: str) -> tuple[float, int, str, str] | None:
    """Saca el número de un texto: (valor, decimales, prefijo, sufijo)."""
    import re

    m = re.search(r"-?\d[\d.,]*", texto or "")
    if not m:
        return None
    crudo = m.group(0)
    limpio = crudo.rstrip(".,")
    # «1,250» y «1.250» son miles; «3.5» y «3,5» son decimales.
    sep = max(limpio.rfind("."), limpio.rfind(","))
    decimales = 0
    if sep >= 0 and len(limpio) - sep - 1 != 3:
        decimales = len(limpio) - sep - 1
        entero = re.sub(r"[.,]", "", limpio[:sep]) or "0"
        numero = float(f"{entero}.{limpio[sep + 1:]}")
    else:
        numero = float(re.sub(r"[.,]", "", limpio) or 0)
    return numero, decimales, texto[:m.start()], texto[m.start() + len(limpio):]


def apply_counter(cl: CompLayer, start: float = 0.0, end: float | None = None,
                  time: float = 1.6) -> bool:
    """«Contador»: el texto cuenta de `start` al número que ya tiene escrito."""
    if cl.kind != KIND_TEXT:
        return False
    datos = parse_number(cl.layer.text) if not cl.counter.enabled else None
    c = cl.counter
    if datos is not None:
        valor, c.decimals, c.prefix, c.suffix = datos
        c.thousands = "," in cl.layer.text or valor >= 10000
    else:
        valor = c.value if c.enabled else 100.0
    if end is None:
        end = valor
    c.enabled = True
    cl.anim.pop("counter", None)
    inicio = cl.inp - cl.offset
    largo = min(time, max(0.2, cl.out - cl.inp))
    # Arranca de golpe y frena largo: el contador «aterriza» en el número.
    cl.anim["counter"] = [[round(inicio, 4), float(start), kf.BEZIER, [0.12, 0.6, 0.2, 1.0]],
                          [round(inicio + largo, 4), float(end)]]
    c.value = float(end)
    return True


def remove_counter(cl: CompLayer) -> None:
    from vortex_studio.design.model import format_counter

    if cl.counter.enabled:
        cl.layer.text = format_counter(cl.counter)
    cl.counter.enabled = False
    cl.anim.pop("counter", None)


def apply_animator(cl: CompLayer, unit: str = "char", time: float = 1.0, **valores) -> bool:
    """Prende el animador por carácter y anima su avance de 0 a 100."""
    if cl.kind != KIND_TEXT:
        return False
    a = cl.animator
    a.enabled = True
    a.unit = unit
    for k, v in valores.items():
        if hasattr(a, k):
            setattr(a, k, v)
    inicio = cl.inp - cl.offset
    cl.anim["ta_progress"] = [[round(inicio, 4), 0.0, kf.LINEAR],
                              [round(inicio + max(0.1, time), 4), 100.0]]
    a.progress = 100.0
    return True


def bake(comp: Composition, cl: CompLayer) -> bool:
    """Convierte la entrada y la salida en keyframes de verdad, para ajustarlas
    a mano. Solo las de capa entera (un escalonado no cabe en keyframes)."""
    if by_unit(cl) or not (cl.anim_in or cl.anim_out):
        return False
    from vortex_studio.design.model import value_at

    paso = comp.frame
    p_in, p_out = cl.anim_in_time if cl.anim_in else 0.0, cl.anim_out_time if cl.anim_out else 0.0
    tramos = []
    if cl.anim_in:
        tramos.append((cl.inp, min(cl.out, cl.inp + p_in)))
    if cl.anim_out:
        tramos.append((max(cl.inp, cl.out - p_out), cl.out))
    muestras: list[tuple[float, Offset, tuple]] = []
    for a, b in tramos:
        n = max(1, int(round((b - a) / paso)))
        for i in range(n + 1):
            t = min(b, a + i * paso)
            local = cl.local(t)
            base = (value_at(cl, "x", local), value_at(cl, "y", local),
                    value_at(cl, "scale", local), value_at(cl, "rotation", local),
                    value_at(cl, "opacity", local), value_at(cl, "blur", local))
            # En la orilla de la salida el avance es 0 exacto; un pelo antes, para evaluarla.
            muestras.append((local, layer_offset(cl, min(t, cl.out - 1e-6)), base))
    cl.anim_in = cl.anim_out = ""
    for local, o, (x, y, s, r, op, bl) in muestras:
        set_value(cl, "position", (x + o.dx * comp.height, y + o.dy * comp.height), local,
                  force_key=True, interp=kf.LINEAR)
        set_value(cl, "scale", s * o.scale, local, force_key=True, interp=kf.LINEAR)
        set_value(cl, "opacity", op * o.opacity, local, force_key=True, interp=kf.LINEAR)
        if any(abs(m[1].rotation) > 1e-6 for m in muestras):
            set_value(cl, "rotation", r + o.rotation, local, force_key=True, interp=kf.LINEAR)
        if any(m[1].blur > 1e-6 for m in muestras):
            set_value(cl, "blur", bl + o.blur * comp.height / 1080.0, local, force_key=True,
                      interp=kf.LINEAR)
    return True


__all__ = ["Offset", "PRESETS", "IN_PRESETS", "OUT_PRESETS", "GALLERY", "TEXT_GALLERY",
           "stagger", "progress", "layer_offset", "unit_offsets", "unit_mode", "animated_now",
           "apply_in", "apply_out", "apply_counter", "remove_counter", "apply_animator", "bake",
           "toggle_stopwatch"]

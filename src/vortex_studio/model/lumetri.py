"""Lumetri Color: lo que Premiere llama Básica, Creativa, Curvas, Ruedas de
color, HSL secundario y Viñeta. Python puro: aquí solo se guardan los valores
y se hacen las cuentas chicas (cuentagotas, Auto, muestreo de curvas).

Lo que ya existía se queda donde estaba, para que los proyectos viejos y sus
keyframes sigan funcionando: exposición, contraste, saturación, temperatura,
tinte, viñeta, LUT y la curva de cinco puntos viven en `ColorAdjust`. Lo
nuevo cuelga de `ColorAdjust.lumetri`, un `Lumetri` con valores neutros por
omisión: un proyecto sin ese campo abre exactamente igual.

Quien lo aplica a la imagen es `media/lumetri.py`.
"""

from __future__ import annotations

import colorsys
import math
from dataclasses import dataclass, field, fields

import numpy as np

# Rangos de los deslizadores: (mínimo, máximo, neutro).
TONE = (-100, 100, 0)           # altas luces, sombras, blancos, negros
LUM = (-100, 100, 0)            # luminancia de cada rueda
VIBRANCE = (-100, 100, 0)
C_SATURATION = (0, 200, 100)
TONING_SAT = (0, 100, 0)
BALANCE = (-100, 100, 0)

CURVE_KEYS = ("m", "r", "g", "b")        # maestra, rojo, verde, azul
HUE_CURVES = ("hue_sat", "hue_hue", "hue_lum", "luma_sat")
PERIODIC = {"hue_sat": True, "hue_hue": True, "hue_lum": True, "luma_sat": False}
ZONES = ("shadows", "mids", "highs")


@dataclass
class Lumetri:
    # --- Básica: lo que Lumetri tiene aparte de exposición/contraste/etc. ---
    highlights: float = 0.0
    shadows: float = 0.0
    whites: float = 0.0
    blacks: float = 0.0

    # --- Creativa ---
    vibrance: float = 0.0
    c_saturation: float = 100.0
    tone_sh_hue: float = 210.0      # grados; azul por omisión, el clásico de las sombras
    tone_sh_sat: float = 0.0
    tone_hi_hue: float = 40.0       # naranja en las luces
    tone_hi_sat: float = 0.0
    tone_balance: float = 0.0

    # --- Ruedas de color: (x, y) dentro del disco unitario y luminancia ---
    shadows_x: float = 0.0
    shadows_y: float = 0.0
    shadows_lum: float = 0.0
    mids_x: float = 0.0
    mids_y: float = 0.0
    mids_lum: float = 0.0
    highs_x: float = 0.0
    highs_y: float = 0.0
    highs_lum: float = 0.0

    # --- Curvas con puntos. Lista vacía = curva neutra. Cada punto es [x, y]
    # entre 0 y 1; en las de tono/luma el 0.5 de y es «sin cambio». ---
    rgb_curves: dict = field(default_factory=dict)      # "m", "r", "g", "b"
    hue_sat: list = field(default_factory=list)         # Tono vs Saturación
    hue_hue: list = field(default_factory=list)         # Tono vs Tono
    hue_lum: list = field(default_factory=list)         # Tono vs Luminancia
    luma_sat: list = field(default_factory=list)        # Luma vs Saturación

    # --- HSL secundario ---
    hsl_on: bool = False
    hsl_h: float = 0.0              # centro del tono, en grados
    hsl_h_width: float = 360.0      # ancho total; 360 = todos los tonos
    hsl_h_soft: float = 20.0        # grados de suavizado a cada lado
    hsl_s_lo: float = 0.0
    hsl_s_hi: float = 100.0
    hsl_s_soft: float = 10.0
    hsl_l_lo: float = 0.0
    hsl_l_hi: float = 100.0
    hsl_l_soft: float = 10.0
    hsl_show_mask: bool = False
    hsl_temp: float = 0.0
    hsl_tint: float = 0.0
    hsl_sat: float = 100.0
    hsl_contrast: float = 100.0
    hsl_sharpen: float = 0.0
    hsl_blur: float = 0.0

    # --- utilidades -----------------------------------------------------

    def copy(self) -> "Lumetri":
        otra = Lumetri()
        otra.apply(self)
        return otra

    def apply(self, otro: "Lumetri") -> None:
        for f in fields(Lumetri):
            valor = getattr(otro, f.name)
            if f.name == "rgb_curves":
                valor = {k: [list(p) for p in v] for k, v in (valor or {}).items()}
            elif isinstance(valor, list):
                valor = [list(p) for p in valor]
            setattr(self, f.name, valor)

    def reset(self) -> None:
        self.apply(Lumetri())

    def curve_points(self, nombre: str) -> list:
        """Los puntos de una curva. Para la RGB, `nombre` es m, r, g o b."""
        if nombre in HUE_CURVES:
            return getattr(self, nombre)
        return (self.rgb_curves or {}).get(nombre, [])

    def set_curve_points(self, nombre: str, puntos: list) -> None:
        """Guarda los puntos; si dejan la curva neutra, no se guarda nada."""
        puntos = [[float(x), float(y)] for x, y in puntos]
        if curve_is_neutral(puntos, nombre in HUE_CURVES):
            puntos = []
        if nombre in HUE_CURVES:
            setattr(self, nombre, puntos)
        else:
            if puntos:
                self.rgb_curves[nombre] = puntos
            else:
                self.rgb_curves.pop(nombre, None)

    # --- neutralidad por secciones: así el procesador se salta lo que no hace nada ---

    @property
    def basic_is_neutral(self) -> bool:
        return not (self.highlights or self.shadows or self.whites or self.blacks)

    @property
    def creative_is_neutral(self) -> bool:
        return (not self.vibrance and self.c_saturation == 100
                and not self.tone_sh_sat and not self.tone_hi_sat)

    @property
    def wheels_are_neutral(self) -> bool:
        return not any(getattr(self, f"{z}_{c}") for z in ZONES for c in ("x", "y", "lum"))

    @property
    def rgb_curves_are_neutral(self) -> bool:
        return all(curve_is_neutral(self.curve_points(k), False) for k in CURVE_KEYS)

    @property
    def hue_curves_are_neutral(self) -> bool:
        return all(curve_is_neutral(getattr(self, n), True) for n in HUE_CURVES)

    @property
    def hsl_is_neutral(self) -> bool:
        """El HSL no hace nada si está apagado, o si no corrige nada y no enseña la máscara."""
        if not self.hsl_on:
            return True
        if self.hsl_show_mask:
            return False
        return (not self.hsl_temp and not self.hsl_tint and self.hsl_sat == 100
                and self.hsl_contrast == 100 and not self.hsl_sharpen and not self.hsl_blur)

    @property
    def cube_is_neutral(self) -> bool:
        """Lo que va en la tabla 3D (todo menos las curvas RGB, que van en una 1D)."""
        return (self.basic_is_neutral and self.creative_is_neutral and self.wheels_are_neutral
                and self.hue_curves_are_neutral and self.hsl_is_neutral)

    @property
    def is_neutral(self) -> bool:
        return self.cube_is_neutral and self.rgb_curves_are_neutral

    @property
    def has_spatial(self) -> bool:
        """Nitidez o desenfoque del HSL: lo único que mira a los vecinos de cada pixel."""
        return self.hsl_on and not self.hsl_show_mask and bool(self.hsl_sharpen or self.hsl_blur)

    @property
    def signature(self) -> tuple:
        """Todo lo que cambia la imagen, comparable. Ver `ColorAdjust.signature`."""
        if self.is_neutral:
            return ()
        partes = []
        for f in fields(Lumetri):
            valor = getattr(self, f.name)
            if f.name == "rgb_curves":
                valor = tuple(sorted((k, tuple(map(tuple, v))) for k, v in (valor or {}).items()
                                     if v))
            elif isinstance(valor, list):
                valor = tuple(map(tuple, valor))
            partes.append(valor)
        return tuple(partes)


# --- curvas con puntos ---------------------------------------------------------

def identity_points(flat: bool) -> list:
    """Los puntos de una curva neutra: la diagonal, o la recta plana en 0.5 (`flat`)."""
    return [[0.0, 0.5], [1.0, 0.5]] if flat else [[0.0, 0.0], [1.0, 1.0]]


def is_flat_curve(nombre: str) -> bool:
    """Las curvas cuya neutra es la recta en 0.5: las de tono y Luma vs Saturación."""
    return nombre in HUE_CURVES


# Rango de cada campo numérico, para limpiar lo que venga de un archivo.
LIMITS = {
    "highlights": (-100, 100), "shadows": (-100, 100), "whites": (-100, 100),
    "blacks": (-100, 100), "vibrance": (-100, 100), "c_saturation": (0, 200),
    "tone_sh_hue": (0, 360), "tone_sh_sat": (0, 100), "tone_hi_hue": (0, 360),
    "tone_hi_sat": (0, 100), "tone_balance": (-100, 100),
    "hsl_h": (0, 360), "hsl_h_width": (0, 360), "hsl_h_soft": (0, 180),
    "hsl_s_lo": (0, 100), "hsl_s_hi": (0, 100), "hsl_s_soft": (0, 50),
    "hsl_l_lo": (0, 100), "hsl_l_hi": (0, 100), "hsl_l_soft": (0, 50),
    "hsl_temp": (-100, 100), "hsl_tint": (-100, 100), "hsl_sat": (0, 200),
    "hsl_contrast": (0, 200), "hsl_sharpen": (0, 100), "hsl_blur": (0, 100),
    **{f"{z}_{c}": (-1, 1) for z in ZONES for c in ("x", "y")},
    **{f"{z}_lum": (-100, 100) for z in ZONES},
}


def curve_is_neutral(puntos: list, periodic: bool) -> bool:
    if not puntos:
        return True
    for x, y in puntos:
        neutro = 0.5 if periodic else x
        if abs(y - neutro) > 1e-4:
            return False
    return True


def sample_curve(puntos: list, periodic: bool, n: int = 256) -> np.ndarray:
    """La curva muestreada en `n` valores de x entre 0 y 1, con Hermite monótono.

    Es la misma interpolación de la curva de cinco puntos (`model/curves.py`),
    pero vectorizada: una curva con puntos del usuario se muestrea una vez y
    de ahí sale una tabla que se consulta con `np.interp`. En las curvas de
    tono, los extremos son el mismo punto (el tono es un círculo): se
    envuelve la lista un tramo a cada lado antes de interpolar.
    """
    xq = np.linspace(0.0, 1.0, n)
    if not puntos:
        return np.full(n, 0.5) if periodic else xq
    pts = sorted((float(x), float(y)) for x, y in puntos)
    if periodic:
        # El valor en 0 y en 1 es el mismo: se promedian si el usuario movió uno solo.
        if pts[0][0] > 0.0:
            pts.insert(0, (0.0, pts[-1][1]))
        if pts[-1][0] < 1.0:
            pts.append((1.0, pts[0][1]))
        medio = (pts[0][1] + pts[-1][1]) / 2
        pts[0] = (0.0, medio)
        pts[-1] = (1.0, medio)
        izq = [(x - 1.0, y) for x, y in pts[:-1]]
        der = [(x + 1.0, y) for x, y in pts[1:]]
        pts = izq + pts + der
    else:
        if pts[0][0] > 0.0:
            pts.insert(0, (0.0, pts[0][1]))
        if pts[-1][0] < 1.0:
            pts.append((1.0, pts[-1][1]))
    xs = np.array([p[0] for p in pts])
    ys = np.array([p[1] for p in pts])
    # Dos puntos casi encimados dan secantes enormes: se separan un pelo.
    for i in range(1, len(xs)):
        if xs[i] - xs[i - 1] < 1e-4:
            xs[i] = xs[i - 1] + 1e-4
    return np.clip(_hermite_vec(xs, ys, xq), 0.0, 1.0)


def _hermite_vec(xs: np.ndarray, ys: np.ndarray, xq: np.ndarray) -> np.ndarray:
    n = len(xs)
    if n < 2:
        return np.full_like(xq, ys[0] if n else 0.0)
    h = np.diff(xs)
    sec = np.diff(ys) / h
    m = np.empty(n)
    m[0], m[-1] = sec[0], sec[-1]
    if n > 2:
        m[1:-1] = np.where(sec[:-1] * sec[1:] <= 0, 0.0, (sec[:-1] + sec[1:]) / 2.0)
    plano = np.abs(sec) < 1e-12
    for i in range(n - 1):
        if plano[i]:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / sec[i], m[i + 1] / sec[i]
        radio = math.hypot(a, b)
        if radio > 3.0:
            f = 3.0 / radio
            m[i], m[i + 1] = f * a * sec[i], f * b * sec[i]
    idx = np.clip(np.searchsorted(xs, xq, side="right") - 1, 0, n - 2)
    t = (xq - xs[idx]) / h[idx]
    t2, t3 = t * t, t * t * t
    y = (ys[idx] * (2 * t3 - 3 * t2 + 1) + h[idx] * m[idx] * (t3 - 2 * t2 + t)
         + ys[idx + 1] * (-2 * t3 + 3 * t2) + h[idx] * m[idx + 1] * (t3 - t2))
    y = np.where(xq <= xs[0], ys[0], y)
    return np.where(xq >= xs[-1], ys[-1], y)


# --- cuentagotas y Auto -----------------------------------------------------------

def white_balance_from_rgb(r: float, g: float, b: float) -> tuple[int, int]:
    """Temperatura y tinte que dejan neutro un pixel que debía ser blanco o gris.

    Son los mismos dos ejes del panel: temperatura sube el rojo y baja el azul
    (`rr = 1 + t/400`, `bb = 1 - t/400`) y el tinte quita verde (`gg = 1 - n/400`).
    Con esas tres ganancias se pueden igualar los tres canales: primero rojo
    contra azul y luego el verde contra ellos. Si la dominante es más fuerte de
    lo que el rango permite, se queda en el tope (y un segundo clic afina).
    """
    r, g, b = (max(1.0, float(v)) for v in (r, g, b))
    c = (b - r) / (b + r)
    destino = (1.0 + c) * r
    n = 1.0 - destino / g
    temp = max(-100, min(100, round(c * 400)))
    tint = max(-100, min(100, round(n * 400)))
    return int(temp), int(tint)


def hsl_pick(r: float, g: float, b: float) -> dict:
    """Los rangos del calificador HSL alrededor de un color elegido con el cuentagotas."""
    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    return {
        "hsl_on": True,
        "hsl_h": round(h * 360.0, 1),
        "hsl_h_width": 40.0,
        "hsl_h_soft": 20.0,
        "hsl_s_lo": max(0.0, round(s * 100 - 35, 1)),
        "hsl_s_hi": min(100.0, round(s * 100 + 35, 1)),
        "hsl_s_soft": 15.0,
        "hsl_l_lo": max(0.0, round(l * 100 - 40, 1)),
        "hsl_l_hi": min(100.0, round(l * 100 + 40, 1)),
        "hsl_l_soft": 15.0,
    }


def auto_adjust(rgb: np.ndarray) -> dict:
    """Los cambios que el botón Auto le suma a la Básica, mirando una imagen RGB uint8.

    Lo mismo que hace el Auto de Lumetri, en pequeño: lleva el tono medio a un
    gris agradable con la exposición, estira el rango con blancos y negros, y
    abre sombras o baja luces si se pierden detalles en los extremos. Cada
    número es un *incremento*: pulsar Auto de nuevo sobre una imagen que ya
    quedó bien no la mueve.
    """
    a = np.asarray(rgb)
    if a.ndim != 3 or a.shape[0] == 0 or a.shape[1] == 0:
        return {"exposure": 0, "contrast": 0, "whites": 0.0, "blacks": 0.0,
                "shadows": 0.0, "highlights": 0.0}
    paso = max(1, int(math.sqrt(a.shape[0] * a.shape[1] / 40000)))
    a = a[::paso, ::paso, :3].astype(np.float32) / 255.0
    luma = a @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    p1, p50, p99 = (float(v) for v in np.percentile(luma, (1, 50, 99)))
    exposure = 100.0 * math.log2(0.46 / max(p50, 0.02))
    exposure = max(-150.0, min(150.0, exposure)) * 0.8
    # Después de la exposición, los extremos se corren con ella.
    factor = 2.0 ** (exposure / 100.0)
    alto = min(1.0, p99 * factor)
    bajo = min(1.0, p1 * factor)
    whites = max(-60.0, min(60.0, (0.96 - alto) * 220.0))
    blacks = max(-60.0, min(60.0, (0.03 - bajo) * 220.0))
    oscuros = float(np.mean(luma < 0.12))
    claros = float(np.mean(luma > 0.9))
    return {
        "exposure": int(round(exposure)),
        "contrast": int(round(max(-20.0, min(20.0, (0.78 - (alto - bajo)) * 40.0)))),
        "whites": round(whites, 1),
        "blacks": round(blacks, 1),
        "shadows": round(min(60.0, oscuros * 120.0), 1),
        "highlights": round(-min(60.0, claros * 120.0), 1),
    }

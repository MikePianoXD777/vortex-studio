"""Lumetri Color aplicado a la imagen.

Cómo se hace rápido. Casi todo Lumetri es una función del color de *cada
pixel por separado*: altas luces, sombras, ruedas, curvas de tono, el
calificador HSL con su corrección... Una función así se puede calcular una
sola vez sobre una rejilla de 33×33×33 colores (36 mil, unos milisegundos con
numpy) y guardarla como un LUT 3D. Luego el filtro `lut3d` de FFmpeg —que
corre en C, con interpolación tetraédrica— la aplica a los 2 millones de
pixeles de un cuadro 1080p. Ese es el truco: la imagen nunca pasa por Python.

- Las curvas RGB con puntos van en una tabla 1D aparte (`lut1d`, 256 niveles),
  porque una curva con un doblez marcado no sobrevive a una rejilla de 33.
- Lo único que no es función del color solito es la nitidez y el desenfoque
  del HSL secundario: ahí se parte la imagen, se desenfoca/afila una copia y
  se mezcla con `maskedmerge` usando como máscara otro LUT 3D (la matriz).

Las tablas se guardan como archivos `.cube` temporales, con nombre por
firma de los ajustes, así que mover una rueda recalcula la tabla y nada más
cambia; con el clip quieto no se recalcula nada.

La misma función `transform` (numpy, sobre cualquier arreglo de colores)
sirve de referencia exacta y para las pruebas.
"""

from __future__ import annotations

import atexit
import colorsys
import hashlib
import os
import shutil
import tempfile
import threading
from collections import OrderedDict, deque

import numpy as np

from vortex_studio.model.lumetri import HUE_CURVES, ZONES, Lumetri, sample_curve

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
SIZE = 33           # rejilla normal
SIZE_FINE = 45      # con HSL o curvas de tono: los bordes del calificador piden más


# --- espacios de color, vectorizados -------------------------------------------------

def _luma(c: np.ndarray) -> np.ndarray:
    return c @ LUMA


def _rgb_to_hls(c: np.ndarray):
    """(h en 0..1, l, s) de HSL. Los grises tienen h = 0 y s = 0."""
    mx, mn = c.max(axis=-1), c.min(axis=-1)
    d = mx - mn
    l = (mx + mn) / 2
    s = np.where(d < 1e-6, 0.0, d / np.maximum(1e-6, 1 - np.abs(2 * l - 1)))
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    dd = np.maximum(d, 1e-6)
    h = np.where(mx == r, ((g - b) / dd) % 6,
                 np.where(mx == g, (b - r) / dd + 2, (r - g) / dd + 4)) / 6.0
    h = np.where(d < 1e-6, 0.0, h)
    return h % 1.0, l, np.clip(s, 0, 1)


def _rgb_to_hsv(c: np.ndarray):
    mx, mn = c.max(axis=-1), c.min(axis=-1)
    d = mx - mn
    s = np.where(mx < 1e-6, 0.0, d / np.maximum(mx, 1e-6))
    r, g, b = c[..., 0], c[..., 1], c[..., 2]
    dd = np.maximum(d, 1e-6)
    h = np.where(mx == r, ((g - b) / dd) % 6,
                 np.where(mx == g, (b - r) / dd + 2, (r - g) / dd + 4)) / 6.0
    h = np.where(d < 1e-6, 0.0, h)
    return h % 1.0, s, mx


def _hsv_to_rgb(h, s, v) -> np.ndarray:
    k = (np.stack([h, h, h], axis=-1) * 6.0 + np.array([0.0, 4.0, 2.0])) % 6.0
    f = np.clip(np.minimum(k, 4.0 - k), 0.0, 1.0)
    return (v[..., None] * (1.0 - s[..., None] * f)).astype(np.float32)


def _smooth(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _hue_rgb(grados: float) -> np.ndarray:
    """El color puro de un tono, restado de su luma: un empujón de color que no cambia el brillo."""
    rgb = np.array(colorsys.hsv_to_rgb((grados % 360.0) / 360.0, 1.0, 1.0), dtype=np.float32)
    return rgb - float(rgb @ LUMA)


def wheel_vector(x: float, y: float) -> np.ndarray:
    """El empujón de color de un punto de la rueda: tono por el ángulo, fuerza por el radio.

    Rojo a la derecha y los tonos giran en contra del reloj (verde arriba a
    la izquierda, azul abajo a la izquierda), como el disco que se dibuja en
    `ui/lumetri_widgets.py`.
    """
    radio = min(1.0, float(np.hypot(x, y)))
    if radio < 1e-9:
        return np.zeros(3, dtype=np.float32)
    angulo = float(np.degrees(np.arctan2(y, x)))
    return _hue_rgb(angulo) * radio


# --- la función de color -------------------------------------------------------------

def _band(x: np.ndarray, lo: float, hi: float, soft: float) -> np.ndarray:
    """1 dentro de [lo, hi], 0 más allá de `soft`, y suave entre los dos."""
    if soft <= 1e-6:
        return ((x >= lo) & (x <= hi)).astype(np.float32)
    return _smooth((x - (lo - soft)) / soft) * _smooth(((hi + soft) - x) / soft)


def _hue_band(h: np.ndarray, centro: float, ancho: float, soft: float) -> np.ndarray:
    if ancho >= 359.9:
        return np.ones_like(h)
    d = np.abs(((h * 360.0 - centro + 180.0) % 360.0) - 180.0)
    mitad = ancho / 2.0
    if soft <= 1e-6:
        return (d <= mitad).astype(np.float32)
    return _smooth(((mitad + soft) - d) / soft)


def _stages_before_hsl(c: np.ndarray, lum: Lumetri) -> np.ndarray:
    """Básica, creativa, ruedas y curvas de tono: lo que viene antes del HSL secundario."""
    c = np.clip(c.astype(np.float32), 0.0, 1.0)

    if not lum.basic_is_neutral:
        L = _luma(c)
        d = (lum.highlights * L ** 2 + lum.shadows * (1 - L) ** 2
             + lum.whites * L ** 4 + lum.blacks * (1 - L) ** 4) / 100.0 * 0.30
        c = np.clip(c + d[..., None], 0.0, 1.0)

    if not lum.creative_is_neutral:
        L = _luma(c)
        factor = np.full_like(L, lum.c_saturation / 100.0)
        if lum.vibrance:
            _, s, _ = _rgb_to_hsv(c)
            v = lum.vibrance / 100.0
            # Positiva: empuja más a lo apagado y casi nada a lo ya saturado.
            # Negativa: apaga más lo que ya estaba muy saturado.
            factor = factor * (1.0 + v * ((1.0 - s) if v > 0 else (0.5 + 0.5 * s)))
        c = np.clip(L[..., None] + (c - L[..., None]) * np.maximum(0.0, factor)[..., None],
                    0.0, 1.0)
        if lum.tone_sh_sat or lum.tone_hi_sat:
            L = _luma(c)
            pivote = 0.5 + lum.tone_balance / 200.0
            w_sh = np.clip(1.0 - L / max(0.05, pivote), 0.0, 1.0)
            w_hi = np.clip((L - pivote) / max(0.05, 1.0 - pivote), 0.0, 1.0)
            c = c + (w_sh[..., None] * _hue_rgb(lum.tone_sh_hue) * (lum.tone_sh_sat / 100.0 * 0.25)
                     + w_hi[..., None] * _hue_rgb(lum.tone_hi_hue) * (lum.tone_hi_sat / 100.0 * 0.25))
            c = np.clip(c, 0.0, 1.0)

    if not lum.wheels_are_neutral:
        L = _luma(c)
        pesos = {"shadows": (1.0 - L) ** 2, "mids": 4.0 * L * (1.0 - L), "highs": L ** 2}
        for zona in ZONES:
            x, y = getattr(lum, f"{zona}_x"), getattr(lum, f"{zona}_y")
            brillo = getattr(lum, f"{zona}_lum") / 100.0 * 0.25
            if not (x or y or brillo):
                continue
            c = c + pesos[zona][..., None] * (wheel_vector(x, y) * 0.30 + brillo)
        c = np.clip(c, 0.0, 1.0)

    if not lum.hue_curves_are_neutral:
        h, s, v = _rgb_to_hsv(c)
        L = _luma(c)
        tablas = {n: sample_curve(getattr(lum, n), True if n != "luma_sat" else False)
                  for n in HUE_CURVES if getattr(lum, n)}
        paso = np.linspace(0.0, 1.0, 256)
        s2, h2, v2 = s, h, v
        if "hue_sat" in tablas:
            s2 = s2 * 2.0 * np.interp(h, paso, tablas["hue_sat"])
        if "luma_sat" in tablas:
            s2 = s2 * 2.0 * np.interp(np.clip(L, 0, 1), paso, tablas["luma_sat"])
        if "hue_hue" in tablas:
            h2 = (h + (np.interp(h, paso, tablas["hue_hue"]) - 0.5)) % 1.0
        if "hue_lum" in tablas:
            v2 = v2 * (1.0 + (2.0 * np.interp(h, paso, tablas["hue_lum"]) - 1.0) * s)
        c = np.clip(_hsv_to_rgb(h2, np.clip(s2, 0, 1), np.clip(v2, 0, 1)), 0.0, 1.0)
    return c


def matte(c: np.ndarray, lum: Lumetri) -> np.ndarray:
    """La máscara del calificador HSL (0..1) para colores `c`, ya pasados por lo de antes."""
    h, l, s = _rgb_to_hls(c)
    # Un gris no tiene tono (el cálculo le da 0°, «rojo»): si no se apaga el
    # tono en lo que casi no tiene color, elegir el rojo se llevaría los grises.
    sin_color = _smooth(s / 0.08) if lum.hsl_h_width < 359.9 else 1.0
    return (_hue_band(h, lum.hsl_h, lum.hsl_h_width, lum.hsl_h_soft) * sin_color
            * _band(s, lum.hsl_s_lo / 100.0, lum.hsl_s_hi / 100.0, lum.hsl_s_soft / 100.0)
            * _band(l, lum.hsl_l_lo / 100.0, lum.hsl_l_hi / 100.0, lum.hsl_l_soft / 100.0))


def _hsl_correct(c: np.ndarray, lum: Lumetri) -> np.ndarray:
    t, n = lum.hsl_temp / 400.0, lum.hsl_tint / 400.0
    c2 = c * np.array([1.0 + t, 1.0 - n, 1.0 - t], dtype=np.float32)
    L = _luma(c2)[..., None]
    c2 = L + (c2 - L) * max(0.0, lum.hsl_sat / 100.0)
    c2 = (c2 - 0.5) * (lum.hsl_contrast / 100.0) + 0.5
    return np.clip(c2, 0.0, 1.0)


def transform(c: np.ndarray, lum: Lumetri) -> np.ndarray:
    """La corrección completa de Lumetri sobre colores RGB en 0..1 (forma (..., 3)).

    No incluye las curvas RGB con puntos, que van en su tabla 1D (`curves_1d`)
    y se aplican antes.
    """
    c = _stages_before_hsl(c, lum)
    if lum.hsl_is_neutral:
        return c
    m = matte(c, lum)
    if lum.hsl_show_mask:
        return np.repeat(m[..., None], 3, axis=-1).astype(np.float32)
    corregido = _hsl_correct(c, lum)
    return c + m[..., None] * (corregido - c)


def curves_1d(lum: Lumetri) -> np.ndarray:
    """Las curvas RGB como tabla (256, 3): la maestra y luego la de cada canal."""
    maestra = sample_curve(lum.curve_points("m"), False)
    tabla = np.empty((256, 3), dtype=np.float32)
    for i, k in enumerate(("r", "g", "b")):
        canal = sample_curve(lum.curve_points(k), False)
        # La del canal se aplica sobre la salida de la maestra (como en Premiere).
        tabla[:, i] = np.interp(maestra, np.linspace(0.0, 1.0, 256), canal)
    return tabla


def apply_array(rgb: np.ndarray, lum: Lumetri) -> np.ndarray:
    """Referencia exacta, sin LUT: aplica Lumetri a una imagen RGB uint8 (alto, ancho, 3).

    Lenta (todo en float). Sirve para comparar con el camino rápido y para
    miniaturas; el editor usa los LUT.
    """
    c = rgb[..., :3].astype(np.float32) / 255.0
    if not lum.rgb_curves_are_neutral:
        tabla = curves_1d(lum)
        idx = np.clip(np.rint(c * 255.0), 0, 255).astype(np.int32)
        c = np.stack([tabla[idx[..., i], i] for i in range(3)], axis=-1)
    c = transform(c, lum)
    return np.clip(np.rint(c * 255.0), 0, 255).astype(np.uint8)


# --- las tablas y su caché -------------------------------------------------------------

def build_cube(lum: Lumetri, size: int = SIZE, mascara: bool = False) -> np.ndarray:
    """La tabla 3D (b, g, r, 3): `transform` evaluada en la rejilla, o la máscara del HSL."""
    paso = np.linspace(0.0, 1.0, size, dtype=np.float32)
    B, G, R = np.meshgrid(paso, paso, paso, indexing="ij")
    c = np.stack([R, G, B], axis=-1)
    if mascara:
        m = matte(_stages_before_hsl(c, lum), lum)
        return np.repeat(m[..., None], 3, axis=-1).astype(np.float32)
    return transform(c, lum)


def _cube_text(tabla: np.ndarray, cabecera: str) -> str:
    plano = tabla.reshape(-1, 3)
    cuerpo = ("%.5f %.5f %.5f\n" * len(plano)) % tuple(np.clip(plano, 0.0, 1.0).ravel().tolist())
    return cabecera + "\n" + cuerpo


_lock = threading.Lock()
_dir: str | None = None
_cache: "OrderedDict[tuple, dict]" = OrderedDict()
MAX_CACHED = 24
_expulsadas: "deque[dict]" = deque()


def _folder() -> str:
    global _dir
    if _dir is None or not os.path.isdir(_dir):
        _dir = tempfile.mkdtemp(prefix="vortex-lumetri-")
        atexit.register(shutil.rmtree, _dir, True)
    return _dir


def _write(nombre: str, texto: str) -> str:
    destino = os.path.join(_folder(), nombre)
    # Se escribe aparte y se renombra: otro hilo puede estar armando un grafo
    # que lee justo este archivo.
    temporal = f"{destino}.{threading.get_ident()}.tmp"
    with open(temporal, "w", encoding="ascii") as f:
        f.write(texto)
    os.replace(temporal, destino)
    return destino


def files_for(lum: Lumetri) -> dict:
    """Las rutas de las tablas de estos ajustes (`lut1d`, `lut3d`, `matte`; None si no hacen falta).

    Las tablas se calculan y se escriben SIN el candado: el candado solo
    protege el diccionario, así que un acierto de caché nunca espera a que
    otro hilo termine de escribir las tablas de otra firma.
    """
    firma = lum.signature
    with _lock:
        hallado = _cache.get(firma)
        if hallado is not None and all(p is None or os.path.exists(p) for p in hallado.values()):
            _cache.move_to_end(firma)
            return hallado
    huella = hashlib.sha1(repr(firma).encode()).hexdigest()[:16]
    salida = {"lut1d": None, "lut3d": None, "matte": None}
    if not lum.rgb_curves_are_neutral:
        salida["lut1d"] = _write(f"{huella}.1d.cube",
                                 _cube_text(curves_1d(lum), "LUT_1D_SIZE 256"))
    if not lum.cube_is_neutral:
        fino = lum.hsl_on or not lum.hue_curves_are_neutral
        tam = SIZE_FINE if fino else SIZE
        salida["lut3d"] = _write(f"{huella}.3d.cube",
                                 _cube_text(build_cube(lum, tam), f"LUT_3D_SIZE {tam}"))
        if lum.has_spatial:
            salida["matte"] = _write(
                f"{huella}.m.cube",
                _cube_text(build_cube(lum, tam, mascara=True), f"LUT_3D_SIZE {tam}"))
    with _lock:
        _cache[firma] = salida
        while len(_cache) > MAX_CACHED:
            _, expulsada = _cache.popitem(last=False)
            # No se borra al expulsar: otro hilo puede estar por armar un grafo
            # con esos archivos. Se borran cuando ya van `MAX_CACHED` expulsiones
            # detrás (es decir, la caché en disco guarda el doble).
            _expulsadas.append(expulsada)
            while len(_expulsadas) > MAX_CACHED:
                for ruta in _expulsadas.popleft().values():
                    if ruta and not any(ruta in v.values() for v in _cache.values()):
                        try:
                            os.remove(ruta)
                        except OSError:
                            pass
    return salida


def add_to_graph(graph, previous, lum: Lumetri, height: int = 1080):
    """Cuelga los filtros de Lumetri después de `previous` y devuelve el último nodo."""
    archivos = files_for(lum)

    def seguir(nodo):
        nonlocal previous
        previous.link_to(nodo)
        previous = nodo

    if archivos["lut1d"]:
        seguir(graph.add("lut1d", file=archivos["lut1d"], interp="linear"))
    if not archivos["lut3d"]:
        return previous
    if not archivos["matte"]:
        seguir(graph.add("lut3d", file=archivos["lut3d"], interp="tetrahedral"))
        return previous

    # Con nitidez o desenfoque: la imagen se parte en dos. Una rama lleva la
    # corrección de color; la otra, la máscara del calificador. Después, la
    # corregida se parte otra vez y una copia se enfoca o se desenfoca, y
    # `maskedmerge` pone esa copia solo donde la máscara dice.
    partir = graph.add("split", "2")
    seguir(partir)
    corregida = graph.add("lut3d", file=archivos["lut3d"], interp="tetrahedral")
    mascara = graph.add("lut3d", file=archivos["matte"], interp="tetrahedral")
    partir.link_to(corregida, 0, 0)
    partir.link_to(mascara, 1, 0)
    base_dos = graph.add("split", "2")
    corregida.link_to(base_dos)

    cadena = []
    if lum.hsl_blur:
        sigma = max(0.3, lum.hsl_blur / 100.0 * 8.0 * max(0.25, height / 1080.0))
        cadena.append(graph.add("gblur", f"sigma={sigma:.3f}"))
    if lum.hsl_sharpen:
        cadena += [graph.add("format", "yuv444p"),
                   graph.add("unsharp", "luma_msize_x=7:luma_msize_y=7:chroma_msize_x=3"
                                        f":chroma_msize_y=3:luma_amount={lum.hsl_sharpen / 100.0 * 2.5:.3f}"
                                        ":chroma_amount=0"),
                   graph.add("format", "gbrp")]
    primero = graph.add("format", "gbrp")
    base_dos.link_to(primero, 1, 0)
    ultimo = primero
    for nodo in cadena:
        ultimo.link_to(nodo)
        ultimo = nodo

    base_fmt = graph.add("format", "gbrp")
    base_dos.link_to(base_fmt, 0, 0)
    mascara_fmt = graph.add("format", "gbrp")
    mascara.link_to(mascara_fmt)
    juntar = graph.add("maskedmerge")
    base_fmt.link_to(juntar, 0, 0)
    ultimo.link_to(juntar, 0, 1)
    mascara_fmt.link_to(juntar, 0, 2)
    final = graph.add("format", "rgb24")
    juntar.link_to(final)
    return final

"""El compositor del modo Diseño: una composición y un instante → un cuadro.

Reparte el trabajo con el motor de Vortex Photo:

- **El contenido de cada capa** (la foto con sus ajustes, filtro y máscara; el
  texto; la forma; la sombra, el contorno y el brillo) lo hace el `Renderer`
  de Photo, y aquí se guarda ya listo para pintar. Su llave es la firma del
  contenido **sin posición, escala, giro ni opacidad**: una capa que solo se
  mueve, gira, crece o se desvanece no se vuelve a calcular nunca.
- **La colocación** se hace aquí con `QPainter` y la matriz completa de la
  capa (con sus padres), en subpíxeles: un movimiento lento no brinca de
  píxel en píxel como brincaría con la colocación entera de Photo.
- **El cuadro entero** también se guarda: si nada cambió respecto a un cuadro
  ya hecho (un rótulo quieto después de su entrada), se entrega el mismo.

Sale una `QImage` ARGB32 premultiplicada del tamaño de la composición por la
escala pedida: a escala de pantalla en la vista previa y a 1.0 al exportar,
con las mismas cuentas, así que lo que se ve es lo que sale.
"""

from __future__ import annotations

import json
import math
from collections import OrderedDict
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform

from vortex_studio.design import geometry as geo
from vortex_studio.design import presets
from vortex_studio.design.model import Composition, CompLayer, format_counter, view
from vortex_studio.model import keyframes as kf
from vortex_studio.photo._util import ensure_qt, from_qimage, gaussian_blur, parse_color, to_qimage
from vortex_studio.photo.assets import AssetStore
from vortex_studio.photo.blend import composite
from vortex_studio.photo.document import KIND_ADJUST, KIND_TEXT, Document, layer_to_dict
from vortex_studio.photo.effects import apply_effects
from vortex_studio.photo.render import Renderer

PREMUL = QImage.Format.Format_ARGB32_Premultiplied

# Modo de fusión de Photo → modo de composición de Qt. Los cuatro de color
# (Tono, Saturación, Color, Luminosidad) no existen en Qt: van por numpy.
QT_BLENDS = {
    "Multiplicar": QPainter.CompositionMode.CompositionMode_Multiply,
    "Oscurecer": QPainter.CompositionMode.CompositionMode_Darken,
    "Subexponer color": QPainter.CompositionMode.CompositionMode_ColorBurn,
    "Trama": QPainter.CompositionMode.CompositionMode_Screen,
    "Aclarar": QPainter.CompositionMode.CompositionMode_Lighten,
    "Sobreexponer color": QPainter.CompositionMode.CompositionMode_ColorDodge,
    "Superponer": QPainter.CompositionMode.CompositionMode_Overlay,
    "Luz suave": QPainter.CompositionMode.CompositionMode_SoftLight,
    "Luz fuerte": QPainter.CompositionMode.CompositionMode_HardLight,
    "Diferencia": QPainter.CompositionMode.CompositionMode_Difference,
    "Exclusión": QPainter.CompositionMode.CompositionMode_Exclusion,
}
NUMPY_BLENDS = ("Tono", "Saturación", "Color", "Luminosidad")

MAX_SIDE = 4096             # tope del lado del contenido de una capa
MOTION_SAMPLES = 8
_BUCKET = 1.25              # la calidad del contenido sube en escalones de 25 %


def premultiplied(pixels: np.ndarray) -> QImage:
    """RGBA sin premultiplicar (numpy) → QImage lista para pintar."""
    return to_qimage(pixels).convertToFormat(PREMUL)


def to_rgba(image: QImage) -> np.ndarray:
    """El cuadro como RGBA `uint8` sin premultiplicar (para pruebas y exportar)."""
    return from_qimage(image)


def blur_image(image: QImage, radius: float) -> tuple[QImage, int]:
    """Desenfoca una imagen premultiplicada. Devuelve (imagen, margen que creció).

    Reduce, desenfoca en chico y amplía: con radios de animación (10-40 px)
    no se nota contra el gaussiano completo y cuesta una fracción.
    """
    if radius < 0.3 or image.isNull():
        return image, 0
    pad = int(math.ceil(radius * 2.2)) + 1
    w, h = image.width() + 2 * pad, image.height() + 2 * pad
    f = max(1.0, radius / 2.0)
    sw, sh = max(1, int(round(w / f))), max(1, int(round(h / f)))
    chica = QImage(sw, sh, PREMUL)
    chica.fill(0)
    p = QPainter(chica)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.scale(sw / w, sh / h)
    p.drawImage(QPointF(pad, pad), image)
    p.end()
    # Sobre el premultiplicado: así el color no se ensucia en las orillas.
    paso = chica.bytesPerLine()
    datos = np.frombuffer(chica.constBits(), np.uint8, count=paso * sh).reshape(sh, paso)
    px = datos[:, :sw * 4].reshape(sh, sw, 4).astype(np.float32)
    px = gaussian_blur(px, max(0.4, radius / f / 1.6))
    listo = np.ascontiguousarray(np.clip(px + 0.5, 0, 255).astype(np.uint8))
    borrosa = QImage(listo.data, sw, sh, sw * 4, PREMUL).copy()
    salida = QImage(w, h, PREMUL)
    salida.fill(0)
    p = QPainter(salida)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage(QRectF(0, 0, w, h), borrosa)
    p.end()
    return salida, pad


# --- texto por unidades ----------------------------------------------------------

def _split(texto: str, unit: str) -> list[tuple[int, int]]:
    """Tramos (inicio, largo) de una línea: letras, palabras o la línea."""
    if unit == "line":
        return [(0, len(texto))] if texto.strip() else []
    tramos, i, n = [], 0, len(texto)
    while i < n:
        if texto[i].isspace():
            i += 1
            continue
        j = i + 1
        if unit == "word":
            while j < n and not texto[j].isspace():
                j += 1
        else:
            # Las marcas que se pegan a la letra anterior (acentos sueltos,
            # modificadores de emoji) van con ella.
            import unicodedata
            while j < n and (unicodedata.combining(texto[j]) or texto[j] in "‍️"
                             or 0xDC00 <= ord(texto[j]) <= 0xDFFF):
                j += 1
        tramos.append((i, j - i))
        i = j
    return tramos


def text_units(layer, unit: str) -> list[tuple[list, QRectF]]:
    """Las unidades del texto ya acomodado: (trazos de glifos, caja) cada una,
    en píxeles de la caja de la capa. El acomodo es el mismo de Photo."""
    from vortex_studio.photo.text import _lines

    layouts, _ = _lines(layer)
    unidades = []
    for lay in layouts:
        texto = lay.text()
        for i in range(lay.lineCount()):
            linea = lay.lineAt(i)
            ini, largo = linea.textStart(), linea.textLength()
            for s, n in _split(texto[ini:ini + largo], unit):
                trazos = linea.glyphRuns(ini + s, n)
                if not trazos:
                    continue
                caja = QRectF()
                for tr in trazos:
                    caja = caja.united(tr.boundingRect())
                unidades.append((trazos, caja, lay))
    return unidades


def count_units(layer, unit: str) -> int:
    texto = layer.text.upper() if layer.uppercase else layer.text
    return sum(len(_split(linea, unit)) for linea in texto.split("\n")) if unit != "line" \
        else len(text_units(layer, unit))


# --- el compositor ------------------------------------------------------------------

class CompRenderer:
    def __init__(self, store: AssetStore, max_cache_bytes: int = 256 * 1024 * 1024,
                 max_frame_bytes: int = 192 * 1024 * 1024) -> None:
        ensure_qt()
        self.store = store
        self.photo = Renderer(store, max_cache_bytes=max_cache_bytes // 2)
        self.max_cache_bytes = int(max_cache_bytes)
        self.max_frame_bytes = int(max_frame_bytes)
        self._content: OrderedDict = OrderedDict()     # llave → (QImage, ox, oy, bytes)
        self._bytes = 0
        self._frames: OrderedDict = OrderedDict()      # firma del cuadro → (QImage, bytes)
        self._frame_bytes = 0
        # Para las pruebas y para medir.
        self.builds = 0          # contenidos de capa hechos de nuevo
        self.hits = 0            # contenidos servidos de la caché
        self.frame_hits = 0      # cuadros enteros servidos de la caché
        self.frame_builds = 0

    def invalidate(self) -> None:
        self._content.clear()
        self._frames.clear()
        self._bytes = self._frame_bytes = 0
        self.photo.invalidate()

    def cache_bytes(self) -> int:
        return self._bytes + self._frame_bytes + self.photo.cache_bytes()

    # --- contenido de una capa ---------------------------------------------------

    @staticmethod
    def _sig(layer, frozen: bool) -> str:
        """Firma de lo que cambia los píxeles de la capa (sin posición, giro,
        opacidad ni modo). En una composición congelada se calcula una vez."""
        if frozen:
            guardada = layer.__dict__.get("_vs_sig")
            if guardada is not None:
                return guardada
        d = layer_to_dict(layer)
        for k in ("id", "name", "visible", "locked", "opacity", "blend"):
            d.pop(k, None)
        for k in ("cx", "cy", "rotation"):
            d["transform"].pop(k, None)
        firma = json.dumps(d, sort_keys=True, default=str)
        if frozen:
            layer.__dict__["_vs_sig"] = firma
        return firma

    def _put(self, key, valor) -> None:
        img = valor[0]
        n = img.sizeInBytes() if img is not None else 0
        if key in self._content:
            self._bytes -= self._content.pop(key)[3]
        self._content[key] = (*valor, n)
        self._bytes += n
        while self._bytes > self.max_cache_bytes and len(self._content) > 1:
            _, viejo = self._content.popitem(last=False)
            self._bytes -= viejo[3]

    def _static_content(self, v: CompLayer, q: float, frozen: bool, rot: float = 0.0):
        """(imagen premultiplicada, margen izq, margen arriba) de la capa quieta.

        `rot` es el giro final de la capa: la sombra se mide en la composición
        y tiene que caer hacia el mismo lado aunque la capa (o su padre) gire."""
        capa = v.layer
        con_sombra = capa.effects.shadow.enabled
        rot = round(rot % 360.0, 2) if con_sombra else 0.0
        key = (self._sig(capa, frozen), round(q, 5), rot)
        item = self._content.get(key)
        if item is not None:
            self._content.move_to_end(key)
            self.hits += 1
            return item[0], item[1], item[2]
        self.builds += 1
        if con_sombra and abs(rot - capa.transform.rotation % 360.0) > 1e-3:
            capa = replace(capa, transform=replace(capa.transform, rotation=rot))
        px, ox, oy = self.photo.render_layer_fx(None, capa, q)
        img = premultiplied(px) if px is not None and px.size else None
        self._put(key, (img, ox, oy))
        return img, ox, oy

    def _unit_content(self, v: CompLayer, t: float, q: float, unit: str, reveal: float,
                      comp: Composition, rot: float = 0.0):
        """El texto dibujado unidad por unidad, cada una con su desplazamiento."""
        self.builds += 1
        capa = v.layer
        unidades = text_units(capa, unit)
        n = len(unidades)
        offs = presets.unit_offsets(v, t, n, comp.height)
        s_capa = max(1e-6, v.scale / 100.0)
        visibles = n if reveal >= 1.0 else int(round(n * max(0.0, reveal)))
        # Margen: lo que una unidad se puede salir de la caja (en px de la capa).
        mx = my = 2.0
        for o in offs:
            crece = max(0.0, o.scale - 1.0) * capa.font_size
            mx = max(mx, abs(o.dx) / s_capa + crece + o.blur * 2.5 / s_capa)
            my = max(my, abs(o.dy) / s_capa + crece + o.blur * 2.5 / s_capa)
        mx, my = min(mx, 3000.0), min(my, 3000.0)
        bw, bh = capa.transform.width, capa.transform.height
        w = max(1, int(math.ceil((bw + 2 * mx) * q)))
        h = max(1, int(math.ceil((bh + 2 * my) * q)))
        img = QImage(w, h, PREMUL)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.scale(q, q)
        p.translate(mx, my)
        r, g, b, a = parse_color(capa.color, (255, 255, 255, 255))
        p.setPen(QColor(r, g, b, a))
        for i, (trazos, caja, _lay) in enumerate(unidades):
            if i >= visibles:
                continue
            o = offs[i]
            if o.opacity <= 0.002 or o.scale <= 0.0:
                continue
            cx, cy = caja.center().x(), caja.center().y()
            p.save()
            # Los desplazamientos van en px de la composición: se pasan a la capa.
            p.translate(cx + o.dx / s_capa, cy + o.dy / s_capa)
            if o.rotation:
                p.rotate(o.rotation)
            if o.scale != 1.0:
                p.scale(o.scale, o.scale)
            p.setOpacity(min(1.0, o.opacity))
            if o.blur > 0.3:
                # La unidad sola, desenfocada: se dibuja aparte y se pega.
                pad = 2.0
                uw = max(1, int(math.ceil((caja.width() + 2 * pad) * q)))
                uh = max(1, int(math.ceil((caja.height() + 2 * pad) * q)))
                sola = QImage(uw, uh, PREMUL)
                sola.fill(0)
                pu = QPainter(sola)
                pu.setRenderHint(QPainter.RenderHint.Antialiasing)
                pu.setRenderHint(QPainter.RenderHint.TextAntialiasing)
                pu.scale(q, q)
                pu.translate(-caja.left() + pad, -caja.top() + pad)
                pu.setPen(QColor(r, g, b, a))
                for tr in trazos:
                    pu.drawGlyphRun(QPointF(0, 0), tr)
                pu.end()
                borrosa, bpad = blur_image(sola, o.blur * q / s_capa)
                p.scale(1.0 / q, 1.0 / q)
                p.drawImage(QPointF(-(caja.width() / 2 + pad) * q - bpad,
                                    -(caja.height() / 2 + pad) * q - bpad), borrosa)
            else:
                p.translate(-cx, -cy)
                for tr in trazos:
                    p.drawGlyphRun(QPointF(0, 0), tr)
            p.restore()
        p.end()
        ox, oy = int(round(mx * q)), int(round(my * q))
        if not capa.effects.is_off():
            efectos = Renderer._effects_for_box(
                replace(capa, transform=replace(capa.transform, rotation=rot)))
            px, ex, ey = apply_effects(from_qimage(img), efectos, q)
            img = premultiplied(px)
            ox, oy = ox + ex, oy + ey
        return img, ox, oy

    # --- la lista de dibujo ---------------------------------------------------------

    def _quality(self, cl: CompLayer, v: CompLayer, mundo, scale: float) -> float:
        """A qué escala se hace el contenido: la mayor a la que se va a ver,
        para que una capa que crece no se rehaga en cada cuadro."""
        s_ahora = geo.scale_of(mundo)
        propio = max(1e-6, v.scale / 100.0)
        pico = max([propio] + [kf.value_of(k) / 100.0 for k in cl.anim.get("scale", ())])
        s = max(s_ahora, s_ahora / propio * pico, 1e-4)
        q = scale * s
        q = _BUCKET ** math.ceil(math.log(max(q, 1e-4), _BUCKET) - 1e-9)
        t = v.layer.transform
        lado = max(t.width, t.height, 1.0)
        return max(min(q, MAX_SIDE / lado), 1.0 / lado)

    def _plan(self, comp: Composition, t: float, scale: float, hide, frozen: bool) -> list:
        """Qué hay que pintar en `t`: una entrada por capa visible."""
        solos = [c for c in comp.layers if c.solo]
        plan = []
        for cl in comp.layers:
            capa = cl.layer
            if not capa.visible or cl.id in hide or not cl.active(t):
                continue
            if solos and not cl.solo:
                continue
            v = view(cl, t)
            if v is not cl:
                v.layer.__dict__.pop("_vs_sig", None)
            vt = v.layer.transform
            if vt.width <= 0 or vt.height <= 0:
                continue
            off = presets.layer_offset(v, t)
            opacidad = min(1.0, max(0.0, v.layer.opacity)) * min(1.0, max(0.0, off.opacity))
            if opacidad <= 0.001 and capa.kind != KIND_ADJUST:
                continue
            mundo = geo.world_matrix(comp, cl, t, v=v)
            if geo.scale_of(mundo) <= 1e-6:
                continue
            if v.counter.enabled and capa.kind == KIND_TEXT:
                if v.layer is cl.layer:
                    v = _shallow(v)
                v.layer.text = format_counter(v.counter)
                v.layer.__dict__.pop("_vs_sig", None)
            unidad, reveal = "", 1.0
            if capa.kind == KIND_TEXT:
                unidad = presets.unit_mode(v, t)
                reveal = min(1.0, max(0.0, v.reveal / 100.0)) * off.reveal
                if reveal < 1.0 and not unidad:
                    unidad = "char"
            desenfoque = max(0.0, v.blur) + off.blur * comp.height / 1080.0
            q = self._quality(cl, v, mundo, scale)
            plan.append({"cl": cl, "v": v, "m": mundo, "op": opacidad, "unit": unidad,
                         "reveal": reveal, "blur": desenfoque, "q": q})
        return plan

    def _signature(self, comp: Composition, plan: list, t: float, scale: float, frozen: bool):
        partes = [comp.width, comp.height, comp.background, round(scale, 5)]
        for e in plan:
            v = e["v"]
            contenido = (round(t, 5),) if e["unit"] else ()
            partes.append((self._sig(v.layer, frozen and v is e["cl"]), contenido,
                           tuple(round(x, 4) for x in e["m"]), round(e["op"], 4),
                           v.layer.blend, round(e["blur"], 3), round(e["q"], 5)))
        if comp.motion_blur:
            partes.append(round(t, 5))
        return hash(tuple(partes))

    # --- pintar -----------------------------------------------------------------------

    def _content_for(self, comp, e, t, frozen):
        rot = geo.rotation_of(e["m"])
        if e["unit"]:
            return self._unit_content(e["v"], t, e["q"], e["unit"], e["reveal"], comp, rot)
        return self._static_content(e["v"], e["q"], frozen and e["v"] is e["cl"], rot)

    @staticmethod
    def _transform(m, scale: float, q: float, ox: int, oy: int, bw: float, bh: float,
                   extra: float = 0.0) -> QTransform:
        """Del píxel del contenido al píxel del cuadro."""
        a, b, c, d, tx, ty = m
        tr = QTransform(a * scale, b * scale, c * scale, d * scale, tx * scale, ty * scale)
        local = QTransform()
        local.translate(-bw / 2.0, -bh / 2.0)
        local.scale(1.0 / q, 1.0 / q)
        local.translate(-ox - extra, -oy - extra)
        total = local * tr
        # Qt, con una transformación que solo traslada, pega la imagen al píxel
        # entero: un movimiento lento iría a saltitos. Si cae entre dos píxeles
        # se le da una escala imperceptible para que tome el camino suavizado.
        if total.type() in _SOLO_TRASLADA and (
                abs(total.dx() - round(total.dx())) > 1e-3 or abs(total.dy() - round(total.dy())) > 1e-3):
            total = QTransform(1.0 + 1e-7, 0.0, 0.0, 1.0 + 1e-7, total.dx(), total.dy())
        return total

    def _draw_item(self, painter: QPainter, destino: QImage, comp, e, t, scale, frozen) -> None:
        W, H = destino.width(), destino.height()
        v = e["v"]
        img, ox, oy = self._content_for(comp, e, t, frozen)
        if img is None or img.isNull():
            return
        extra = 0
        if e["blur"] > 0.3:
            # El radio va en px de la composición: se pasa a px del contenido.
            img, extra = blur_image(img, e["blur"] * e["q"] / max(1e-6, geo.scale_of(e["m"])))
        bw, bh = v.layer.transform.width, v.layer.transform.height

        def pintar(p: QPainter, m, opacidad: float) -> None:
            p.setTransform(self._transform(m, scale, e["q"], ox, oy, bw, bh, extra))
            p.setOpacity(opacidad)
            p.drawImage(QPointF(0, 0), img)

        muestras = self._motion(comp, e, t) if comp.motion_blur and e["cl"].motion_blur else None
        modo = v.layer.blend
        if muestras is None and modo not in NUMPY_BLENDS:
            painter.save()
            if modo in QT_BLENDS:
                painter.setCompositionMode(QT_BLENDS[modo])
            pintar(painter, e["m"], e["op"])
            painter.restore()
            return
        # Capa aparte: para promediar el movimiento o para fundir con numpy.
        fmt = QImage.Format.Format_RGBA64_Premultiplied if muestras else PREMUL
        capa = QImage(W, H, fmt)
        capa.fill(0)
        p = QPainter(capa)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if muestras:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            for m in muestras:
                pintar(p, m, 1.0 / len(muestras))
        else:
            pintar(p, e["m"], 1.0)
        p.end()
        if modo in NUMPY_BLENDS:
            painter.end()
            base = from_qimage(destino)
            composite(base, from_qimage(capa), modo, e["op"], 0, 0)
            listo = premultiplied(base)
            painter.begin(destino)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawImage(0, 0, listo)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            _hints(painter)
            return
        painter.save()
        painter.resetTransform()
        if modo in QT_BLENDS:
            painter.setCompositionMode(QT_BLENDS[modo])
        painter.setOpacity(e["op"])
        painter.drawImage(0, 0, capa)
        painter.restore()

    def _motion(self, comp: Composition, e, t: float):
        """Las matrices de la capa repartidas en lo que dura el obturador, o
        None si en ese rato no se mueve (no hay nada que desenfocar)."""
        abierto = comp.frame * min(720.0, max(1.0, comp.shutter)) / 360.0
        cl = e["cl"]
        fin = geo.world_matrix(comp, cl, t + abierto)
        if all(abs(a - b) < 1e-3 for a, b in zip(e["m"], fin)):
            return None
        return [geo.world_matrix(comp, cl, t + abierto * i / (MOTION_SAMPLES - 1))
                for i in range(MOTION_SAMPLES)]

    def _adjust(self, painter: QPainter, destino: QImage, comp, e, scale) -> None:
        """Una capa de ajuste corrige lo ya pintado, en su caja y con su máscara."""
        v = e["v"]
        m = e["m"]
        s = geo.scale_of(m)
        plana = replace(v.layer)
        plana.transform = replace(v.layer.transform, cx=m[4], cy=m[5],
                                  width=v.layer.transform.width * s,
                                  height=v.layer.transform.height * s,
                                  rotation=geo.rotation_of(m))
        plana.opacity = e["op"]
        painter.end()
        base = from_qimage(destino)
        self.photo._apply_adjust_layer(base, plana, scale)
        listo = premultiplied(base)
        painter.begin(destino)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.drawImage(0, 0, listo)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        _hints(painter)

    # --- API pública ---------------------------------------------------------------------

    @staticmethod
    def size(comp: Composition, scale: float) -> tuple[int, int]:
        return (max(1, int(round(comp.width * scale))), max(1, int(round(comp.height * scale))))

    def render(self, comp: Composition, t: float, scale: float = 1.0, *, hide=(),
               frozen: bool = False) -> QImage:
        """El cuadro de la composición en el segundo `t`.

        `frozen`: la composición es una copia que nadie va a cambiar (las del
        enlace con el editor de video, o la que se reproduce): permite recordar
        la firma de cada capa en vez de recalcularla en cada cuadro.

        La imagen devuelta puede venir de la caché: no se pinta encima de ella.
        """
        scale = max(float(scale), 1e-4)
        W, H = self.size(comp, scale)
        ocultas = set(hide)
        plan = self._plan(comp, t, scale, ocultas, frozen)
        firma = self._signature(comp, plan, t, scale, frozen)
        hecho = self._frames.get(firma)
        if hecho is not None:
            self._frames.move_to_end(firma)
            self.frame_hits += 1
            return hecho[0]
        self.frame_builds += 1
        lienzo = QImage(W, H, PREMUL)
        if comp.background:
            r, g, b, a = parse_color(comp.background, (0, 0, 0, 255))
            lienzo.fill(QColor(r, g, b, a))
        else:
            lienzo.fill(0)
        painter = QPainter(lienzo)
        _hints(painter)
        for e in plan:
            if e["cl"].layer.kind == KIND_ADJUST:
                self._adjust(painter, lienzo, comp, e, scale)
            else:
                self._draw_item(painter, lienzo, comp, e, t, scale, frozen)
        painter.end()
        n = lienzo.sizeInBytes()
        if n <= self.max_frame_bytes // 2:
            self._frames[firma] = (lienzo, n)
            self._frame_bytes += n
            while self._frame_bytes > self.max_frame_bytes and len(self._frames) > 1:
                _, (_, nn) = self._frames.popitem(last=False)
                self._frame_bytes -= nn
        return lienzo

    def render_rgba(self, comp: Composition, t: float, scale: float = 1.0, **kw) -> np.ndarray:
        return to_rgba(self.render(comp, t, scale, **kw))

    def thumbnail(self, comp: Composition, max_side: int, t: float | None = None) -> QImage:
        """Miniatura en un instante representativo (por omisión, a media vida:
        ahí las entradas ya terminaron y las salidas no empiezan)."""
        lado = max(comp.width, comp.height, 1)
        if t is None:
            t = poster_time(comp)
        return self.render(comp, t, max(1, int(max_side)) / lado)


def poster_time(comp: Composition) -> float:
    return min(max(0.0, comp.duration * 0.5), max(0.0, comp.duration - comp.frame))


_SOLO_TRASLADA = (QTransform.TransformationType.TxNone, QTransform.TransformationType.TxTranslate)


def _hints(p: QPainter) -> None:
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)


def _shallow(v: CompLayer) -> CompLayer:
    """Copia de la capa con su `layer` propio (para cambiarle el texto)."""
    import copy

    nueva = copy.copy(v)
    nueva.layer = copy.copy(v.layer)
    return nueva


def flat_document(comp: Composition, t: float) -> Document:
    """La composición en `t` como un diseño de Photo (capas quietas)."""
    from vortex_studio.design.flatten import flatten

    return flatten(comp, t)

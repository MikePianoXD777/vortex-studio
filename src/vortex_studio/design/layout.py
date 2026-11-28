"""Lo que se acomoda solo: los cambios de un clip y las cajas que abrazan texto.

`apply_overrides` pone en una copia de la composición lo que un clip cambió
desde «Gráficos esenciales» (texto, color, fuente…). `apply_hug` es el «diseño
adaptable» de Premiere: una forma marcada para abrazar un texto (`hug`) toma su
ancho y se queda pegada a él, así el fondo de un rótulo crece con el nombre.

Usa QtGui para medir texto (como el motor de Photo).

Hilos: esto corre también en los hilos de render y de exportación (lo llama
`link.resolved`). Se mide con `photo.text` (`QTextLayout` sobre un `QFont`
suelto), nunca con un widget ni con las métricas de fuente de un dispositivo,
que solo valen en el hilo de la interfaz. Si se cambia la forma de medir, que siga así.
"""

from __future__ import annotations

from vortex_studio.design.model import Composition, CompLayer
from vortex_studio.photo.document import KIND_TEXT


def text_metrics(layer) -> tuple[float, float, float]:
    """(ancho natural del renglón más largo, alto total, dónde empieza en x
    dentro de la caja) del texto ya acomodado."""
    from vortex_studio.photo.text import _lines

    layouts, alto = _lines(layer)
    ancho, izq = 0.0, float(layer.transform.width)
    for lay in layouts:
        for i in range(lay.lineCount()):
            linea = lay.lineAt(i)
            ancho = max(ancho, linea.naturalTextWidth())
            izq = min(izq, linea.position().x())
    if ancho <= 0:
        izq = 0.0
    return float(ancho), float(alto), float(izq)


def fit_text(cl: CompLayer) -> None:
    """Ajusta el alto de la caja a lo que ocupa el texto, con su borde de
    arriba fijo (lo mismo que `PhotoSession.fit_text`, sin giro)."""
    from vortex_studio.photo.text import text_height

    t = cl.layer.transform
    nuevo = max(1.0, text_height(cl.layer))
    t.cy += (nuevo - t.height) / 2.0
    t.height = nuevo


def apply_overrides(comp: Composition, overrides: dict) -> None:
    for ident, campos in (overrides or {}).items():
        cl = comp.layer(ident)
        if cl is None or not isinstance(campos, dict):
            continue
        capa = cl.layer
        for campo, valor in campos.items():
            if campo in ("color", "fill", "stroke"):
                for c in "rgba":
                    cl.anim.pop(f"{campo}.{c}", None)
                setattr(capa, campo, str(valor))
            elif campo == "font_size":
                # Si el tamaño estaba animado, la animación se conserva en proporción.
                viejo = capa.font_size or 1.0
                for k in cl.anim.get("font_size", ()):
                    k[1] = float(k[1]) * float(valor) / viejo
                capa.font_size = float(valor)
            elif campo == "text":
                if cl.counter.enabled:
                    continue
                capa.text = str(valor)
            elif hasattr(capa, campo):
                setattr(capa, campo, valor)
        if capa.kind == KIND_TEXT and {"text", "font_size", "font_family", "bold",
                                       "uppercase"} & set(campos):
            fit_text(cl)


def needs_layout(comp: Composition) -> bool:
    return any(getattr(c, "hug", "") for c in comp.layers)


def apply_hug(comp: Composition) -> None:
    """Cada capa con `hug` toma el ancho del texto que abraza (más su margen)
    y se centra en él. Solo en horizontal: es lo que cambia con el texto."""
    for cl in comp.layers:
        objetivo = comp.layer(cl.hug) if cl.hug else None
        if objetivo is None or objetivo.kind != KIND_TEXT:
            continue
        ancho, _alto, izq = text_metrics(objetivo.layer)
        tt = objetivo.layer.transform
        if objetivo.parent == cl.id:
            # El texto cuelga de esta misma capa (un botón con su letrero
            # centrado): solo cambia el ancho.
            if not cl.anim.get("width"):
                cl.layer.transform.width = max(1.0, ancho * objetivo.scale / 100.0
                                               + 2.0 * cl.hug_pad)
            continue
        s = objetivo.scale / 100.0
        # El renglón más largo, en coordenadas del padre común.
        x0 = tt.cx + (izq - tt.width / 2.0 - objetivo.anchor_x) * s
        x1 = x0 + ancho * s
        t = cl.layer.transform
        nuevo = max(1.0, (x1 - x0) + 2.0 * cl.hug_pad)
        centro = (x0 + x1) / 2.0
        if cl.hug_side == "left":         # barra o adorno a la izquierda del texto
            centro, nuevo = x0 - cl.hug_pad - t.width / 2.0, t.width
        elif cl.hug_side == "right":
            centro, nuevo = x1 + cl.hug_pad + t.width / 2.0, t.width
        delta = centro - t.cx
        for k in cl.anim.get("x", ()):
            k[1] = float(k[1]) + delta
        t.cx = centro
        if not cl.anim.get("width"):
            t.width = nuevo

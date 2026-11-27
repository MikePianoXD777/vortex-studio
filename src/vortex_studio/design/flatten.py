"""Aplanar y absorber: el puente entre la composición y el lienzo de Photo.

El lienzo, la barra contextual y los paneles de Vortex Photo trabajan sobre un
`Document` de capas quietas. Para reusarlos tal cual en el modo Diseño, la
composición se **aplana** en el instante que se está viendo: cada capa queda
como una capa de Photo con su centro, tamaño y giro finales (ya con escala,
punto de anclaje, padres y la entrada que esté corriendo).

Cuando el usuario cambia algo en ese diseño aplanado (arrastra, gira, cambia
un color, pinta), el cambio se **absorbe** de vuelta: se compara cada capa con
cómo estaba recién aplanada y solo lo que cambió se escribe en la composición,
como valor fijo o —si esa propiedad tiene el cronómetro prendido— como
keyframe en ese instante. Es lo que hace After Effects al mover una capa con
la posición animada, y la misma idea de `model/animate.absorb`.
"""

from __future__ import annotations

import math
from dataclasses import fields

from vortex_studio.design import geometry as geo
from vortex_studio.design import presets
from vortex_studio.design.model import (
    ACCESS,
    PROPS,
    Composition,
    CompLayer,
    format_counter,
    is_animated,
    set_base,
    value_at,
    view,
)
from vortex_studio.model import keyframes as kf
from vortex_studio.photo.document import (
    KIND_TEXT,
    Document,
    Layer,
    document_from_dict,
    document_to_dict,
    layer_from_dict,
    layer_to_dict,
)

# Lo que mide en píxeles y por eso crece con la escala de la capa.
SCALED = ("font_size", "letter_spacing", "stroke_width", "corner_radius", "shadow_blur",
          "shadow_dx", "shadow_dy", "outline_width", "glow_radius")
# Lo que el diseño aplanado puede cambiar y se absorbe ruta por ruta.
PLAIN = ("opacity", "line_height", "filter_intensity", "shadow_opacity", "glow_opacity") \
    + tuple(p for p in ACCESS if p.startswith("adj_"))
COLORS = ("color", "fill", "stroke")
_PATH_PROP = {ruta: prop.id for prop in PROPS.values() for ruta in prop.paths}


class FlatDocument(Document):
    """El diseño aplanado, con la composición y el instante de los que salió.

    `copy()` (lo que el lienzo le manda al hilo de dibujo) lleva una copia
    congelada de la composición: el compositor de Diseño pinta esa, no las
    capas aplanadas.
    """
    comp: Composition | None = None
    time: float = 0.0

    def copy(self) -> "FlatDocument":
        base = document_from_dict(document_to_dict(self))
        nuevo = FlatDocument(base.width, base.height, base.background, base.name, base.layers)
        nuevo.comp = self.comp.copy() if self.comp is not None else None
        nuevo.time = self.time
        return nuevo


def flat_layer(comp: Composition, cl: CompLayer, t: float) -> tuple[Layer, float]:
    """La capa como capa quieta de Photo en `t`, y su escala total."""
    v = view(cl, t)
    m = geo.world_matrix(comp, cl, t, v=v)
    s = max(geo.scale_of(m), 1e-6)
    plana = layer_from_dict(layer_to_dict(v.layer))
    tr = plana.transform
    tr.cx, tr.cy = m[4], m[5]
    tr.width, tr.height = v.layer.transform.width * s, v.layer.transform.height * s
    tr.rotation = geo.rotation_of(m)
    if abs(s - 1.0) > 1e-9:
        envoltura = CompLayer(layer=plana)
        for ruta in SCALED:
            set_base(envoltura, ruta, ACCESS[ruta][0](envoltura) * s)
    if v.counter.enabled and plana.kind == KIND_TEXT:
        plana.text = format_counter(v.counter)
    plana.visible = bool(cl.layer.visible and cl.active(t))
    return plana, s


def flatten(comp: Composition, t: float, into: FlatDocument | None = None) -> FlatDocument:
    """El diseño aplanado en `t`. Con `into`, se actualiza ese mismo objeto y
    sus mismas capas (el lienzo y los paneles guardan referencias a ellas)."""
    doc = into if into is not None else FlatDocument()
    doc.width, doc.height = comp.width, comp.height
    doc.background, doc.name = comp.background, comp.name
    doc.comp, doc.time = comp, t
    viejas = {c.id: c for c in doc.layers}
    capas, fotos = [], {}
    for cl in comp.layers:
        plana, s = flat_layer(comp, cl, t)
        actual = viejas.get(cl.id)
        if actual is not None:
            _copy_into(actual, plana)
            plana = actual
        capas.append(plana)
        fotos[cl.id] = (layer_to_dict(plana), s)
    doc.layers[:] = capas
    doc.snap = fotos
    doc.snap_meta = (comp.width, comp.height, comp.background, comp.name)
    return doc


def _copy_into(destino: Layer, origen: Layer) -> None:
    for f in fields(Layer):
        if f.name == "transform":
            for g in fields(type(destino.transform)):
                setattr(destino.transform, g.name, getattr(origen.transform, g.name))
        else:
            setattr(destino, f.name, getattr(origen, f.name))


def _set_path(cl: CompLayer, ruta: str, valor: float, local: float) -> None:
    """Valor fijo, o keyframe si la propiedad de esa ruta está animada."""
    prop = PROPS[_PATH_PROP[ruta]] if ruta in _PATH_PROP else None
    if prop is not None and is_animated(cl, prop.id):
        for r in prop.paths:
            v = valor if r == ruta else value_at(cl, r, local)
            cl.anim[r] = kf.set_key(cl.anim.get(r, []), local, v)
    set_base(cl, ruta, valor)


def _absorb_layer(comp: Composition, cl: CompLayer, antes: dict, s: float, ahora: Layer,
                  t: float) -> None:
    local = cl.local(t)
    letra_base = cl.layer.font_size
    vieja = CompLayer(layer=layer_from_dict(antes))
    nueva = CompLayer(layer=ahora)
    tv, tn = vieja.layer.transform, ahora.transform

    # 1. Lo numérico que no es geometría, ruta por ruta.
    for ruta in PLAIN + SCALED:
        a, b = ACCESS[ruta][0](vieja), ACCESS[ruta][0](nueva)
        if abs(a - b) > 1e-9:
            _set_path(cl, ruta, b / s if ruta in SCALED else b, local)
    for nombre in COLORS:
        a, b = getattr(vieja.layer, nombre), getattr(ahora, nombre)
        if a == b:
            continue
        if isinstance(a, str) and isinstance(b, str) and is_animated(cl, nombre):
            for c in "rgba":
                _set_path(cl, f"{nombre}.{c}", ACCESS[f"{nombre}.{c}"][0](nueva), local)
        else:
            for c in "rgba":
                cl.anim.pop(f"{nombre}.{c}", None)
            setattr(cl.layer, nombre, b)

    # 2. Todo lo demás (texto, fuente, imagen, recorte, máscara, filtro, curva,
    #    efectos, modo de fusión…) pasa tal cual; lo ya resuelto se conserva.
    guardado = {r: ACCESS[r][0](cl) for r in PLAIN + SCALED}
    colores = {n: getattr(cl.layer, n) for n in COLORS}
    copia = layer_from_dict(layer_to_dict(ahora))
    for f in fields(Layer):
        if f.name in ("transform", "id", "opacity", "visible") + COLORS:
            continue
        if f.name == "text" and cl.counter.enabled:
            continue
        setattr(cl.layer, f.name, getattr(copia, f.name))
    for r, v in guardado.items():
        set_base(cl, r, v)
    for n, v in colores.items():
        setattr(cl.layer, n, v)
    cl.layer.transform.flip_h, cl.layer.transform.flip_v = tn.flip_h, tn.flip_v
    if cl.active(t) and antes.get("visible") != ahora.visible:
        cl.layer.visible = ahora.visible

    # 3. Geometría: giro, tamaño y, al final, la posición que deja el centro
    #    donde el usuario lo puso.
    giro = tn.rotation - tv.rotation
    if abs(giro) > 1e-9:
        giro = (giro + 180.0) % 360.0 - 180.0
        _set_path(cl, "rotation", value_at(cl, "rotation", local) + giro, local)
    rw = tn.width / tv.width if tv.width > 1e-9 else 1.0
    rh = tn.height / tv.height if tv.height > 1e-9 else 1.0
    if abs(rw - 1.0) > 1e-9 or abs(rh - 1.0) > 1e-9:
        parejo = abs(rw - rh) < 1e-4 * max(rw, rh)
        letra = (ahora.font_size / vieja.layer.font_size) if vieja.layer.font_size > 0 else 1.0
        if parejo and cl.anim.get("scale") and (cl.kind != KIND_TEXT or abs(letra - rw) < 1e-3):
            # Con la escala animada, estirar de una esquina es un keyframe de escala.
            _set_path(cl, "scale", value_at(cl, "scale", local) * rw, local)
            if cl.kind == KIND_TEXT:
                set_base(cl, "font_size", letra_base)
        else:
            _set_path(cl, "width", tn.width / s, local)
            _set_path(cl, "height", tn.height / s, local)
    movio = abs(tn.cx - tv.cx) > 1e-7 or abs(tn.cy - tv.cy) > 1e-7
    if movio or abs(giro) > 1e-9 or abs(rw - 1.0) > 1e-9 or abs(rh - 1.0) > 1e-9:
        m = geo.world_matrix(comp, cl, t)
        if abs(m[4] - tn.cx) > 1e-7 or abs(m[5] - tn.cy) > 1e-7:
            padre = comp.layer(cl.parent) if cl.parent else None
            hacia_padre = geo.invert(geo.world_matrix(comp, padre, t)) if padre is not None \
                else geo.IDENTITY
            quiero = geo.apply(hacia_padre, tn.cx, tn.cy)
            tengo = geo.apply(hacia_padre, m[4], m[5])
            _set_path(cl, "x", value_at(cl, "x", local) + quiero[0] - tengo[0], local)
            _set_path(cl, "y", value_at(cl, "y", local) + quiero[1] - tengo[1], local)


def absorb(comp: Composition, doc: FlatDocument, t: float) -> bool:
    """Escribe en la composición lo que cambió en el diseño aplanado.

    Devuelve si algo cambió. Después hay que volver a aplanar (o al menos
    refrescar las fotos con `resnap`) para que el siguiente cambio se compare
    contra el estado nuevo.
    """
    cambio = False
    fotos = getattr(doc, "snap", {})
    meta = (doc.width, doc.height, doc.background, doc.name)
    if meta != getattr(doc, "snap_meta", meta):
        comp.width, comp.height = int(doc.width), int(doc.height)
        comp.background, comp.name = doc.background, doc.name
        cambio = True

    presentes = [c.id for c in doc.layers]
    por_id = {c.id: c for c in comp.layers}
    # Capas que se fueron.
    for ident in [i for i in por_id if i not in presentes]:
        for c in comp.layers:
            if c.parent == ident:
                geo.reparent(comp, c, "", t)        # las hijas se quedan donde estaban
        comp.layers.remove(por_id.pop(ident))
        cambio = True
    # Capas nuevas: viven toda la composición.
    for plana in doc.layers:
        if plana.id not in por_id:
            nueva = CompLayer(layer=layer_from_dict(layer_to_dict(plana)), inp=0.0,
                              out=comp.duration)
            comp.layers.append(nueva)
            por_id[plana.id] = nueva
            cambio = True
    # El orden del diseño manda.
    orden = [por_id[i] for i in presentes]
    if [c.id for c in comp.layers] != presentes:
        comp.layers[:] = orden
        cambio = True

    for plana in doc.layers:
        foto = fotos.get(plana.id)
        if foto is None:
            continue
        antes, s = foto
        if layer_to_dict(plana) == antes:
            continue
        _absorb_layer(comp, por_id[plana.id], antes, s, plana, t)
        cambio = True
    return cambio


def resnap(comp: Composition, doc: FlatDocument) -> None:
    """Toma las capas del diseño como el nuevo punto de comparación, sin
    volver a aplanar (a medio arrastre no se le mueve el piso al lienzo)."""
    fotos = getattr(doc, "snap", {})
    nuevas = {}
    for plana in doc.layers:
        cl = comp.layer(plana.id)
        if cl is None:
            continue
        s = fotos.get(plana.id, (None, None))[1]
        if s is None or cl.anim.get("scale") or cl.parent:
            s = max(geo.scale_of(geo.world_matrix(comp, cl, doc.time)), 1e-6)
        nuevas[plana.id] = (layer_to_dict(plana), s)
    doc.snap = nuevas
    doc.snap_meta = (doc.width, doc.height, doc.background, doc.name)


__all__ = ["FlatDocument", "flatten", "absorb", "resnap", "flat_layer", "presets", "math"]

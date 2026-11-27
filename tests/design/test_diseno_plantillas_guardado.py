"""Plantillas (las de fábrica y las propias) y el guardado dentro del .vortex."""

import json

import numpy as np
import pytest
from ayuda_diseno import caja, comp_vacia, pixeles, texto

from vortex_studio.design import io as design_io
from vortex_studio.design import layout, link, templates
from vortex_studio.design import model as dm
from vortex_studio.design.render import CompRenderer
from vortex_studio.model.project import Project
from vortex_studio.model.serialize import (
    load_project,
    project_from_dict,
    project_to_dict,
    save_project,
)
from vortex_studio.photo.document import KIND_IMAGE, KIND_TEXT, Layer, Transform


def test_hay_plantillas_de_todas_las_categorias_pedidas():
    de_fabrica = templates.builtin()
    assert len(de_fabrica) >= 12
    categorias = {c.category for c in de_fabrica}
    assert categorias == set(templates.CATEGORIES)
    nombres = [c.name for c in de_fabrica]
    assert len(set(nombres)) == len(nombres)


@pytest.mark.parametrize("indice", range(len(templates.BUILDERS)))
def test_cada_plantilla_pinta_algo_y_trae_que_editar(indice):
    comp = templates.BUILDERS[indice]()
    assert comp.background is None, "un gráfico va sobre el video: fondo transparente"
    assert comp.category in templates.CATEGORIES
    editables = templates.editable_layers(comp)
    assert editables and any(c.kind == KIND_TEXT for c in editables), comp.name
    r = CompRenderer(link.STORE)
    medio = pixeles(r.thumbnail(comp, 320))
    assert medio[..., 3].max() > 230, comp.name
    assert medio[..., 3].min() == 0, f"{comp.name} tapa todo el cuadro"
    animada = any(c.anim or c.anim_in for c in comp.layers)
    assert animada, f"{comp.name} no se mueve"
    # Al arrancar todavía no ha entrado todo: la entrada se nota.
    inicio = pixeles(r.render(comp, 0.0, 320 / comp.width))
    assert not np.array_equal(inicio, medio)


def test_usar_una_plantilla_da_una_composicion_independiente():
    plantilla = templates.builtin()[0]
    a, b = templates.instantiate(plantilla), templates.instantiate(plantilla, "Mi título")
    assert a.id != b.id != plantilla.id
    assert b.name == "Mi título"
    texto_a = next(c for c in a.layers if c.kind == KIND_TEXT)
    texto_a.layer.text = "Cambiado"
    assert all(c.layer.text != "Cambiado" for c in b.layers)
    assert all(c.layer.text != "Cambiado" for c in templates.builtin()[0].layers)


def test_cambiar_el_texto_de_una_plantilla_reacomoda_su_caja():
    """Un rótulo con caja que abraza al texto: con un nombre más largo, la caja crece."""
    comp = next(c for c in templates.builtin() if any(l.hug for l in c.layers))
    caja_ = next(l for l in comp.layers if l.hug)
    ancho_antes = caja_.layer.transform.width
    abrazado = comp.layer(caja_.hug)
    layout.apply_overrides(comp, {abrazado.id: {"text": abrazado.layer.text + " con un nombre larguísimo"}})
    layout.apply_hug(comp)
    assert caja_.layer.transform.width > ancho_antes + 20


def test_los_cambios_por_clip_no_tocan_la_composicion_publicada():
    comp = comp_vacia()
    t = texto(comp, "Original")
    link.publish(comp)
    resuelta = link.resolved(comp.id, {t.id: {"text": "Otro", "color": "#ff0000", "font_size": 20.0}})
    capa = resuelta.layer(t.id).layer
    assert (capa.text, capa.color, capa.font_size) == ("Otro", "#ff0000", 20.0)
    assert link.get(comp.id).layer(t.id).layer.text == "Original"
    assert t.layer.text == "Original"


def test_exportar_como_plantilla_y_volver_a_leerla(tmp_path):
    comp = comp_vacia()
    comp.name = "Mi rótulo"
    cl = texto(comp, "Suscríbete")
    dm.toggle_stopwatch(cl, "scale", 0.0)
    dm.set_value(cl, "scale", 130.0, 1.0)
    ruta = design_io.save_template(comp, "Rótulo de Mike", folder=tmp_path)
    assert ruta.suffix == design_io.TEMPLATE_EXT and ruta.exists()
    leida = design_io.load_template(ruta)
    assert leida.name == "Rótulo de Mike"
    assert leida.id != comp.id, "la plantilla no es la composición del proyecto"
    assert leida.layers[0].anim == cl.anim
    assert [c.name for _r, c in design_io.user_templates(tmp_path)] == ["Rótulo de Mike"]
    assert design_io.delete_template(ruta) and design_io.user_templates(tmp_path) == []


def test_dos_plantillas_con_el_mismo_nombre_no_se_pisan(tmp_path):
    comp = comp_vacia()
    caja(comp)
    a = design_io.save_template(comp, "Igual", folder=tmp_path)
    b = design_io.save_template(comp, "Igual", folder=tmp_path)
    assert a != b and len(design_io.user_templates(tmp_path)) == 2


def test_la_carpeta_de_plantillas_esta_en_la_configuracion(tmp_path, monkeypatch):
    monkeypatch.setenv("VORTEX_CONFIG_DIR", str(tmp_path))
    carpeta = design_io.templates_dir()
    assert carpeta.parent == tmp_path and carpeta.is_dir()
    comp = comp_vacia()
    caja(comp)
    assert design_io.save_template(comp, "En su lugar").parent == carpeta


def test_un_archivo_de_plantilla_roto_se_ignora(tmp_path):
    (tmp_path / ("rota" + design_io.TEMPLATE_EXT)).write_text("{esto no es json", encoding="utf-8")
    (tmp_path / ("vacia" + design_io.TEMPLATE_EXT)).write_text("[]", encoding="utf-8")
    assert design_io.load_template(tmp_path / ("rota" + design_io.TEMPLATE_EXT)) is None
    assert design_io.user_templates(tmp_path) == []


def test_la_plantilla_lleva_sus_imagenes(tmp_path):
    """Una plantilla con un logo se puede usar en otra sesión: la imagen va dentro."""
    comp = comp_vacia()
    logo = np.zeros((20, 30, 4), np.uint8)
    logo[..., 1], logo[..., 3] = 255, 255
    ident = link.STORE.put(logo)
    comp.add(Layer(kind=KIND_IMAGE, asset=ident, name="Logo", transform=Transform(160, 90, 30, 20)))
    ruta = design_io.save_template(comp, "Con logo", folder=tmp_path)
    link.STORE.collect(link.STORE.ids() - {ident})      # como si fuera otra sesión
    assert not link.STORE.has(ident)
    leida = design_io.load_template(ruta)
    capa = leida.layers[0].layer
    assert link.STORE.has(capa.asset)
    img = pixeles(CompRenderer(link.STORE).render(leida, 0.0))
    assert tuple(img[90, 160]) == (0, 255, 0, 255)


# --- dentro del .vortex ------------------------------------------------------------

def proyecto_con_comps():
    p = Project()
    comp = comp_vacia(duracion=6.0)
    comp.name = "Título de apertura"
    cl = texto(comp, "Vortexine")
    c2 = caja(comp)
    dm.toggle_stopwatch(c2, "position", 0.0)
    dm.set_value(c2, "position", (10.0, 20.0), 2.0)
    cl.anim_in, cl.anim_unit = "Subir", "char"
    otra = comp_vacia()
    otra.name = "Otra"
    p.comps = [comp, otra]
    return p


def test_ida_y_vuelta_por_diccionario():
    p = proyecto_con_comps()
    datos = json.loads(json.dumps(project_to_dict(p)))      # como queda en disco
    q = project_from_dict(datos)
    assert [dm.comp_to_dict(c) for c in q.comps] == [dm.comp_to_dict(c) for c in p.comps]
    assert q.comp_by_id(p.comps[0].id).name == "Título de apertura"
    assert q.comp_by_id("no existe") is None and q.comp_by_id("") is None


def test_ida_y_vuelta_por_archivo_con_imagenes(tmp_path):
    p = proyecto_con_comps()
    foto = (np.random.default_rng(3).random((24, 32, 4)) * 255).astype(np.uint8)
    foto[..., 3] = 255
    ident = link.STORE.put(foto)
    p.comps[0].add(Layer(kind=KIND_IMAGE, asset=ident, name="Foto", transform=Transform(100, 60, 32, 24)))
    ruta = save_project(p, tmp_path / "p.vortex")
    link.STORE.collect(link.STORE.ids() - {ident})
    q = load_project(ruta)
    capa = q.comps[0].layers[-1].layer
    assert capa.asset == ident and link.STORE.has(ident)
    assert np.array_equal(link.STORE.get(ident), foto), "la imagen vuelve idéntica"
    assert link.get(q.comps[0].id) is not None, "al abrir, las composiciones quedan publicadas"


def test_un_proyecto_sin_composiciones_no_guarda_nada_de_diseno():
    datos = project_to_dict(Project())
    assert not datos.get("diseno", {}).get("comps")


def test_los_proyectos_viejos_abren_sin_composiciones():
    viejo = {
        "formato": 1,
        "name": "de antes",
        "sequences": [{"name": "S", "fps": 30.0, "width": 1920, "height": 1080,
                       "tracks": [{"name": "V1", "kind": "video", "clips": []}], "markers": []}],
    }
    p = project_from_dict(viejo)
    assert p.comps == []
    actual = project_to_dict(Project())
    actual.pop("diseno", None)
    assert project_from_dict(actual).comps == []


def test_la_seccion_de_diseno_danada_no_impide_abrir_el_proyecto():
    datos = project_to_dict(proyecto_con_comps())
    for roto in ("texto", 7, {"comps": "x"}, {"comps": [None, 3, {"layers": "no"}]}, None):
        datos["diseno"] = roto
        p = project_from_dict(json.loads(json.dumps(datos)))
        assert len(p.active.tracks) > 0
        assert all(hasattr(c, "layers") for c in p.comps)


def test_el_formato_del_proyecto_no_cambio():
    """Las composiciones van en una llave nueva: una versión anterior del
    programa abre el proyecto igual (y solo no ve los gráficos)."""
    from vortex_studio.model.serialize import FORMAT_VERSION

    assert project_to_dict(proyecto_con_comps())["formato"] == FORMAT_VERSION == 6


def test_empaquetar_solo_lleva_las_imagenes_que_se_usan():
    usada = link.STORE.put(np.full((4, 4, 4), 200, np.uint8))
    link.STORE.put(np.full((4, 4, 4), 100, np.uint8))
    comp = comp_vacia()
    comp.add(Layer(kind=KIND_IMAGE, asset=usada, transform=Transform(10, 10, 4, 4)))
    paquete = design_io.pack([comp])
    assert set(paquete["recursos"]) == {usada}
    assert [c.id for c in design_io.unpack(json.loads(json.dumps(paquete)), publish=False)] == [comp.id]

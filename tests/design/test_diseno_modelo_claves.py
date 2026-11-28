"""El modelo de una composición: capas con tiempo, propiedades y keyframes."""

import pytest
from ayuda_diseno import caja, comp_vacia, texto

from vortex_studio.design import geometry as geo
from vortex_studio.design import model as dm
from vortex_studio.model import keyframes as kf


def test_la_capa_nueva_dura_toda_la_composicion():
    comp = comp_vacia(duracion=6.0)
    cl = caja(comp)
    assert (cl.inp, cl.out) == (0.0, 6.0)
    assert comp.layer(cl.id) is cl
    assert comp.layers[-1] is cl, "la capa nueva queda encima"


def test_activa_solo_entre_su_entrada_y_su_salida():
    comp = comp_vacia()
    cl = caja(comp)
    cl.inp, cl.out = 1.0, 2.0
    assert not cl.active(0.99)
    assert cl.active(1.0)
    assert cl.active(1.99)
    assert not cl.active(2.0)


def test_el_cuadro_y_el_ajuste_al_cuadro():
    comp = comp_vacia(fps=25.0)
    assert comp.frame == pytest.approx(0.04)
    assert comp.snap(0.05) == pytest.approx(0.04)
    assert comp.snap(0.07) == pytest.approx(0.08)


def test_sin_cronometro_el_valor_es_fijo():
    comp = comp_vacia()
    cl = caja(comp)
    dm.set_value(cl, "opacity", 40.0, 1.0)
    assert not dm.is_animated(cl, "opacity")
    assert dm.prop_value(cl, "opacity", 0.0) == dm.prop_value(cl, "opacity", 3.0) == (40.0,)


def test_el_cronometro_pone_el_primer_keyframe_y_los_cambios_son_keyframes():
    comp = comp_vacia()
    cl = caja(comp, cx=50.0)
    assert dm.toggle_stopwatch(cl, "position", 0.0) is True
    assert dm.key_times(cl, "position") == [0.0]
    dm.set_value(cl, "position", (250.0, 90.0), 2.0)
    assert dm.key_times(cl, "position") == [0.0, 2.0]
    x_medio = dm.prop_value(cl, "position", 1.0)[0]
    assert 50.0 < x_medio < 250.0
    assert dm.prop_value(cl, "position", 5.0) == (250.0, 90.0), "después del último se queda"


def test_la_interpolacion_por_omision_es_suave():
    comp = comp_vacia()
    cl = caja(comp, cx=0.0)
    dm.toggle_stopwatch(cl, "position", 0.0)
    dm.set_value(cl, "position", (100.0, 90.0), 1.0)
    # Suave: arranca despacio, así que al 25 % del tiempo va a menos del 25 % del camino.
    assert dm.prop_value(cl, "position", 0.25)[0] < 25.0
    assert dm.prop_value(cl, "position", 0.5)[0] == pytest.approx(50.0, abs=0.5)
    dm.set_interp(cl, "position", 0.0, kf.LINEAR)
    assert dm.prop_value(cl, "position", 0.25)[0] == pytest.approx(25.0, abs=0.01)
    assert dm.interp_at(cl, "position", 0.0) == kf.LINEAR


def test_keyframe_fijo_no_interpola():
    comp = comp_vacia()
    cl = caja(comp)
    dm.toggle_stopwatch(cl, "rotation", 0.0)
    dm.set_value(cl, "rotation", 90.0, 1.0)
    dm.set_interp(cl, "rotation", 0.0, kf.HOLD)
    assert dm.prop_value(cl, "rotation", 0.99) == (0.0,)
    assert dm.prop_value(cl, "rotation", 1.0) == (90.0,)


def test_apagar_el_cronometro_deja_el_valor_que_se_ve():
    comp = comp_vacia()
    cl = caja(comp)
    dm.toggle_stopwatch(cl, "scale", 0.0)
    dm.set_value(cl, "scale", 200.0, 2.0)
    visto = dm.prop_value(cl, "scale", 1.0)
    assert dm.toggle_stopwatch(cl, "scale", 1.0) is False
    assert not dm.is_animated(cl, "scale")
    assert dm.prop_value(cl, "scale", 0.0) == pytest.approx(visto)


def test_mover_y_quitar_keyframes():
    comp = comp_vacia()
    cl = caja(comp)
    dm.toggle_stopwatch(cl, "opacity", 0.0)
    dm.set_value(cl, "opacity", 0.0, 1.0)
    dm.move_key(cl, "opacity", 1.0, 2.5)
    assert dm.key_times(cl, "opacity") == [0.0, 2.5]
    assert dm.has_key(cl, "opacity", 2.5) and not dm.has_key(cl, "opacity", 1.0)
    dm.remove_key(cl, "opacity", 2.5)
    assert dm.key_times(cl, "opacity") == [0.0]
    dm.remove_key(cl, "opacity", 0.0)
    assert not dm.is_animated(cl, "opacity")


def test_cada_propiedad_lleva_sus_propios_keyframes():
    comp = comp_vacia()
    cl = caja(comp)
    dm.toggle_stopwatch(cl, "position", 0.0)
    dm.toggle_stopwatch(cl, "opacity", 1.0)
    assert dm.key_times(cl, "position") == [0.0]
    assert dm.key_times(cl, "opacity") == [1.0]
    assert dm.key_times(cl) == [0.0, 1.0]


def test_el_color_se_anima_por_canal():
    comp = comp_vacia()
    cl = caja(comp, color="#000000")
    dm.toggle_stopwatch(cl, "fill", 0.0)
    dm.set_value(cl, "fill", (255.0, 0.0, 0.0, 255.0), 1.0)
    r, g, b, a = dm.prop_value(cl, "fill", 0.5)
    assert 100 < r < 160 and g == 0 and b == 0 and a == 255
    assert dm.view(cl, 1.0).layer.fill.lower().endswith("ff0000")


def test_las_propiedades_dependen_del_tipo_de_capa():
    comp = comp_vacia()
    t, c = texto(comp), caja(comp)
    de_texto = {p.id for p in dm.props_for(t, True)}
    de_caja = {p.id for p in dm.props_for(c, True)}
    assert "font_size" in de_texto and "font_size" not in de_caja
    assert "corner_radius" in de_caja and "corner_radius" not in de_texto
    assert {"position", "scale", "rotation", "opacity"} <= de_texto & de_caja
    assert len(dm.props_for(c)) < len(dm.props_for(c, True)), "plegado solo muestra las básicas"


def test_el_tiempo_de_los_keyframes_es_el_de_la_capa():
    """Al correr la barra, los keyframes se van con ella."""
    comp = comp_vacia()
    cl = caja(comp, cx=0.0)
    dm.toggle_stopwatch(cl, "position", 0.0)
    dm.set_value(cl, "position", (100.0, 90.0), 1.0)
    cl.inp, cl.out, cl.offset = cl.inp + 2.0, cl.out + 2.0, cl.offset + 2.0
    assert dm.view(cl, 2.0).layer.transform.cx == pytest.approx(0.0)
    assert dm.view(cl, 3.0).layer.transform.cx == pytest.approx(100.0)


def test_la_vista_no_toca_la_capa():
    comp = comp_vacia()
    cl = caja(comp, cx=10.0)
    dm.toggle_stopwatch(cl, "position", 0.0)
    dm.set_value(cl, "position", (200.0, 90.0), 1.0)
    antes = dm.clayer_to_dict(cl)
    dm.view(cl, 0.5)
    assert dm.clayer_to_dict(cl) == antes


def test_emparentar_no_mueve_la_capa_y_el_padre_la_arrastra():
    comp = comp_vacia()
    padre, hija = caja(comp, cx=100.0, cy=90.0), caja(comp, cx=200.0, cy=90.0, color="#00ff00")
    antes = geo.apply(geo.world_matrix(comp, hija, 0.0), 0.0, 0.0)
    assert geo.reparent(comp, hija, padre.id, 0.0)
    assert hija.parent == padre.id
    assert geo.apply(geo.world_matrix(comp, hija, 0.0), 0.0, 0.0) == pytest.approx(antes, abs=1e-6)
    padre.layer.transform.cx += 50.0
    movida = geo.apply(geo.world_matrix(comp, hija, 0.0), 0.0, 0.0)
    assert movida[0] == pytest.approx(antes[0] + 50.0, abs=1e-6)


def test_no_se_puede_emparentar_en_circulo():
    comp = comp_vacia()
    a, b = caja(comp), caja(comp)
    assert geo.reparent(comp, b, a.id, 0.0)
    assert not geo.reparent(comp, a, b.id, 0.0)
    assert a.parent == ""


def test_soltar_del_padre_conserva_el_lugar():
    comp = comp_vacia()
    padre, hija = caja(comp, cx=100.0), caja(comp, cx=220.0)
    padre.layer.transform.rotation = 30.0
    geo.reparent(comp, hija, padre.id, 0.0)
    antes = geo.apply(geo.world_matrix(comp, hija, 0.0), 0.0, 0.0)
    geo.reparent(comp, hija, "", 0.0)
    assert geo.apply(geo.world_matrix(comp, hija, 0.0), 0.0, 0.0) == pytest.approx(antes, abs=1e-5)


def test_ida_y_vuelta_del_diccionario():
    comp = comp_vacia(duracion=7.0, fps=24.0)
    comp.motion_blur = True
    t = texto(comp, "Cuenta 1500")
    c = caja(comp)
    dm.toggle_stopwatch(c, "position", 0.5)
    dm.set_value(c, "position", (10.0, 20.0), 1.5)
    dm.set_interp(c, "position", 0.5, kf.BEZIER, [0.2, 0.0, 0.1, 1.0])
    t.anim_in, t.anim_unit, t.parent = "Subir", "char", c.id
    copia = dm.comp_from_dict(dm.comp_to_dict(comp))
    assert dm.comp_to_dict(copia) == dm.comp_to_dict(comp)
    assert copia.id == comp.id and copia.layers[1].anim == c.anim


def test_copia_con_identidad_nueva_conserva_los_padres():
    comp = comp_vacia()
    padre, hija = caja(comp), caja(comp)
    geo.reparent(comp, hija, padre.id, 0.0)
    copia = comp.copy(new_identity=True)
    assert copia.id != comp.id
    # Las capas conservan su id: los cambios por clip (que van por id de capa)
    # siguen valiendo en una copia de la plantilla.
    assert [c.id for c in copia.layers] == [c.id for c in comp.layers]
    assert copia.layers[1].parent == copia.layers[0].id
    copia.layers[0].layer.fill = "#123456"
    assert comp.layers[0].layer.fill != "#123456", "la copia no comparte nada con la original"


def test_datos_rotos_no_tumban_la_carga():
    comp = dm.comp_from_dict({"name": "Rota", "width": "x", "layers": [{"layer": None}, 7, {}]})
    assert comp.name == "Rota"
    assert comp.width > 0 and comp.duration > 0

"""Animaciones de un clic, el escalonado por letra y los contadores."""

import pytest
from ayuda_diseno import caja, comp_vacia, texto

from vortex_studio.design import model as dm
from vortex_studio.design import presets
from vortex_studio.design.render import CompRenderer, text_units
from vortex_studio.photo.assets import AssetStore


def test_todas_las_entradas_terminan_en_reposo():
    """Al acabar la entrada, la capa está exactamente como se diseñó."""
    for nombre, preset in presets.PRESETS.items():
        fin = preset.fn(1.0)
        assert fin.dx == pytest.approx(0.0, abs=1e-6), nombre
        assert fin.dy == pytest.approx(0.0, abs=1e-6), nombre
        assert fin.scale == pytest.approx(1.0, abs=1e-3), nombre
        assert fin.rotation == pytest.approx(0.0, abs=1e-6), nombre
        assert fin.opacity == pytest.approx(1.0, abs=1e-6), nombre
        assert fin.blur == pytest.approx(0.0, abs=1e-6), nombre
        assert fin.reveal == pytest.approx(1.0, abs=1e-6), nombre


def test_las_entradas_empiezan_escondidas_o_fuera_de_lugar():
    for nombre, preset in presets.PRESETS.items():
        inicio = preset.fn(0.0)
        assert inicio != presets.NEUTRAL, nombre


def test_la_entrada_dura_lo_que_dice_y_luego_no_estorba():
    comp = comp_vacia()
    cl = caja(comp)
    cl.inp = 1.0
    presets.apply_in(cl, "Subir", time=0.5)
    assert presets.layer_offset(cl, 1.0).opacity == pytest.approx(0.0, abs=1e-6)
    medio = presets.layer_offset(cl, 1.25)
    assert 0.0 < medio.opacity <= 1.0 and medio.dy > 0.0
    assert presets.layer_offset(cl, 1.5) == presets.NEUTRAL
    assert presets.layer_offset(cl, 3.0) == presets.NEUTRAL
    assert presets.animated_now(cl, 1.2) and not presets.animated_now(cl, 2.0)


def test_la_salida_va_al_reves_y_al_final():
    comp = comp_vacia(duracion=4.0)
    cl = caja(comp)
    presets.apply_out(cl, "Aparecer", time=0.5)
    assert presets.layer_offset(cl, 3.0) == presets.NEUTRAL
    assert presets.layer_offset(cl, 3.5).opacity == pytest.approx(1.0, abs=1e-6)
    assert presets.layer_offset(cl, 3.9).opacity < 0.2


def test_quitar_la_entrada():
    comp = comp_vacia()
    cl = caja(comp)
    presets.apply_in(cl, "Zoom")
    presets.apply_in(cl, "")
    assert cl.anim_in == ""
    assert presets.layer_offset(cl, 0.0) == presets.NEUTRAL


def test_escribirse_es_solo_de_texto_y_no_sirve_de_salida():
    comp = comp_vacia()
    cl = caja(comp)
    presets.apply_out(cl, "Escribirse")
    assert cl.anim_out == ""
    assert presets.PRESETS["Escribirse"].text_only


def test_el_escalonado_va_en_orden_y_todas_terminan():
    n = 8
    a_media = [presets.stagger(0.5, i, n) for i in range(n)]
    assert a_media == sorted(a_media, reverse=True), "las primeras van más adelantadas"
    assert a_media[0] == 1.0 and a_media[-1] == 0.0
    assert all(presets.stagger(1.0, i, n) == 1.0 for i in range(n))
    assert all(presets.stagger(0.0, i, n) == 0.0 for i in range(n))


def test_por_letra_cada_una_va_a_su_tiempo():
    comp = comp_vacia()
    cl = texto(comp, "Hola")
    presets.apply_in(cl, "Subir", "char", time=1.0)
    assert presets.unit_mode(cl, 0.5) == "char"
    offs = presets.unit_offsets(cl, 0.5, 4, comp.height)
    opacidades = [o.opacity for o in offs]
    assert opacidades == sorted(opacidades, reverse=True)
    assert opacidades[0] > opacidades[-1]
    # Pasada la entrada ya no hay que partir el texto: se dibuja de una pieza.
    assert presets.unit_mode(cl, 2.0) == ""


def test_el_texto_se_parte_en_letras_palabras_y_renglones():
    comp = comp_vacia()
    cl = texto(comp, "Hola mundo\nadiós")
    capa = cl.layer
    capa.transform.height = capa.font_size * 1.2 * 2
    letras = text_units(capa, "char")
    palabras = text_units(capa, "word")
    renglones = text_units(capa, "line")
    assert len(letras) == len("Holamundoadiós"), "los espacios no son unidades"
    assert len(palabras) == 3
    assert len(renglones) == 2


def test_la_duracion_escalonada_crece_con_el_texto():
    comp = comp_vacia(duracion=10.0)
    corto, largo = texto(comp, "Hola"), texto(comp, "Un texto bastante más largo que el otro")
    presets.apply_in(corto, "Subir", "char")
    presets.apply_in(largo, "Subir", "char")
    assert largo.anim_in_time > corto.anim_in_time


def test_el_escalonado_se_ve_distinto_a_la_capa_entera():
    """A media entrada por letra, las últimas todavía no aparecen."""
    import numpy as np
    from ayuda_diseno import pixeles

    comp = comp_vacia()
    cl = texto(comp, "ABCDEFGH", letra=40.0)
    presets.apply_in(cl, "Aparecer", "char", time=1.0)
    r = CompRenderer(AssetStore())
    a_media = pixeles(r.render(comp, 0.5))[..., 3].astype(float)
    final = pixeles(r.render(comp, 2.0))[..., 3].astype(float)
    mitad = a_media.shape[1] // 2
    izq = a_media[:, :mitad].sum() / max(1.0, final[:, :mitad].sum())
    der = a_media[:, mitad:].sum() / max(1.0, final[:, mitad:].sum())
    assert izq > der + 0.3, (izq, der)
    assert np.count_nonzero(final) > 0


def test_el_numero_se_lee_del_texto():
    assert presets.parse_number("1500")[0] == 1500.0
    valor, decimales, antes, despues = presets.parse_number("$ 12.5 mil")
    assert (valor, decimales, antes.strip(), despues.strip()) == (12.5, 1, "$", "mil")
    assert presets.parse_number("sin número") is None


def test_el_contador_cuenta_hasta_el_numero_escrito():
    comp = comp_vacia()
    cl = texto(comp, "1500 suscriptores")
    assert presets.apply_counter(cl)
    assert cl.counter.enabled
    inicio = dm.format_counter(dm.view(cl, 0.0).counter)
    final = dm.format_counter(dm.view(cl, 3.9).counter)
    assert inicio.startswith("0")
    assert final.replace(",", "").startswith("1500")
    assert final.endswith("suscriptores")
    medio = dm.value_at(cl, "counter", 0.6)
    assert 0.0 < medio < 1500.0
    assert dm.value_at(cl, "counter", 0.3) > 750.0, "arranca rápido y frena al llegar"


def test_el_contador_sin_numero_cuenta_hasta_cien_y_no_va_sobre_formas():
    comp = comp_vacia()
    cl = texto(comp, "Hola")
    assert presets.apply_counter(cl)
    assert dm.value_at(cl, "counter", 3.9) == 100.0
    assert not presets.apply_counter(caja(comp))


def test_quitar_el_contador_deja_el_texto_final():
    comp = comp_vacia()
    cl = texto(comp, "250 %")
    presets.apply_counter(cl)
    presets.remove_counter(cl)
    assert not cl.counter.enabled
    assert cl.layer.text.replace(" ", "") == "250%"
    assert not dm.is_animated(cl, "counter")


def test_formato_del_contador():
    c = dm.Counter(enabled=True, value=1234567.0, decimals=0, prefix="$", suffix=" MXN", thousands=True)
    assert dm.format_counter(c) == "$1,234,567 MXN"
    assert dm.format_counter(c, 12.34) == "$12 MXN"
    c.decimals, c.thousands = 1, False
    assert dm.format_counter(c, 1234.56) == "$1234.6 MXN"


def test_el_animador_de_texto_solo_va_en_texto():
    comp = comp_vacia()
    assert not presets.apply_animator(caja(comp))
    cl = texto(comp, "Hola")
    assert presets.apply_animator(cl, "char", 1.0, dy=60.0, opacity=0.0)
    assert cl.animator.enabled and cl.animator.dy == 60.0
    assert dm.is_animated(cl, "ta_progress")
    # El compositor trabaja con la vista del instante: ahí el avance va a medias.
    vista = dm.view(cl, 0.3)
    assert presets.unit_mode(vista, 0.3) == "char"
    assert presets.unit_mode(dm.view(cl, 2.0), 2.0) == "", "terminado, ya no parte el texto"
    offs = presets.unit_offsets(vista, 0.3, 4, comp.height)
    assert offs[0].opacity > offs[-1].opacity


def test_convertir_la_entrada_en_keyframes_se_ve_igual():
    comp = comp_vacia()
    cl = caja(comp, cx=160.0)
    cl.inp = 0.5
    presets.apply_in(cl, "Deslizar desde la izquierda", time=0.6)
    presets.apply_out(cl, "Aparecer", time=0.4)
    r = CompRenderer(AssetStore())
    from ayuda_diseno import centro_de_masa, pixeles
    antes = [centro_de_masa(pixeles(r.render(comp, t))) for t in (0.6, 0.8, 1.1, 2.0)]
    assert presets.bake(comp, cl)
    assert cl.anim_in == "" and cl.anim_out == ""
    assert dm.is_animated(cl, "position") and dm.is_animated(cl, "opacity")
    r2 = CompRenderer(AssetStore())
    despues = [centro_de_masa(pixeles(r2.render(comp, t))) for t in (0.6, 0.8, 1.1, 2.0)]
    for a, d in zip(antes, despues):
        assert d == pytest.approx(a, abs=3.0)


def test_convertir_sin_animacion_no_hace_nada():
    comp = comp_vacia()
    assert not presets.bake(comp, caja(comp))

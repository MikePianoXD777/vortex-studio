"""El compositor: lo que sale pintado en un cuadro, y sus cachés."""

import numpy as np
import pytest
from ayuda_diseno import AZUL, ROJO, VERDE, caja, centro_de_masa, comp_vacia, pixeles, texto

from vortex_studio.design import geometry as geo
from vortex_studio.design import model as dm
from vortex_studio.design import presets
from vortex_studio.design.render import CompRenderer
from vortex_studio.photo.assets import AssetStore


@pytest.fixture
def r():
    return CompRenderer(AssetStore())


def test_sin_fondo_el_cuadro_es_transparente(r):
    comp = comp_vacia()
    caja(comp, cx=160, cy=90, ancho=80, alto=40)
    img = pixeles(r.render(comp, 0.0))
    assert img.shape == (180, 320, 4)
    assert tuple(img[90, 160]) == (255, 0, 0, 255)
    assert img[10, 10, 3] == 0, "fuera de la caja no hay nada"
    assert img[90, 119, 3] == 0 and img[90, 121, 3] == 255, "la orilla cae donde debe"


def test_con_fondo_se_pinta_todo(r):
    comp = comp_vacia(background="#000080")
    img = pixeles(r.render(comp, 0.0))
    assert tuple(img[5, 5]) == (0, 0, 128, 255)


def test_la_capa_de_arriba_tapa_a_la_de_abajo(r):
    comp = comp_vacia()
    caja(comp, color=ROJO)
    caja(comp, color=VERDE, ancho=40, alto=20)
    img = pixeles(r.render(comp, 0.0))
    assert tuple(img[90, 160][:3]) == (0, 255, 0)
    assert tuple(img[75, 125][:3]) == (255, 0, 0)


def test_fuera_de_su_barra_la_capa_no_sale(r):
    comp = comp_vacia()
    cl = caja(comp)
    cl.inp, cl.out = 1.0, 2.0
    assert pixeles(r.render(comp, 0.5))[..., 3].max() == 0
    assert pixeles(r.render(comp, 1.5))[90, 160, 3] == 255
    assert pixeles(r.render(comp, 2.5))[..., 3].max() == 0


def test_capa_oculta_y_solo(r):
    comp = comp_vacia()
    a, b = caja(comp, cx=80, color=ROJO), caja(comp, cx=240, color=AZUL)
    a.layer.visible = False
    img = pixeles(r.render(comp, 0.0))
    assert img[90, 80, 3] == 0 and img[90, 240, 3] == 255
    a.layer.visible, a.solo = True, True
    img = pixeles(r.render(comp, 0.0))
    assert img[90, 80, 3] == 255 and img[90, 240, 3] == 0, "con una en solo, las demás no salen"


def test_la_posicion_animada_mueve_los_pixeles(r):
    comp = comp_vacia()
    cl = caja(comp, cx=60.0, ancho=40, alto=40)
    dm.toggle_stopwatch(cl, "position", 0.0)
    dm.set_value(cl, "position", (260.0, 90.0), 2.0)
    xs = [centro_de_masa(pixeles(r.render(comp, t)))[0] for t in (0.0, 1.0, 2.0, 3.0)]
    assert xs[0] == pytest.approx(60.0, abs=0.6)
    assert xs[1] == pytest.approx(160.0, abs=1.5)
    assert xs[2] == pytest.approx(260.0, abs=0.6)
    assert xs[3] == pytest.approx(260.0, abs=0.6)


def test_el_movimiento_es_subpixel(r):
    """Medio píxel de corrimiento se nota: si se redondeara, lo lento iría a saltos."""
    comp = comp_vacia()
    cl = caja(comp, cx=100.0, ancho=40, alto=40)
    a = centro_de_masa(pixeles(r.render(comp, 0.0)))[0]
    cl.layer.transform.cx = 100.5
    b = centro_de_masa(pixeles(r.render(comp, 0.0)))[0]
    assert b - a == pytest.approx(0.5, abs=0.1)


def test_escala_opacidad_y_giro(r):
    comp = comp_vacia()
    cl = caja(comp, ancho=40, alto=20)
    base = np.count_nonzero(pixeles(r.render(comp, 0.0))[..., 3])
    cl.scale = 200.0
    doble = np.count_nonzero(pixeles(r.render(comp, 0.0))[..., 3] > 127)
    assert doble == pytest.approx(base * 4, rel=0.05)
    cl.scale = 100.0
    cl.layer.opacity = 0.5
    assert pixeles(r.render(comp, 0.0))[90, 160, 3] == pytest.approx(128, abs=2)
    cl.layer.opacity = 1.0
    cl.layer.transform.rotation = 90.0
    img = pixeles(r.render(comp, 0.0))
    assert img[90 - 15, 160, 3] == 255 and img[90, 160 - 15, 3] == 0, "girada queda de pie"


def test_el_punto_de_anclaje_es_el_centro_del_giro(r):
    comp = comp_vacia()
    cl = caja(comp, cx=160, cy=90, ancho=60, alto=20)
    antes = centro_de_masa(pixeles(r.render(comp, 0.0)))
    geo.set_anchor(cl, -30.0, 0.0, 0.0)          # la orilla izquierda
    assert centro_de_masa(pixeles(r.render(comp, 0.0))) == pytest.approx(antes, abs=0.6), \
        "mover el ancla no mueve la capa"
    cl.layer.transform.rotation = 90.0
    cx, cy = centro_de_masa(pixeles(r.render(comp, 0.0)))
    assert cx == pytest.approx(130.0, abs=1.0) and cy == pytest.approx(120.0, abs=1.0)


def test_la_hija_sigue_al_padre_al_pintar(r):
    comp = comp_vacia()
    padre = caja(comp, cx=100, cy=90, ancho=20, alto=20, color=ROJO)
    hija = caja(comp, cx=200, cy=90, ancho=20, alto=20, color=AZUL)
    geo.reparent(comp, hija, padre.id, 0.0)
    padre.layer.visible = False
    antes = centro_de_masa(pixeles(r.render(comp, 0.0)))
    padre.layer.transform.cy += 40.0
    despues = centro_de_masa(pixeles(r.render(comp, 0.0)))
    assert despues[0] == pytest.approx(antes[0], abs=0.6)
    assert despues[1] == pytest.approx(antes[1] + 40.0, abs=0.6)


def test_el_texto_se_pinta_con_su_color(r):
    comp = comp_vacia()
    texto(comp, "HOLA", color="#00ff00", letra=48)
    img = pixeles(r.render(comp, 0.0))
    solidos = img[img[..., 3] == 255]
    assert len(solidos) > 200
    assert tuple(solidos[0][:3]) == (0, 255, 0)


def test_la_escala_de_la_vista_previa_da_el_mismo_dibujo_mas_chico(r):
    comp = comp_vacia(ancho=640, alto=360)
    caja(comp, cx=320, cy=180, ancho=200, alto=100)
    completa = pixeles(r.render(comp, 0.0, 1.0))
    mitad = pixeles(r.render(comp, 0.0, 0.5))
    assert mitad.shape == (180, 320, 4)
    assert centro_de_masa(mitad)[0] * 2 == pytest.approx(centro_de_masa(completa)[0], abs=1.0)
    assert np.count_nonzero(mitad[..., 3]) * 4 == pytest.approx(np.count_nonzero(completa[..., 3]), rel=0.05)


def test_el_contenido_de_una_capa_se_dibuja_una_sola_vez(r):
    """Mover, girar o desvanecer una capa no la vuelve a dibujar: sale del caché."""
    comp = comp_vacia()
    cl = texto(comp, "Caché", letra=40)
    dm.toggle_stopwatch(cl, "position", 0.0)
    dm.set_value(cl, "position", (200.0, 120.0), 2.0)
    dm.toggle_stopwatch(cl, "opacity", 0.0)
    dm.set_value(cl, "opacity", 20.0, 2.0)
    r.render(comp, 0.0)
    hechas = r.builds
    for i in range(1, 20):
        r.render(comp, i * 0.1)
    assert r.builds == hechas, "el texto se redibujó al moverse"
    assert r.hits >= 19


def test_cambiar_el_contenido_si_lo_redibuja(r):
    comp = comp_vacia()
    cl = texto(comp, "Uno", letra=40)
    a = pixeles(r.render(comp, 0.0)).copy()
    cl.layer.text = "Otro texto"
    b = pixeles(r.render(comp, 0.0))
    assert not np.array_equal(a, b)


def test_el_mismo_cuadro_dos_veces_sale_del_cache_de_cuadros(r):
    comp = comp_vacia()
    caja(comp)
    r.render(comp, 1.0)
    antes = r.frame_hits
    r.render(comp, 1.0)
    assert r.frame_hits == antes + 1


def test_el_desenfoque_de_movimiento_alarga_lo_que_se_mueve(r):
    comp = comp_vacia()
    cl = caja(comp, cx=40.0, ancho=20, alto=20)
    dm.toggle_stopwatch(cl, "position", 0.0)
    dm.set_value(cl, "position", (280.0, 90.0), 0.5)
    dm.set_interp(cl, "position", 0.0, "Lineal")
    nitido = pixeles(r.render(comp, 0.25))
    comp.motion_blur = True
    borroso = pixeles(CompRenderer(AssetStore()).render(comp, 0.25))
    ancho_n = np.count_nonzero(nitido[90, :, 3])
    ancho_b = np.count_nonzero(borroso[90, :, 3])
    assert ancho_b > ancho_n + 4, (ancho_n, ancho_b)
    assert borroso[90, :, 3].max() < 255, "la estela es translúcida"
    # Lo quieto no se toca.
    quieto = pixeles(CompRenderer(AssetStore()).render(comp, 2.0))
    assert np.count_nonzero(quieto[90, :, 3]) == pytest.approx(20, abs=1)


def test_la_entrada_de_un_clic_se_ve_en_los_pixeles(r):
    comp = comp_vacia()
    cl = caja(comp)
    presets.apply_in(cl, "Aparecer", time=1.0)
    alfas = [int(pixeles(r.render(comp, t))[90, 160, 3]) for t in (0.0, 0.5, 1.0, 2.0)]
    assert alfas[0] == 0 and 0 < alfas[1] < 255 and alfas[2] == alfas[3] == 255


def test_escribirse_revela_de_izquierda_a_derecha(r):
    comp = comp_vacia()
    cl = texto(comp, "ABCDEFGH", letra=40)
    presets.apply_in(cl, "Escribirse", "char", time=1.0)
    final = pixeles(r.render(comp, 2.0))[..., 3]
    medio = pixeles(r.render(comp, 0.5))[..., 3]
    mitad = final.shape[1] // 2
    assert medio[:, :mitad].sum() > 0.8 * final[:, :mitad].sum()
    assert medio[:, mitad + 20:].sum() < 0.2 * final[:, mitad + 20:].sum()
    assert pixeles(r.render(comp, 0.0))[..., 3].max() == 0


def test_congelado_y_sin_congelar_pintan_igual(r):
    comp = comp_vacia()
    cl = texto(comp, "Igual", letra=40)
    presets.apply_in(cl, "Pop", time=0.8)
    caja(comp, cx=60, color=AZUL)
    a = pixeles(r.render(comp, 0.4)).copy()
    b = pixeles(CompRenderer(AssetStore()).render(comp.copy(), 0.4, frozen=True))
    assert np.array_equal(a, b)


def test_miniatura_a_media_vida(r):
    comp = comp_vacia(ancho=640, alto=360)
    cl = caja(comp, cx=320, cy=180, ancho=300, alto=200)
    presets.apply_in(cl, "Aparecer", time=1.0)
    mini = pixeles(r.thumbnail(comp, 160))
    assert mini.shape[1] == 160
    assert mini[mini.shape[0] // 2, 80, 3] == 255, "la miniatura no sale a media entrada"

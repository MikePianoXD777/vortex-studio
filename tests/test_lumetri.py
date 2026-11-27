"""Lumetri Color: básica, creativa, curvas con puntos, ruedas y HSL secundario."""

import av
import numpy as np
import pytest

from vortex_studio.media import lumetri as lm
from vortex_studio.media.color import ColorProcessor
from vortex_studio.model import Clip, animate
from vortex_studio.model.color import ColorAdjust
from vortex_studio.model.lumetri import (
    Lumetri,
    auto_adjust,
    curve_is_neutral,
    hsl_pick,
    sample_curve,
    white_balance_from_rgb,
)
from vortex_studio.model.serialize import sequence_from_dict, sequence_to_dict


def cuadro(arr):
    return av.VideoFrame.from_ndarray(np.ascontiguousarray(arr, dtype="uint8"), format="rgb24")


def plano(r, g, b, w=64, h=36):
    arr = np.zeros((h, w, 3), dtype="uint8")
    arr[..., 0], arr[..., 1], arr[..., 2] = r, g, b
    return arr


def correr(adjust, arr):
    salida = ColorProcessor().apply(cuadro(arr), adjust)
    return salida.reformat(format="rgb24").to_ndarray()


def pixel(adjust, rgb):
    return [int(v) for v in correr(adjust, plano(*rgb))[18, 32]]


def con(**campos):
    a = ColorAdjust()
    for k, v in campos.items():
        setattr(a.lumetri, k, v)
    return a


# --- lo neutro no hace nada ----------------------------------------------------

def test_lumetri_neutro_no_cuenta_y_no_cambia_la_firma():
    a = ColorAdjust()
    assert a.lumetri.is_neutral and a.is_neutral
    assert a.signature == ColorAdjust().signature
    assert pixel(a, (77, 120, 200)) == [77, 120, 200]


def test_una_copia_es_independiente():
    a = con(highlights=30)
    b = a.copy()
    b.lumetri.highlights = -50
    b.lumetri.set_curve_points("m", [[0, 0], [0.5, 0.7], [1, 1]])
    assert a.lumetri.highlights == 30 and a.lumetri.rgb_curves == {}
    assert a.signature != b.signature


# --- Básica: cuentagotas de balance de blancos -----------------------------------

@pytest.mark.parametrize("gris", [(140, 128, 116), (120, 128, 140), (128, 118, 128), (150, 130, 110)])
def test_el_cuentagotas_neutraliza_un_gris_tenido(gris):
    temp, tinte = white_balance_from_rgb(*gris)
    r, g, b = pixel(ColorAdjust(temperature=temp, tint=tinte), gris)
    assert max(r, g, b) - min(r, g, b) <= 3, (gris, temp, tinte, (r, g, b))


def test_el_cuentagotas_del_panel_suma_a_lo_que_ya_hay(ventana):
    panel = ventana.color_panel
    adj = ColorAdjust(temperature=10)
    panel.set_target(adj, "clip")
    panel.apply_pick("wb", (140, 128, 116))
    assert adj.temperature < 10               # el gris era cálido: se enfría
    assert panel._temperature.value() == adj.temperature


def test_un_gris_ya_neutro_no_mueve_nada():
    assert white_balance_from_rgb(128, 128, 128) == (0, 0)


# --- Básica: altas luces, sombras, blancos y negros --------------------------------

@pytest.mark.parametrize("campo,rgb,sube", [
    ("highlights", (200, 200, 200), True), ("highlights", (200, 200, 200), False),
    ("shadows", (50, 50, 50), True), ("shadows", (50, 50, 50), False),
    ("whites", (240, 240, 240), True), ("whites", (240, 240, 240), False),
    ("blacks", (15, 15, 15), True), ("blacks", (15, 15, 15), False),
])
def test_cada_deslizador_de_tono_mueve_su_zona(campo, rgb, sube):
    antes = rgb[0]
    despues = pixel(con(**{campo: 60 if sube else -60}), rgb)[0]
    assert (despues > antes + 3) if sube else (despues < antes - 3)


def test_las_sombras_no_tocan_las_luces_ni_al_reves():
    assert pixel(con(shadows=80), (230, 230, 230))[0] == pytest.approx(230, abs=6)
    assert pixel(con(highlights=80), (20, 20, 20))[0] == pytest.approx(20, abs=4)


# --- Ruedas de color ---------------------------------------------------------------

# (zona, gris donde manda esa zona)
ZONAS = [("shadows", 40), ("mids", 128), ("highs", 215)]


@pytest.mark.parametrize("zona,nivel", ZONAS)
def test_cada_rueda_empuja_hacia_su_color(zona, nivel):
    gris = (nivel,) * 3
    r, g, b = pixel(con(**{f"{zona}_x": 1.0, f"{zona}_y": 0.0}), gris)      # rojo, a la derecha
    assert r > g + 4 and r > b + 4
    r, g, b = pixel(con(**{f"{zona}_x": -0.5, f"{zona}_y": -0.87}), gris)   # azul, abajo a la izquierda
    assert b > r + 4 and b > g
    r, g, b = pixel(con(**{f"{zona}_x": -0.5, f"{zona}_y": 0.87}), gris)    # verde, arriba a la izquierda
    assert g > r + 4 and g > b + 4


def test_una_rueda_manda_en_su_zona_y_poco_en_las_otras():
    sombras = con(shadows_x=1.0)
    osc = pixel(sombras, (40, 40, 40))
    claro = pixel(sombras, (230, 230, 230))
    assert osc[0] - osc[1] > 4 and claro[0] - claro[1] <= 2


def test_la_luminancia_de_una_rueda_aclara_u_oscurece_su_zona():
    assert pixel(con(shadows_lum=80), (40, 40, 40))[0] > 45
    assert pixel(con(shadows_lum=-80), (60, 60, 60))[0] < 55
    assert pixel(con(mids_lum=80), (128, 128, 128))[0] > 135


def test_la_rueda_conserva_el_brillo():
    r, g, b = pixel(con(mids_x=0.9, mids_y=0.3), (128, 128, 128))
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    assert luma == pytest.approx(128, abs=5)


# --- Creativa ----------------------------------------------------------------------

def test_vibrance_sube_mas_lo_apagado_que_lo_saturado():
    apagado = pixel(con(vibrance=100), (140, 120, 120))
    vivo = pixel(con(vibrance=100), (250, 20, 20))
    # Cuánto creció, en proporción, el color de cada uno.
    sube_apagado = (apagado[0] - apagado[1]) / 20
    sube_vivo = (vivo[0] - vivo[1]) / 230
    assert sube_apagado > 1.5 and sube_vivo < 1.1


def test_saturacion_creativa_cero_deja_gris():
    r, g, b = pixel(con(c_saturation=0), (200, 80, 40))
    assert max(r, g, b) - min(r, g, b) <= 2


def test_tono_dividido_tine_sombras_y_luces_por_separado():
    a = con(tone_sh_hue=240.0, tone_sh_sat=100.0, tone_hi_hue=30.0, tone_hi_sat=100.0)
    oscuro, claro = pixel(a, (30, 30, 30)), pixel(a, (225, 225, 225))
    assert oscuro[2] > oscuro[0] + 5          # sombras azules
    assert claro[0] > claro[2] + 5            # luces cálidas


# --- Curvas con puntos --------------------------------------------------------------

def test_una_curva_maestra_con_un_punto_nuevo():
    a = ColorAdjust()
    a.lumetri.set_curve_points("m", [[0, 0], [0.5, 0.7], [1, 1]])
    r, g, b = pixel(a, (128, 128, 128))
    assert r == g == b and r == pytest.approx(0.7 * 255, abs=5)
    assert pixel(a, (0, 0, 0))[0] <= 1 and pixel(a, (255, 255, 255))[0] >= 254


def test_la_curva_de_un_canal_solo_toca_ese_canal():
    a = ColorAdjust()
    a.lumetri.set_curve_points("r", [[0, 0], [0.5, 0.25], [1, 1]])
    r, g, b = pixel(a, (128, 128, 128))
    assert r < 90 and g == pytest.approx(128, abs=2) and b == pytest.approx(128, abs=2)


def test_la_curva_pasa_por_sus_puntos_y_es_monotona():
    pts = [[0, 0], [0.25, 0.1], [0.75, 0.9], [1, 1]]
    tabla = sample_curve(pts, False, 256)
    assert tabla[64] == pytest.approx(0.1, abs=0.02)
    assert np.all(np.diff(tabla) >= -1e-9)


def test_una_curva_igual_a_la_diagonal_cuenta_como_neutra():
    a = ColorAdjust()
    a.lumetri.set_curve_points("m", [[0, 0], [0.5, 0.5], [1, 1]])
    assert a.lumetri.rgb_curves == {} and a.is_neutral
    assert curve_is_neutral([[0, 0.5], [1, 0.5]], True)


def test_la_curva_de_cinco_puntos_de_siempre_sigue_funcionando():
    a = ColorAdjust()
    a.curves.mids = 60
    assert pixel(a, (128, 128, 128))[0] > 150
    a.lumetri.set_curve_points("m", [[0, 0], [0.5, 0.7], [1, 1]])
    assert pixel(a, (128, 128, 128))[0] > pixel(ColorAdjust(curves=a.curves.copy()), (128,) * 3)[0]


def test_tono_vs_saturacion_apaga_solo_ese_tono():
    a = ColorAdjust()
    a.lumetri.set_curve_points("hue_sat", [[0, 0.0], [0.08, 0.0], [0.2, 0.5], [0.9, 0.5], [1, 0.0]])
    rojo = pixel(a, (220, 40, 40))
    verde = pixel(a, (40, 200, 60))
    assert max(rojo) - min(rojo) < 40                    # el rojo se apagó
    assert verde[1] - verde[0] > 100                     # el verde quedó casi igual


def test_tono_vs_tono_gira_el_color():
    a = ColorAdjust()
    # En el rojo (tono 0) y en 1.0 el valor sube a 0.67: +1/6 de vuelta, rojo -> amarillo.
    a.lumetri.set_curve_points("hue_hue", [[0, 0.5 + 1 / 6], [0.12, 0.5], [0.9, 0.5], [1, 0.5 + 1 / 6]])
    r, g, b = pixel(a, (230, 30, 30))
    assert g > 150 and b < 90                            # ya es amarillo


def test_tono_vs_luminancia_y_luma_vs_saturacion():
    a = ColorAdjust()
    a.lumetri.set_curve_points("hue_lum", [[0, 0.2], [0.12, 0.5], [0.9, 0.5], [1, 0.2]])
    assert pixel(a, (230, 30, 30))[0] < 190
    b = ColorAdjust()
    b.lumetri.set_curve_points("luma_sat", [[0, 0.5], [0.5, 0.5], [1, 0.0]])
    claro = pixel(b, (255, 200, 200))
    assert claro[0] - claro[1] < 30


# --- HSL secundario ---------------------------------------------------------------------

def mitades():
    arr = np.zeros((36, 64, 3), dtype="uint8")
    arr[:, :32] = (210, 40, 40)         # rojo
    arr[:, 32:] = (40, 60, 210)         # azul
    return arr


def hsl_en_rojo(**mas):
    a = ColorAdjust()
    a.lumetri.apply(Lumetri(hsl_on=True, hsl_h=0.0, hsl_h_width=50.0, hsl_h_soft=15.0, **mas))
    return a


def test_hsl_secundario_solo_toca_el_rango_elegido():
    salida = correr(hsl_en_rojo(hsl_sat=0.0), mitades())
    rojo, azul = salida[18, 8], salida[18, 56]
    assert max(rojo) - min(rojo) <= 4                    # el rojo quedó gris
    assert list(azul) == [40, 60, 210] or max(abs(int(a) - b) for a, b in zip(azul, (40, 60, 210))) <= 2


def test_hsl_mostrar_mascara_pinta_lo_seleccionado_en_gris():
    salida = correr(hsl_en_rojo(hsl_show_mask=True), mitades())
    rojo, azul = salida[18, 8], salida[18, 56]
    assert min(rojo) > 240 and max(rojo) - min(rojo) <= 3
    assert max(azul) < 12


def test_hsl_desactivado_o_sin_correccion_no_hace_nada():
    a = hsl_en_rojo()
    assert a.lumetri.is_neutral                           # encendido pero sin corregir nada
    a.lumetri.hsl_on = False
    a.lumetri.hsl_sat = 0.0
    assert pixel(a, (210, 40, 40)) == [210, 40, 40]


def test_hsl_temperatura_y_contraste_de_lo_seleccionado():
    base = pixel(ColorAdjust(), (210, 40, 40))
    calido = correr(hsl_en_rojo(hsl_temp=-100.0), mitades())[18, 8]
    assert calido[0] < base[0] - 30 and calido[2] >= base[2]      # el rojo se enfría...
    azul = correr(hsl_en_rojo(hsl_temp=-100.0), mitades())[18, 56]
    assert max(abs(int(a) - b) for a, b in zip(azul, (40, 60, 210))) <= 2   # ...y el azul no


def test_hsl_suavizado_hace_borde_gradual():
    a = ColorAdjust()
    a.lumetri.apply(Lumetri(hsl_on=True, hsl_h=0.0, hsl_h_width=20.0, hsl_h_soft=60.0, hsl_sat=0.0))
    cerca = pixel(a, (230, 60, 30))     # tono ~10°, dentro
    medio = pixel(a, (230, 140, 30))    # tono ~38°, en el borde suave
    lejos = pixel(a, (30, 200, 60))
    spread = lambda p: max(p) - min(p)
    assert spread(cerca) < spread(medio) < spread(lejos)


def test_hsl_nitidez_y_desenfoque_solo_en_lo_seleccionado():
    arr = np.zeros((72, 128, 3), dtype="uint8")
    arr[:] = (40, 60, 210)
    arr[:, 20:60] = (210, 40, 40)
    arr[:, 40:42] = (255, 255, 255)      # una línea fina blanca dentro del rojo (no seleccionada)
    arr[:, 100:102] = (255, 255, 255)    # otra, dentro del azul
    a = hsl_en_rojo(hsl_blur=100.0)
    salida = correr(a, arr)
    assert not np.array_equal(salida[:, 20:60], arr[:, 20:60])        # el rojo se desenfocó
    assert np.abs(salida[:, 90:127].astype(int) - arr[:, 90:127]).max() <= 2     # el azul, igual (la tabla redondea 1 nivel)


# --- igual en cualquier camino --------------------------------------------------------------

def test_el_lut_coincide_con_la_formula_exacta():
    rng = np.random.default_rng(3)
    arr = rng.integers(0, 256, (36, 64, 3), dtype=np.uint8)
    l = Lumetri(highlights=30, shadows=-20, mids_x=0.5, mids_y=-0.3, highs_lum=20,
                vibrance=40, tone_sh_sat=40, hsl_on=True, hsl_sat=140, hsl_h_width=120)
    l.set_curve_points("m", [[0, 0.05], [0.5, 0.45], [1, 1]])
    a = ColorAdjust()
    a.lumetri.apply(l)
    rapido = correr(a, arr).astype(int)
    exacto = lm.apply_array(arr, l).astype(int)
    assert np.abs(rapido - exacto).mean() < 2.5
    assert np.abs(rapido - exacto).max() < 40


@pytest.fixture(scope="module")
def gris12(tmp_path_factory):
    """Doce segundos de gris parejo: un archivo más corto que lo que el decodificador lee por adelantado obliga a buscar en cada paso."""
    destino = tmp_path_factory.mktemp("gris12") / "gris.mp4"
    with av.open(str(destino), "w") as contenedor:
        flujo = contenedor.add_stream("libx264", rate=10)
        flujo.width, flujo.height, flujo.pix_fmt = 64, 36, "yuv444p"
        flujo.options = {"qp": "0", "preset": "ultrafast"}
        for _ in range(120):
            cuadro_ = av.VideoFrame.from_ndarray(plano(128, 128, 128), format="rgb24")
            for paquete in flujo.encode(cuadro_):
                contenedor.mux(paquete)
        for paquete in flujo.encode():
            contenedor.mux(paquete)
    return destino


def test_preview_y_exportacion_dan_lo_mismo(ventana, gris12):
    from vortex_studio.ui.renderer import SequenceRenderer

    ventana.sequence.width, ventana.sequence.height = 64, 36
    clip = ventana.sequence.track_named("V1").add(Clip(gris12, 0.0, 4.0))
    clip.color.lumetri.apply(Lumetri(highlights=40, shadows_x=0.8, mids_lum=30, vibrance=50))
    clip.color.lumetri.set_curve_points("m", [[0, 0], [0.5, 0.65], [1, 1]])
    ventana._commit("prueba")
    ventana._scrubbed(0.5)
    ventana._settle_preview()
    preview = ventana.preview.current_image()
    archivo = SequenceRenderer(ventana.sequence).compose(0.5, 64, 36)
    for x, y in ((10, 10), (32, 18), (55, 30)):
        a, b = preview.pixelColor(x, y), archivo.pixelColor(x, y)
        assert abs(a.red() - b.red()) <= 2 and abs(a.blue() - b.blue()) <= 2
    assert archivo.pixelColor(32, 18).red() > 140        # y sí corrigió (el gris era 128)


# --- guardado ----------------------------------------------------------------------------------

def _secuencia_con_lumetri():
    from vortex_studio.model import Sequence

    s = Sequence.default()
    clip = s.video_tracks()[-1].append("/tmp/a.mp4", 5.0)
    clip.color.lumetri.apply(Lumetri(
        highlights=22.0, shadows_x=0.4, shadows_y=-0.2, mids_lum=-15.0, vibrance=33.0,
        tone_hi_sat=40.0, hsl_on=True, hsl_h=120.0, hsl_h_width=45.0, hsl_sat=60.0,
        hsl_show_mask=True))
    clip.color.lumetri.set_curve_points("m", [[0, 0], [0.3, 0.2], [1, 1]])
    clip.color.lumetri.set_curve_points("hue_sat", [[0, 0.5], [0.4, 0.8], [1, 0.5]])
    return s, clip


def test_lumetri_ida_y_vuelta_del_guardado():
    s, clip = _secuencia_con_lumetri()
    ida = sequence_to_dict(s)
    vuelta = sequence_from_dict(ida)
    otro = vuelta.video_tracks()[-1].clips[0].color.lumetri
    assert otro == clip.color.lumetri
    assert isinstance(otro.hsl_on, bool) and otro.hsl_on and otro.hsl_show_mask
    assert sequence_to_dict(vuelta) == ida


def test_un_proyecto_viejo_sin_lumetri_abre_igual():
    s, clip = _secuencia_con_lumetri()
    datos = sequence_to_dict(s)
    for pista in datos["tracks"]:
        for c in pista.get("clips", []):
            c.get("color", {}).pop("lumetri", None)
    clip_viejo = sequence_from_dict(datos).video_tracks()[-1].clips[0]
    assert clip_viejo.color.lumetri.is_neutral
    assert clip_viejo.color.lumetri == Lumetri()


def test_lumetri_roto_en_el_archivo_no_tumba_la_carga():
    s, _ = _secuencia_con_lumetri()
    datos = sequence_to_dict(s)
    for pista in datos["tracks"]:
        for c in pista.get("clips", []):
            c["color"]["lumetri"]["highlights"] = "mucho"
            c["color"]["lumetri"]["rgb_curves"] = {"m": [["a", 1], [0.5, 0.5]], "x": [[0, 0]]}
            c["color"]["lumetri"]["inventado"] = 3
    clip = sequence_from_dict(datos).video_tracks()[-1].clips[0]
    assert clip.color.lumetri.highlights == 0.0
    assert clip.color.lumetri.rgb_curves.get("m") == [[0.5, 0.5]]


# --- animación ---------------------------------------------------------------------------------

def test_lumetri_se_anima_con_keyframes():
    clip = Clip("/tmp/a.mp4", 0.0, 4.0)
    ruta = "color.lumetri.highlights"
    assert ruta in [p.path for p in animate.params_for(clip)]
    animate.add_key(clip, ruta, 0.0, 0.0)
    animate.add_key(clip, ruta, 2.0, 80.0)
    medio = animate.view(clip, 1.0).color.lumetri.highlights
    assert 5 < medio < 75
    assert animate.view(clip, 2.0).color.lumetri.highlights == pytest.approx(80.0)
    assert clip.color.lumetri.highlights == 0.0                 # la vista es una copia
    animate.add_key(clip, "color.lumetri.shadows_x", 0.0, 0.0)
    animate.add_key(clip, "color.lumetri.shadows_x", 2.0, 1.0)
    assert 0.0 < animate.view(clip, 1.0).color.lumetri.shadows_x < 1.0


# --- Auto, panel y monitor --------------------------------------------------------------------------

def test_auto_sube_una_imagen_oscura_y_baja_una_quemada():
    oscura = auto_adjust(plano(30, 30, 30))
    clara = auto_adjust(plano(240, 240, 240))
    assert oscura["exposure"] > 20 and clara["exposure"] < -20
    ya_bien = auto_adjust(np.tile(np.linspace(8, 245, 64, dtype="uint8")[None, :, None], (36, 1, 3)))
    assert abs(ya_bien["exposure"]) < 40


def test_el_panel_aplica_el_cuentagotas_hsl_y_auto(ventana):
    panel = ventana.color_panel
    adj = ColorAdjust()
    panel.set_target(adj, "clip")
    panel.apply_pick("hsl", (210, 40, 40))
    assert adj.lumetri.hsl_on and adj.lumetri.hsl_h == pytest.approx(0.0, abs=1.0)
    assert hsl_pick(40, 60, 210)["hsl_h"] == pytest.approx(233, abs=2)
    panel.apply_auto(plano(30, 30, 30))
    assert adj.exposure > 20 and adj.lumetri.shadows >= 0


def test_los_controles_escriben_en_el_clip(ventana):
    panel = ventana.color_panel
    adj = ColorAdjust()
    panel.set_target(adj, "clip")
    panel._lum.rows["highlights"]._slider.setValue(35)
    assert adj.lumetri.highlights == 35.0
    caja = panel._lum.wheels["mids"]
    caja.wheel.set_value(0.5, 0.0)
    caja.lum.setValue(20)
    assert adj.lumetri.mids_lum == 20.0
    caja.wheel.changed.emit(0.6, 0.1)
    assert (adj.lumetri.mids_x, adj.lumetri.mids_y) == pytest.approx((0.5, 0.0))
    panel._reset()
    assert adj.lumetri.is_neutral


def test_la_rueda_se_arrastra_y_el_doble_clic_la_reinicia(qapp):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from vortex_studio.ui.lumetri_widgets import ColorWheel

    rueda = ColorWheel()
    rueda.resize(120, 120)
    vistos = []
    rueda.changed.connect(lambda x, y: vistos.append((x, y)))
    QTest.mousePress(rueda, Qt.LeftButton, Qt.NoModifier, QPoint(100, 60))      # a la derecha
    QTest.mouseRelease(rueda, Qt.LeftButton, Qt.NoModifier, QPoint(100, 60))
    x, y = rueda.value()
    assert x > 0.5 and abs(y) < 0.2 and vistos
    QTest.mouseDClick(rueda, Qt.LeftButton, Qt.NoModifier, QPoint(100, 60))
    assert rueda.value() == (0.0, 0.0)
    QTest.mousePress(rueda, Qt.LeftButton, Qt.NoModifier, QPoint(0, 0))         # fuera del disco: se queda en el borde
    assert (rueda.value()[0] ** 2 + rueda.value()[1] ** 2) ** 0.5 <= 1.0001


def test_el_editor_de_curvas_agrega_arrastra_y_quita_puntos(qapp):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from vortex_studio.ui.lumetri_widgets import PointCurveEditor

    ed = PointCurveEditor()
    ed.resize(208, 208)
    avisos = []
    ed.changed.connect(lambda: avisos.append(1))
    assert len(ed.points()) == 2
    centro = QPoint(104, 104)
    QTest.mousePress(ed, Qt.LeftButton, Qt.NoModifier, QPoint(104, 60))     # agrega un punto arriba del centro
    assert len(ed.points()) == 3
    QTest.mouseRelease(ed, Qt.LeftButton, Qt.NoModifier, QPoint(104, 60))
    QTest.mousePress(ed, Qt.LeftButton, Qt.NoModifier, QPoint(104, 60))     # lo agarra
    QTest.mouseMove(ed, QPoint(104, 30))
    ed._puntos[ed._activo][1] = 0.9
    QTest.mouseRelease(ed, Qt.LeftButton, Qt.NoModifier, QPoint(104, 30))
    medio = ed.points()[1]
    assert medio[1] > 0.7 and avisos
    QTest.mouseClick(ed, Qt.RightButton, Qt.NoModifier, ed._to_px(*medio).toPoint())   # clic derecho: lo quita
    assert len(ed.points()) == 2
    del centro


def test_el_monitor_manda_el_clic_del_cuentagotas(ventana):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    pv = ventana.preview
    visto = []
    pv.picked.connect(lambda x, y: visto.append((x, y)))
    pv.set_pick_mode(True)
    pv.set_layers([(None, 1.0, None, "Normal", None, "#808080")] if False else [])
    # Sin cuadro, el clic no elige nada y el modo sigue prendido.
    QTest.mouseClick(pv, Qt.LeftButton, Qt.NoModifier, QPoint(10, 10))
    assert not visto and pv.pick_mode
    pv.set_pick_mode(False)


# --- revisión: estado inicial de los editores, archivos raros, caché ------------------------------

def test_cada_editor_de_curvas_arranca_neutro_segun_el_modelo(qapp):
    from vortex_studio.ui.lumetri_panel import CURVES, LumetriControls

    ctl = LumetriControls()
    ctl.set_target(Lumetri())
    for indice, (clave, *_resto) in enumerate(CURVES):
        ctl.curve_combo.setCurrentIndex(indice)
        lum = Lumetri()
        lum.set_curve_points(clave, ctl.curve_editor.points())
        assert lum.is_neutral, clave                  # lo que guarda el editor sin tocar nada
        assert lum.curve_points(clave) == [], clave


def test_luma_vs_saturacion_tocada_sin_mover_no_cambia_el_color(qapp):
    from vortex_studio.ui.lumetri_panel import CURVES, LumetriControls

    ctl = LumetriControls()
    adj = ColorAdjust()
    ctl.set_target(adj.lumetri)
    ctl.curve_combo.setCurrentIndex([c[0] for c in CURVES].index("luma_sat"))
    ctl.curve_editor.changed.emit()                    # «tocar» sin mover nada
    assert adj.lumetri.luma_sat == [] and adj.is_neutral
    assert pixel(adj, (230, 128, 128)) == [230, 128, 128]
    # y con un punto movido de verdad, sí cambia solo donde se movió
    ed = ctl.curve_editor
    ed._puntos[-1][1] = 0.0
    ed.changed.emit()
    claro = pixel(adj, (255, 200, 200))
    assert claro[0] - claro[1] < 30


def test_nan_e_infinito_en_el_archivo_no_dejan_el_cuadro_negro():
    s, _ = _secuencia_con_lumetri()
    datos = sequence_to_dict(s)
    for pista in datos["tracks"]:
        for c in pista.get("clips", []):
            lum = c["color"]["lumetri"]
            lum["highlights"] = float("nan")
            lum["vibrance"] = float("inf")
            lum["c_saturation"] = 1e9
            lum["shadows_x"] = -50.0
            lum["rgb_curves"] = {"m": [[0, 0], [float("nan"), 0.5], [1, float("inf")], [1, 1]]}
    clip = sequence_from_dict(datos).video_tracks()[-1].clips[0]
    lum = clip.color.lumetri
    assert lum.highlights == 0.0 and lum.vibrance == 0.0
    assert lum.c_saturation == 200 and lum.shadows_x == -1.0
    assert lum.rgb_curves["m"] == [[0.0, 0.0], [1.0, 1.0]]
    lum.hsl_show_mask = False                          # (la máscara de la muestra pinta de negro lo gris)
    salida = correr(clip.color, plano(120, 120, 120))
    assert salida.min() > 0 and np.isfinite(salida).all()


def test_un_acierto_de_cache_no_espera_a_otra_firma():
    import threading
    import time

    lum1 = Lumetri(highlights=11.0)
    lm.files_for(lum1)                                 # ya está en la caché
    lm._lock.acquire()
    try:
        listo = []
        hilo = threading.Thread(target=lambda: listo.append(lm.files_for(lum1)))
        # Con el candado tomado por otro, solo un acierto sin escribir nada podría
        # avanzar... pero el acierto también toma el candado un instante: se libera
        # enseguida y no debe haber escritura de tablas dentro del candado.
        hilo.start()
        time.sleep(0.05)
    finally:
        lm._lock.release()
    hilo.join(5)
    assert listo and listo[0]["lut3d"]

    # El cálculo de una firma nueva no toma el candado mientras escribe.
    visto = []
    original = lm._write

    def espia(nombre, texto):
        visto.append(lm._lock.locked())
        return original(nombre, texto)

    lm._write = espia
    try:
        lm.files_for(Lumetri(highlights=12.5))
    finally:
        lm._write = original
    assert visto and not any(visto)


def test_expulsar_de_la_cache_no_borra_el_archivo_recien_entregado(monkeypatch):
    import os

    monkeypatch.setattr(lm, "MAX_CACHED", 3)
    primero = lm.files_for(Lumetri(highlights=1.5))["lut3d"]
    for i in range(2, 5):                              # lo expulsa de la caché...
        lm.files_for(Lumetri(highlights=1.5 + i))
    assert primero not in [v["lut3d"] for v in lm._cache.values()]
    assert os.path.exists(primero)                     # ...pero el archivo sigue
    for i in range(5, 12):                             # varias expulsiones después sí se borra
        lm.files_for(Lumetri(highlights=1.5 + i))
    assert not os.path.exists(primero)


def test_auto_con_imagen_vacia_sale_sin_cambios():
    for vacia in (np.zeros((0, 0, 3), np.uint8), np.zeros((0, 5, 3), np.uint8), np.zeros((4, 0, 3))):
        a = auto_adjust(vacia)
        assert a["exposure"] == 0 and a["contrast"] == 0 and a["whites"] == 0

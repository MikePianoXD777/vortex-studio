"""Resolución de reproducción del monitor del programa (Completa, 1/2, 1/4, 1/8)."""

import pytest

from vortex_studio.media.decoder import VideoSource
from vortex_studio.media.frameserver import FrameJob, FrameServer
from vortex_studio.ui import resolucion
from vortex_studio.ui.resolucion import ResolutionBar, load_scales, save_scales, valid_scale


@pytest.fixture(autouse=True)
def _ajustes_limpios():
    """Los ajustes se comparten en la sesión: cada prueba termina en «Completa»."""
    save_scales(1, 1)
    yield
    save_scales(1, 1)


# --- decodificador ---------------------------------------------------------------

def test_el_decodificador_reduce_a_la_escala_pedida(media):
    with VideoSource(media["mudo"]) as fuente:
        completo = fuente.frame_at(1.0)
        assert (completo.width, completo.height) == (320, 180)
        fuente.scale = 2
        mitad = fuente.frame_at(1.0)
        assert (mitad.width, mitad.height) == (160, 90)
        fuente.scale = 4
        cuarto = fuente.frame_at(1.0)
        assert (cuarto.width, cuarto.height) == (80, 44)        # par: yuv420 no admite impares
        fuente.scale = 1
        assert fuente.frame_at(1.0).width == 320                  # volver a completa recolorea el mismo cuadro


def test_la_escala_con_color_y_giro(media):
    from vortex_studio.model.color import ColorAdjust
    with VideoSource(media["mudo"]) as fuente:
        fuente.scale = 2
        cuadro = fuente.frame_at(0.5, ColorAdjust(brightness=0.2))
        assert cuadro.width == 160


def test_escala_demasiado_grande_no_rompe_un_video_chico(media):
    with VideoSource(media["gris"]) as fuente:      # 160x120
        fuente.scale = 8
        cuadro = fuente.frame_at(0.2)
        assert cuadro.width >= 2 and cuadro.height >= 2


def test_el_servidor_distingue_cuadros_por_escala(media):
    servidor = FrameServer()
    try:
        completo = FrameJob.make(1, media["mudo"], 1.0)
        cuarto = FrameJob.make(1, media["mudo"], 1.0, scale=4)
        assert completo.cache_key != cuarto.cache_key
        servidor.wait_for([cuarto])
        servidor.wait_for([completo])
        assert servidor.get(cuarto).width == 80
        assert servidor.get(completo).width == 320
    finally:
        servidor.close()


# --- ajustes -----------------------------------------------------------------------

def test_valores_invalidos_caen_al_omitido():
    assert valid_scale(4) == 4
    assert valid_scale(3) == 1
    assert valid_scale("x") == 1
    assert valid_scale(None, 2) == 2


def test_se_recuerda_en_la_configuracion():
    save_scales(2, 1)
    assert load_scales() == (2, 1)
    from vortex_studio.ui.settings import save_settings
    save_settings({"res_reproduccion": "basura", "res_pausa": 99})
    assert load_scales() == (1, 1)


def test_barra_con_las_cuatro_opciones(qapp):
    barra = ResolutionBar(4, 1)
    assert [barra.play_combo.itemText(i) for i in range(4)] == ["Completa", "1/2", "1/4", "1/8"]
    assert barra.scales() == (4, 1)
    vistas = []
    barra.changed.connect(lambda a, b: vistas.append((a, b)))
    barra.play_combo.setCurrentIndex(3)
    barra.pause_combo.setCurrentIndex(1)
    assert vistas == [(8, 1), (8, 2)]


# --- ventana ------------------------------------------------------------------------

def test_la_ventana_arranca_con_lo_guardado(qapp):
    from vortex_studio.ui import MainWindow
    save_scales(2, 4)
    w = MainWindow()
    try:
        assert (w._res_play, w._res_pause) == (2, 4)
        assert w.res_bar.scales() == (2, 4)
    finally:
        w._dirty = False
        w.close()
        w.deleteLater()


def test_combo_cambia_la_escala_y_la_guarda(ventana):
    ventana.res_bar.play_combo.setCurrentIndex(2)       # 1/4
    assert ventana._res_play == 4
    assert load_scales() == (4, 1)


def test_el_preview_usa_reproduccion_al_correr_y_pausa_al_detener(ventana, media):
    ventana._place_video(media["mudo"])
    ventana.set_preview_resolution(4, 2)
    assert ventana.preview_scale() == 2                  # detenido: la de pausa
    ventana._playing = True
    assert ventana.preview_scale() == 4
    ventana._playing = False

    ventana._seek(1.0)
    ventana._settle_preview_for_test = None
    trabajos = [t for _, t, _ in ventana._jobs_at(1.0) if t is not None]
    assert trabajos and all(t.scale == 2 for t in trabajos)


def test_el_cuadro_del_preview_llega_reducido_y_en_pausa_completo(ventana, media):
    ventana._place_video(media["mudo"])
    ventana._seek(1.0)
    ventana.set_preview_resolution(4, 1)
    ventana._playing = True
    trabajos = [t for _, t, _ in ventana._jobs_at(1.0) if t is not None]
    ventana.frames.wait_for(trabajos)
    ventana._render(1.0)
    assert ventana.preview._frame.width == 80
    ventana._playing = False
    ventana._pause()
    trabajos = [t for _, t, _ in ventana._jobs_at(1.0) if t is not None]
    ventana.frames.wait_for(trabajos)
    ventana._render(1.0)
    assert ventana.preview._frame.width == 320


def test_exportar_un_cuadro_siempre_es_completo(ventana, media):
    ventana._place_video(media["mudo"])
    ventana._seek(1.0)
    ventana.set_preview_resolution(8, 8)
    imagen = ventana.preview.current_image()
    assert imagen is not None
    assert (imagen.width(), imagen.height()) == (ventana.sequence.width, ventana.sequence.height)
    # El cuadro que se compone viene a escala 1 aunque el monitor use 1/8.
    assert ventana.preview._frame.width == 320
    assert ventana._res_override is None


def test_la_exportacion_no_usa_la_escala(ventana, media):
    ventana._place_video(media["mudo"])
    ventana.set_preview_resolution(8, 8)
    capas = ventana._layers_at(1.0, sync=True)
    assert capas and capas[0][0].width == 320


def test_el_modulo_expone_las_opciones():
    assert [t for t, _ in resolucion.RESOLUCIONES] == ["Completa", "1/2", "1/4", "1/8"]


def test_la_escala_tambien_vale_para_secuencias_anidadas(ventana, media):
    from vortex_studio.model.project import NestedClip
    ventana._place_video(media["gris"])
    clip = ventana.sequence.video_tracks()[-1].clips[0]
    ventana.timeline.select(clip)
    anidada = ventana.nest_selection()
    assert isinstance(anidada, NestedClip)
    ventana.set_preview_resolution(2, 2)
    ventana._seek(0.5)
    trabajos = [t for _, t, _ in ventana._jobs_at(0.5) if t is not None]
    assert trabajos and trabajos[0].nested is not None and trabajos[0].scale == 2
    # Se pide por el servidor, que es quien corre `_nested_frame_job` en su hilo.
    ventana.frames.wait_for(trabajos)
    reducido = ventana.frames.get(trabajos[0])
    ventana.set_preview_resolution(1, 1)
    completos = [t for _, t, _ in ventana._jobs_at(0.5) if t is not None]
    ventana.frames.wait_for(completos)
    completo = ventana.frames.get(completos[0])
    assert reducido is not None and completo is not None
    assert reducido.width == completo.width // 2
    ventana.set_preview_resolution(1, 1)

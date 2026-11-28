"""La edición de Premiere desde la ventana: herramientas, J/K/L, Q/W, el
monitor de origen con insertar y sobrescribir, y las dos distribuciones.

Sin ventanas a la vista: el lanzador corre todo en `offscreen`.
"""

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from vortex_studio.ui import shortcuts
from vortex_studio.ui.timeline import (
    TOOL_HAND, TOOL_RAZOR, TOOL_RIPPLE, TOOL_ROLL, TOOL_SELECT, TOOL_SLIDE,
    TOOL_SLIP, TOOL_STRETCH, TOOL_TRACK_FWD, TOOL_ZOOM,
)


def _v1(ventana):
    return ventana.sequence.video_tracks()[-1]


# --- distribución de atajos ------------------------------------------------

def test_la_de_fabrica_es_premiere():
    teclas = {c: t for c, (_, t) in shortcuts.DEFAULTS.items()}
    assert teclas["reproducir.lento"] == "J"
    assert teclas["reproducir.normal"] == "K"
    assert teclas["reproducir.rapido"] == "L"
    assert teclas["editar.recortar_previo"] == "Q"
    assert teclas["editar.recortar_siguiente"] == "W"
    assert teclas["editar.cortar"] == "Ctrl+K"
    assert teclas["herramienta.navaja"] == "C"


@pytest.mark.parametrize("nombre", ["premiere", "clasico"])
def test_ninguna_distribucion_repite_teclas(nombre):
    mapa = shortcuts.layout(nombre)
    usadas = [t.lower() for t in mapa.values() if t]
    repetidas = {t for t in usadas if usadas.count(t) > 1}
    assert not repetidas, repetidas


def test_ninguna_usa_ctrl_alt():
    """Ctrl+Alt es AltGr en el teclado latinoamericano: no se puede usar."""
    for nombre in ("premiere", "clasico"):
        for tecla in shortcuts.layout(nombre).values():
            assert not ("Ctrl" in tecla and "Alt" in tecla), (nombre, tecla)


def test_la_clasica_trae_las_teclas_de_antes():
    mapa = shortcuts.layout("clasico")
    assert mapa["editar.dividir"] == "S"


def test_cambiar_de_distribucion_en_vivo(ventana):
    ventana.apply_shortcuts(shortcuts.layout("clasico"))
    assert ventana._actions["editar.dividir"].shortcut().toString() == "S"
    ventana.apply_shortcuts(shortcuts.layout("premiere"))
    assert ventana._actions["editar.dividir"].shortcut().toString() == "Ctrl+Shift+K"


# --- herramientas -------------------------------------------------------------

@pytest.mark.parametrize("clave,herramienta", [
    ("herramienta.seleccion", TOOL_SELECT),
    ("herramienta.adelante", TOOL_TRACK_FWD),
    ("herramienta.ripple", TOOL_RIPPLE),
    ("herramienta.rolling", TOOL_ROLL),
    ("herramienta.velocidad", TOOL_STRETCH),
    ("herramienta.navaja", TOOL_RAZOR),
    ("herramienta.slip", TOOL_SLIP),
    ("herramienta.slide", TOOL_SLIDE),
    ("herramienta.mano", TOOL_HAND),
    ("herramienta.zoom", TOOL_ZOOM),
])
def test_cada_tecla_pone_su_herramienta(ventana, clave, herramienta):
    if clave not in ventana._actions:
        pytest.skip(f"{clave} no está en el mapa")
    ventana._actions[clave].trigger()
    assert ventana.timeline.tool == herramienta


def _evento(tipo, x, y, mods=Qt.NoModifier, boton=Qt.LeftButton):
    botones = Qt.LeftButton if tipo != QEvent.MouseButtonRelease else Qt.NoButton
    return QMouseEvent(tipo, QPointF(x, y), boton, botones, mods)


def _arrastrar(timeline, x0, x1, y, mods=Qt.NoModifier):
    timeline.mousePressEvent(_evento(QEvent.MouseButtonPress, x0, y, mods))
    timeline.mouseMoveEvent(_evento(QEvent.MouseMove, x1, y, mods, Qt.NoButton))
    timeline.mouseReleaseEvent(_evento(QEvent.MouseButtonRelease, x1, y, mods))


def _y_de(timeline, track):
    from vortex_studio.ui.timeline import TRACK_HEIGHT
    indice = next(i for i, t in enumerate(timeline.sequence.tracks) if t is track)
    return timeline._track_top(indice) + TRACK_HEIGHT / 2


def test_ripple_con_el_mouse_cierra_el_hueco(ventana, media):
    ventana._place_video(media["mudo"])
    ventana._place_video(media["mudo"])
    v1 = _v1(ventana)
    a, b = v1.clips
    tl = ventana.timeline
    tl.tool = TOOL_RIPPLE
    y = _y_de(tl, v1)
    x_fin = tl.x_for(a.end) - 2
    _arrastrar(tl, x_fin, tl.x_for(a.end - 2.0) - 2, y)
    assert a.duration == pytest.approx(4.0, abs=0.1)
    assert b.start == pytest.approx(a.end, abs=1e-6)        # sin hueco
    assert ventana.history.undo_label == "Recorte de rizo"


def test_cuchilla_con_mayus_corta_todas_las_pistas(ventana, media):
    ventana._place_video(media["sonoro"])
    ventana._cut(None, 2.0)
    assert len(_v1(ventana).clips) == 2
    assert len(ventana.sequence.audio_tracks()[0].clips) == 2


# --- J / K / L -------------------------------------------------------------

def test_l_acelera_y_k_detiene(ventana, media):
    ventana._place_video(media["mudo"])
    ventana._seek(0.0)
    ventana.shuttle(1)
    assert ventana._playing and ventana._speed == 1.0
    ventana.shuttle(1)
    assert ventana._speed == 2.0
    ventana.shuttle(1)
    assert ventana._speed == 4.0
    ventana.shuttle(1)
    assert ventana._speed == 4.0                    # el tope
    ventana.shuttle_stop()
    assert not ventana._playing and ventana._speed == 1.0 and ventana._direction == 1


def test_j_va_hacia_atras(ventana, media, qapp):
    ventana._place_video(media["mudo"])
    ventana._seek(4.0)
    ventana.shuttle(-1)
    assert ventana._playing and ventana._direction == -1
    ventana._elapsed.restart()
    ventana._origin = 4.0
    import time
    time.sleep(0.15)
    ventana._tick()
    assert ventana.timeline.playhead < 4.0
    ventana.shuttle_stop()


def test_j_en_el_inicio_se_detiene(ventana, media):
    ventana._place_video(media["mudo"])
    ventana._seek(0.0)
    ventana.shuttle(-1)
    assert not ventana._playing


def test_mayus_l_es_camara_lenta(ventana, media):
    ventana._place_video(media["mudo"])
    ventana.shuttle_slow(1)
    assert ventana._speed == 0.5
    ventana.shuttle_slow(1)
    assert ventana._speed == 0.25
    ventana.shuttle_stop()


def test_el_intervalo_aguanta_la_camara_lenta(ventana):
    ventana._speed = 0.25
    assert ventana._interval() >= 4
    ventana._speed = 1.0


# --- Q / W, elevar, extraer -------------------------------------------------

def test_q_y_w_desde_la_ventana(ventana, media):
    ventana._place_video(media["mudo"])            # 6 s
    ventana._seek(2.0)
    ventana._actions["editar.recortar_previo"].trigger()
    assert ventana.sequence.duration == pytest.approx(4.0, abs=0.05)
    assert ventana.timeline.playhead == pytest.approx(0.0, abs=1e-6)
    ventana.undo()
    assert ventana.sequence.duration == pytest.approx(6.0, abs=0.05)


def test_extraer_lo_marcado(ventana, media):
    ventana._place_video(media["mudo"])
    ventana.timeline.mark_in, ventana.timeline.mark_out = 1.0, 3.0
    ventana.extract()
    assert ventana.sequence.duration == pytest.approx(4.0, abs=0.05)
    assert ventana.history.undo_label == "Extraer"


def test_elevar_deja_el_hueco(ventana, media):
    ventana._place_video(media["mudo"])
    ventana.timeline.mark_in, ventana.timeline.mark_out = 1.0, 3.0
    ventana.lift()
    assert ventana.sequence.duration == pytest.approx(6.0, abs=0.05)
    assert len(_v1(ventana).clips) == 2


def test_las_pistas_de_destino_se_cambian_con_un_clic(ventana):
    tl = ventana.timeline
    pista = ventana.sequence.tracks[0]
    assert pista.target
    centro = tl.target_rect(0).center()
    tl.mousePressEvent(_evento(QEvent.MouseButtonPress, centro.x(), centro.y()))
    tl.mouseReleaseEvent(_evento(QEvent.MouseButtonRelease, centro.x(), centro.y()))
    assert ventana.sequence.tracks[0].target is False
    ventana.undo()
    assert ventana.sequence.tracks[0].target is True


# --- monitor de origen --------------------------------------------------------

def test_abrir_en_origen_lo_muestra_y_lo_activa(ventana, media):
    assert ventana.open_in_source(media["sonoro"])
    assert ventana.source_monitor.isVisible()
    assert ventana._source_active()


def test_i_y_o_van_al_origen_cuando_esta_activo(ventana, media):
    ventana.open_in_source(media["sonoro"])
    ventana.source_monitor.seek(1.0)
    ventana.mark_in()
    ventana.source_monitor.seek(3.0)
    ventana.mark_out()
    assert ventana.source_monitor.selected_range() == pytest.approx((1.0, 3.0), abs=0.05)
    assert ventana.timeline.mark_in is None and ventana.timeline.mark_out is None


def test_el_clic_en_el_timeline_le_quita_el_foco_al_origen(ventana, media):
    ventana.open_in_source(media["sonoro"])
    ventana._focus_changed(None, ventana.timeline)
    assert not ventana._source_active()
    ventana._focus_changed(None, ventana.source_monitor)
    assert ventana._source_active()


def _marcar_origen(ventana, media, a=1.0, b=3.0):
    ventana.open_in_source(media["sonoro"])
    m = ventana.source_monitor
    m.seek(a)
    m.set_in()
    m.seek(b)
    m.set_out()


def test_insertar_desde_el_origen_empuja(ventana, media):
    ventana._place_video(media["mudo"])           # 0-6 en V1
    _marcar_origen(ventana, media)
    ventana._seek(2.0)
    ventana.insert_from_source()
    v1 = _v1(ventana)
    # La salida incluye su cuadro, como en Premiere: entran 2 s y un cuadro.
    assert ventana.sequence.duration == pytest.approx(8.0, abs=0.05)
    assert [c.start for c in v1.clips] == pytest.approx([0.0, 2.0, 4.0], abs=0.05)
    nuevo = v1.clips[1]
    assert nuevo.in_point == pytest.approx(1.0, abs=0.05)
    assert ventana.timeline.playhead == pytest.approx(4.0, abs=0.05)
    # El audio entró enlazado a su video.
    audio = [c for c in ventana.sequence.audio_tracks()[0].clips if c.link == nuevo.link]
    assert nuevo.link and audio
    assert ventana.history.undo_label == "Insertar"


def test_sobrescribir_desde_el_origen_pisa(ventana, media):
    ventana._place_video(media["mudo"])
    _marcar_origen(ventana, media)
    ventana._seek(2.0)
    ventana.overwrite_from_source()
    assert ventana.sequence.duration == pytest.approx(6.0, abs=0.05)
    assert len(_v1(ventana).clips) == 3
    assert ventana.history.undo_label == "Sobrescribir"


def test_sin_destino_de_video_va_solo_el_audio(ventana, media):
    for pista in ventana.sequence.video_tracks():
        pista.target = False
    _marcar_origen(ventana, media)
    ventana._seek(0.0)
    ventana.overwrite_from_source()
    assert ventana.statusBar().currentMessage().startswith("No hay pista de video")


def test_el_origen_da_un_cuadro(ventana, media):
    ventana.open_in_source(media["mudo"])
    ventana.source_monitor.seek(2.0)
    assert ventana.source_monitor.wait_for_frame(10.0)


# --- audio a otra velocidad y hacia atrás --------------------------------------

def _cuadros(muestras, tam=4800):
    import av
    from vortex_studio.ui.audio_player import LAYOUT, RATE
    for i in range(0, len(muestras), tam):
        bloque = np.ascontiguousarray(muestras[i:i + tam])
        cuadro = av.AudioFrame.from_ndarray(bloque.reshape(1, -1), format="s16", layout=LAYOUT)
        cuadro.sample_rate = RATE
        yield cuadro


def _junta(cuadros):
    from vortex_studio.ui.audio_player import BYTES_PER_FRAME
    partes = [np.frombuffer(bytes(c.planes[0])[: c.samples * BYTES_PER_FRAME],
                            dtype=np.int16).reshape(-1, 2) for c in cuadros]
    return np.concatenate(partes)


def _seno(segundos, hz=440):
    from vortex_studio.ui.audio_player import RATE
    t = np.arange(int(RATE * segundos)) / RATE
    seno = (12000 * np.sin(2 * np.pi * hz * t)).astype(np.int16)
    return np.stack([seno, seno], axis=1)


def _pico(muestras):
    from vortex_studio.ui.audio_player import RATE
    espectro = np.abs(np.fft.rfft(muestras[:, 0].astype(np.float64)))
    return np.argmax(espectro) * RATE / len(muestras)


@pytest.mark.parametrize("rate", [2.0, 0.5, 0.25])
def test_atempo_cambia_la_duracion_y_no_el_tono(rate):
    from vortex_studio.ui.audio_player import RATE, _tempo
    salida = _junta(_tempo(_cuadros(_seno(2.0)), rate))
    assert len(salida) == pytest.approx(2.0 * RATE / rate, rel=0.08)
    assert _pico(salida) == pytest.approx(440, abs=10)


def test_hacia_atras_suena_al_reves():
    from vortex_studio.ui import audio_player
    from vortex_studio.ui.audio_player import RATE
    rampa = np.linspace(0, 20000, RATE * 2).astype(np.int16)
    todo = np.stack([rampa, rampa], axis=1)

    class Mezcla:
        def stream(self, desde, hasta):
            return _cuadros(todo[int(desde * RATE):int(hasta * RATE)])

    salida = _junta(audio_player._backwards(Mezcla(), 0.0, 2.0))
    assert len(salida) == pytest.approx(len(todo), abs=2)
    assert salida[0, 0] > 19000 and salida[-1, 0] < 1000      # del final al inicio
    assert np.all(np.diff(salida[:, 0].astype(np.int32)) <= 1)  # sin saltos de trozo


def test_pegar_e_insertar_empuja_lo_de_despues(ventana, media):
    ventana._place_video(media["mudo"])            # 0-6
    v1 = _v1(ventana)
    ventana.timeline.select(v1.clips[0])
    ventana.copy() if hasattr(ventana, "copy") else ventana.copy_selected()
    ventana._seek(2.0)
    ventana.paste_insert()
    assert ventana.sequence.duration == pytest.approx(12.0, abs=0.05)
    assert [c.start for c in v1.clips] == pytest.approx([0.0, 2.0, 8.0], abs=0.05)
    assert ventana.history.undo_label == "Pegar e insertar"
    ventana.undo()
    assert ventana.sequence.duration == pytest.approx(6.0, abs=0.05)


# --- lo que encontró la revisión ---------------------------------------------

def test_l_en_el_origen_acelera_mientras_reproduce(ventana, media):
    ventana.open_in_source(media["sonoro"])
    m = ventana.source_monitor
    m.seek(0.0)
    m.shuttle(1)
    assert m.playing and m._speed == 1.0
    m.shuttle(1)
    assert m._speed == 2.0
    m.shuttle(-1)
    assert m._direction == -1 and m._speed == 1.0
    m.pause()


def test_el_menu_muestra_y_oculta_el_monitor_de_origen(ventana):
    assert not ventana.source_monitor.isVisible()
    ventana.toggle_source_monitor(False)        # lo que manda `triggered`
    assert ventana.source_monitor.isVisible()
    ventana.toggle_source_monitor(False)
    assert not ventana.source_monitor.isVisible()


def test_la_repeticion_conserva_la_velocidad_del_audio(ventana, media):
    ventana._place_video(media["sonoro"])
    if not ventana.audio.available:
        pytest.skip("sin salida de audio")
    ventana._loop = True
    ventana.set_speed(2.0)
    ventana._seek(5.9)
    ventana.toggle_play()
    ventana._origin = 7.0           # como si ya hubiera pasado el final
    ventana._tick()
    assert ventana.timeline.playhead == pytest.approx(0.0, abs=0.05)
    assert ventana.audio._rate == pytest.approx(2.0)
    ventana._pause()
    ventana._loop = False
    ventana.set_speed(1.0)

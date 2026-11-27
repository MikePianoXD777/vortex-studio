"""Controles de efectos (cronómetro, flechas, mini línea de tiempo) y bandas del timeline."""

import math

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from vortex_studio.model import animate, levels
from vortex_studio.model import keyframes as kf
from vortex_studio.model.serialize import sequence_from_dict, sequence_to_dict
from vortex_studio.ui import timeline_bands as bands


# --- preparación -------------------------------------------------------------------

@pytest.fixture
def v(ventana, media):
    """Una ventana con un clip de video elegido y el panel abierto."""
    ventana.effect_controls.show()
    ventana._place_video(media["mudo"])
    clip = ventana.sequence.video_tracks()[-1].clips[0]
    ventana.timeline.select(clip)
    ventana._seek(1.0)
    return ventana, clip


@pytest.fixture
def a(ventana, media):
    """Lo mismo con un clip de audio."""
    ventana.effect_controls.show()
    ventana._place_audio(media["tono"])
    clip = ventana.sequence.audio_tracks()[0].clips[0]
    ventana.timeline.select(clip)
    ventana._seek(1.0)
    return ventana, clip


def tecla_ctrl(ventana):
    return Qt.ControlModifier


def punto_de_banda(ventana, clip, kind, local, valor=None):
    """El pixel de la banda de ese clip en ese instante (y con ese valor, si se da)."""
    tl = ventana.timeline
    pista = ventana.sequence.track_of(clip)
    i = ventana.sequence.tracks.index(pista)
    rect = tl._band_clip_rect(i, clip)
    area = tl._band_area(rect)
    if valor is None:
        valor = levels.value_at(clip, kind, local)
    return QPoint(round(rect.left() + local * tl.pixels_per_second),
                  round(bands.value_to_y(kind, valor, area)))


def arrastrar(tl, desde, hasta, mods=Qt.NoModifier):
    QTest.mousePress(tl, Qt.LeftButton, mods, desde)
    QTest.mouseMove(tl, hasta)
    QTest.mouseRelease(tl, Qt.LeftButton, mods, hasta)


# --- el panel: qué muestra ------------------------------------------------------------

def test_muestra_movimiento_opacidad_y_efectos(v):
    w, clip = v
    clip.color.exposure = 40
    w._seek(1.0)
    dock = w.effect_controls
    assert dock.clip is clip
    assert {"transform.x", "transform.scale", "transform.rotation", "anchor_x",
            "transform.opacity", "blend"} <= set(dock._rows)
    assert "color.exposure" in dock._rows, "los efectos que tiene el clip no salen"
    assert "gain" not in dock._rows, "el volumen es de los clips de audio"
    assert dock.value_of("transform.scale") == pytest.approx(100.0)


def test_un_clip_de_audio_muestra_su_volumen_en_db(a):
    w, clip = a
    dock = w.effect_controls
    assert "gain" in dock._rows and "transform.x" not in dock._rows
    clip.gain = 0.5
    w._seek(1.0)
    assert dock.value_of("gain") == pytest.approx(20 * math.log10(0.5), abs=0.01)


def test_remapeo_de_tiempo_solo_si_el_clip_lo_tiene(v):
    from vortex_studio.model import timeremap
    w, clip = v
    assert "time" not in w.effect_controls._rows
    timeremap.enable(clip)
    w._seek(1.0)
    assert "time" in w.effect_controls._rows
    assert not w.effect_controls._rows["time"].stopwatch.isEnabled()


def test_los_grupos_se_pliegan_y_restablecen(v):
    w, clip = v
    dock = w.effect_controls
    clip.transform.scale = 2.0
    clip.transform.set_key("x", 0.5, 0.3)
    w._seek(1.0)
    dock.set_collapsed("movimiento", True)
    assert not dock._rows["transform.x"].isVisibleTo(dock)
    dock.set_collapsed("movimiento", False)
    dock.reset_group("movimiento")
    assert clip.transform.scale == 1.0 and not clip.transform.keys
    assert w.history.can_undo


# --- el cronómetro --------------------------------------------------------------------

def test_el_cronometro_pone_un_keyframe_en_el_playhead(v):
    w, clip = v
    dock = w.effect_controls
    assert dock.set_stopwatch("transform.scale", True)
    puntos = animate.keys_for(clip, "transform.scale")
    assert [kf.time_of(k) for k in puntos] == [pytest.approx(1.0)]
    assert dock._rows["transform.scale"].stopwatch.isChecked()


def test_con_el_cronometro_prendido_cambiar_el_valor_anima(v):
    w, clip = v
    dock = w.effect_controls
    dock.set_stopwatch("transform.scale", True)
    w._seek(2.0)
    dock.edit("transform.scale", 200.0)
    puntos = animate.keys_for(clip, "transform.scale")
    assert len(puntos) == 2
    assert clip.transform.at("scale", 2.0) == pytest.approx(2.0)
    assert clip.transform.at("scale", 1.0) == pytest.approx(1.0)
    assert 1.0 < clip.transform.at("scale", 1.5) < 2.0, "no se anima entre los dos"


def test_sin_cronometro_cambiar_el_valor_no_pone_keyframes(v):
    w, clip = v
    w.effect_controls.edit("transform.rotation", 30.0)
    assert clip.transform.rotation == pytest.approx(30.0)
    assert not clip.transform.keys


def test_apagar_el_cronometro_pregunta_y_si_no_deja_todo(v, monkeypatch):
    w, clip = v
    dock = w.effect_controls
    dock.set_stopwatch("transform.x", True)
    preguntas = []
    monkeypatch.setattr(dock, "ask_clear", lambda etiqueta: preguntas.append(etiqueta) or False)
    assert not dock.set_stopwatch("transform.x", False)
    assert preguntas and animate.is_animated(clip, "transform.x")
    assert dock._rows["transform.x"].stopwatch.isChecked(), "debe volver a marcarse"


def test_apagar_el_cronometro_borra_los_keyframes_y_conserva_el_valor(v, monkeypatch):
    w, clip = v
    dock = w.effect_controls
    dock.set_stopwatch("transform.x", True)
    w._seek(2.0)
    dock.edit("transform.x", 40.0)
    w._seek(1.5)
    visto = clip.transform.at("x", 1.5)
    monkeypatch.setattr(dock, "ask_clear", lambda etiqueta: True)
    assert dock.set_stopwatch("transform.x", False)
    assert not animate.is_animated(clip, "transform.x")
    assert clip.transform.x == pytest.approx(visto, abs=1e-6), "pegó un salto al apagarlo"


def test_prender_y_apagar_va_al_historial_y_se_deshace(v, monkeypatch):
    w, clip = v
    dock = w.effect_controls
    dock.set_stopwatch("transform.opacity", True)
    assert animate.is_animated(w.sequence.video_tracks()[-1].clips[0], "transform.opacity")
    w.undo()
    nuevo = w.sequence.video_tracks()[-1].clips[0]
    assert not animate.is_animated(nuevo, "transform.opacity")
    w.redo()
    assert animate.is_animated(w.sequence.video_tracks()[-1].clips[0], "transform.opacity")


# --- las flechas ◀ ◆ ▶ ------------------------------------------------------------------

def test_flechas_de_keyframe_anterior_y_siguiente(v):
    w, clip = v
    dock = w.effect_controls
    for t in (0.5, 1.5, 3.0):
        animate.add_key(clip, "transform.x", t, t / 10)
    w._seek(1.0)
    pedidos = []
    dock.seek_requested.connect(pedidos.append)
    assert dock.step_key("transform.x", -1) == pytest.approx(0.5)
    assert dock.step_key("transform.x", +1) == pytest.approx(1.5)
    assert pedidos == [pytest.approx(clip.start + 0.5), pytest.approx(clip.start + 1.5)]
    w._seek(3.0)
    assert dock.step_key("transform.x", +1) is None
    w._seek(0.5)
    assert dock.step_key("transform.x", -1) is None


def test_la_flecha_mueve_el_playhead_de_la_secuencia(v):
    w, clip = v
    animate.add_key(clip, "transform.x", 0.5, 0.1)
    animate.add_key(clip, "transform.x", 2.0, 0.2)
    w._seek(1.0)
    w.effect_controls._rows["transform.x"].next.click()
    assert w.timeline.playhead == pytest.approx(clip.start + 2.0, abs=0.04)


def test_el_rombo_pone_y_quita_el_keyframe_del_playhead(v):
    w, clip = v
    dock = w.effect_controls
    dock.toggle_key_here("transform.y")
    assert len(animate.keys_for(clip, "transform.y")) == 1
    assert dock._rows["transform.y"].stopwatch.isChecked()
    dock.toggle_key_here("transform.y")
    assert not animate.is_animated(clip, "transform.y")


# --- la mini línea de tiempo ------------------------------------------------------------

def test_arrastrar_un_rombo_lo_mueve_en_el_tiempo(v):
    w, clip = v
    dock = w.effect_controls
    for t, val in ((0.5, 0.0), (1.5, 0.2), (3.0, 0.4)):
        animate.add_key(clip, "transform.x", t, val)
    w._seek(1.0)
    mini = dock.mini
    mini.resize(700, mini.height())
    inicio = mini.key_pos("transform.x", 1.5)
    destino = QPoint(round(mini.x_for(2.2)), round(inicio.y()))
    QTest.mousePress(mini, Qt.LeftButton, Qt.NoModifier, QPoint(round(inicio.x()), round(inicio.y())))
    QTest.mouseMove(mini, destino)
    QTest.mouseRelease(mini, Qt.LeftButton, Qt.NoModifier, destino)
    tiempos = [kf.time_of(k) for k in animate.keys_for(clip, "transform.x")]
    assert tiempos == [pytest.approx(0.5), pytest.approx(2.2, abs=0.05), pytest.approx(3.0)]
    # el valor del rombo viajó con él
    assert animate.value_at(clip, "transform.x", tiempos[1]) == pytest.approx(0.2)


def test_un_rombo_no_pasa_de_sus_vecinos(v):
    w, clip = v
    for t in (0.5, 1.5, 3.0):
        animate.add_key(clip, "transform.x", t, t)
    w._seek(1.0)
    nuevo = w.effect_controls.mini.drag_key_to("transform.x", 1.5, 9.0)
    assert nuevo < 3.0
    assert len(animate.keys_for(clip, "transform.x")) == 3


def test_mover_un_rombo_se_deshace(v):
    w, clip = v
    animate.add_key(clip, "transform.x", 0.5, 0.0)
    animate.add_key(clip, "transform.x", 1.5, 0.2)
    w._commit("preparar")
    w._seek(1.0)
    mini = w.effect_controls.mini
    mini.resize(700, mini.height())
    p = mini.key_pos("transform.x", 1.5)
    fin = QPoint(round(mini.x_for(2.5)), round(p.y()))
    QTest.mousePress(mini, Qt.LeftButton, Qt.NoModifier, QPoint(round(p.x()), round(p.y())))
    QTest.mouseMove(mini, fin)
    QTest.mouseRelease(mini, Qt.LeftButton, Qt.NoModifier, fin)
    w.undo()
    viejo = w.sequence.video_tracks()[-1].clips[0]
    assert [kf.time_of(k) for k in animate.keys_for(viejo, "transform.x")] == \
        [pytest.approx(0.5), pytest.approx(1.5)]


def test_la_mini_linea_tiene_su_playhead_sincronizado(v):
    w, clip = v
    animate.add_key(clip, "transform.x", 0.5, 0.0)
    w._seek(2.0)
    assert w.effect_controls.mini.local == pytest.approx(2.0)
    # y al revés: un clic en la mini línea mueve el de la secuencia
    mini = w.effect_controls.mini
    mini.resize(700, mini.height())
    QTest.mouseClick(mini, Qt.LeftButton, Qt.NoModifier,
                     QPoint(round(mini.x_for(3.0)), 8))
    assert w.timeline.playhead == pytest.approx(clip.start + 3.0, abs=0.05)


# --- las bandas del timeline -----------------------------------------------------------

def test_banda_de_volumen_sin_keyframes_cambia_todo_el_clip(a):
    w, clip = a
    tl = w.timeline
    antes = clip.gain
    desde = punto_de_banda(w, clip, levels.VOLUME, 1.0)
    hasta = QPoint(desde.x(), desde.y() + 8)
    arrastrar(tl, desde, hasta)
    assert clip.gain < antes, "arrastrar hacia abajo debe bajar el volumen"
    assert not animate.is_animated(clip, "gain")
    # y se refleja en los Controles de efectos
    assert w.effect_controls.value_of("gain") == pytest.approx(
        levels.gain_to_db(w.sequence.audio_tracks()[0].clips[0].gain), abs=0.01)


def test_banda_de_volumen_hacia_arriba_sube_y_tiene_tope(a):
    w, clip = a
    tl = w.timeline
    desde = punto_de_banda(w, clip, levels.VOLUME, 1.0)
    arrastrar(tl, desde, QPoint(desde.x(), desde.y() - 200))
    assert clip.gain == pytest.approx(levels.GAIN_MAX)


def test_ctrl_clic_en_la_banda_de_volumen_pone_un_keyframe(a):
    w, clip = a
    tl = w.timeline
    p = punto_de_banda(w, clip, levels.VOLUME, 1.5)
    QTest.mouseClick(tl, Qt.LeftButton, Qt.ControlModifier, p)
    puntos = animate.keys_for(clip, "gain")
    assert len(puntos) == 1
    assert kf.time_of(puntos[0]) == pytest.approx(1.5, abs=0.05)
    assert kf.value_of(puntos[0]) == pytest.approx(1.0, abs=0.02), "el valor es el de la línea"
    assert w.effect_controls._rows["gain"].stopwatch.isChecked(), "mismos keyframes que el panel"


def test_los_puntos_de_la_banda_se_arrastran(a):
    w, clip = a
    tl = w.timeline
    animate.add_key(clip, "gain", 0.5, 1.0)
    animate.add_key(clip, "gain", 2.0, 1.0)
    w._commit("preparar")
    clip = w.sequence.audio_tracks()[0].clips[0]
    w.timeline.select(clip)
    desde = punto_de_banda(w, clip, levels.VOLUME, 2.0)
    hasta = QPoint(desde.x() - 20, desde.y() + 10)
    arrastrar(tl, desde, hasta)
    puntos = animate.keys_for(clip, "gain")
    assert len(puntos) == 2
    assert kf.time_of(puntos[1]) < 2.0
    assert kf.value_of(puntos[1]) < 1.0
    assert kf.value_of(puntos[0]) == pytest.approx(1.0)


def test_con_keyframes_arrastrar_la_linea_sube_todos_por_igual(a):
    w, clip = a
    tl = w.timeline
    animate.add_key(clip, "gain", 0.5, 0.5)
    animate.add_key(clip, "gain", 2.0, 1.0)
    desde = punto_de_banda(w, clip, levels.VOLUME, 1.2)
    arrastrar(tl, desde, QPoint(desde.x(), desde.y() - 3))
    v0, v1 = (kf.value_of(k) for k in animate.keys_for(clip, "gain"))
    assert v0 > 0.5 and v1 > 1.0
    assert (v1 / v0) == pytest.approx(2.0, rel=0.02), "los dB suben igual en los dos"


def test_ctrl_clic_sobre_un_punto_lo_quita(a):
    w, clip = a
    animate.add_key(clip, "gain", 1.0, 0.7)
    p = punto_de_banda(w, clip, levels.VOLUME, 1.0)
    QTest.mouseClick(w.timeline, Qt.LeftButton, Qt.ControlModifier, p)
    assert not animate.is_animated(clip, "gain")


def test_banda_de_opacidad_en_un_clip_de_video(v):
    w, clip = v
    tl = w.timeline
    desde = punto_de_banda(w, clip, levels.OPACITY, 1.0)
    arrastrar(tl, desde, QPoint(desde.x(), desde.y() + 10))
    assert 0.0 < clip.transform.opacity < 1.0
    assert not clip.transform.keys
    assert w.effect_controls.value_of("transform.opacity") == pytest.approx(
        w.sequence.video_tracks()[-1].clips[0].transform.opacity * 100, abs=0.2)


def test_ctrl_clic_en_la_opacidad_pone_keyframes_que_anima_el_clip(v):
    w, clip = v
    tl = w.timeline
    QTest.mouseClick(tl, Qt.LeftButton, Qt.ControlModifier,
                     punto_de_banda(w, clip, levels.OPACITY, 0.5))
    p2 = punto_de_banda(w, clip, levels.OPACITY, 3.0)
    QTest.mouseClick(tl, Qt.LeftButton, Qt.ControlModifier, p2)
    # bajar el segundo punto
    p2 = punto_de_banda(w, clip, levels.OPACITY, 3.0, 1.0)
    arrastrar(tl, p2, QPoint(p2.x(), p2.y() + 20))
    assert clip.transform.animated("opacity")
    assert clip.transform.at("opacity", 3.0) < clip.transform.at("opacity", 0.5)


def test_la_banda_respeta_la_pista_bloqueada_y_la_multiple_seleccion(a):
    w, clip = a
    pista = w.sequence.track_of(clip)
    desde = punto_de_banda(w, clip, levels.VOLUME, 1.0)
    pista.locked = True
    arrastrar(w.timeline, desde, QPoint(desde.x(), desde.y() + 10))
    assert clip.gain == 1.0
    pista.locked = False


def test_cada_arrastre_de_banda_es_un_paso_del_historial(a):
    w, clip = a
    desde = punto_de_banda(w, clip, levels.VOLUME, 1.0)
    arrastrar(w.timeline, desde, QPoint(desde.x(), desde.y() + 8))
    assert w.sequence.audio_tracks()[0].clips[0].gain < 1.0
    w.undo()
    assert w.sequence.audio_tracks()[0].clips[0].gain == pytest.approx(1.0)
    w.redo()
    assert w.sequence.audio_tracks()[0].clips[0].gain < 1.0


# --- guardar -----------------------------------------------------------------------------

def test_ida_y_vuelta_del_proyecto_con_las_bandas(a):
    w, clip = a
    animate.add_key(clip, "gain", 0.5, 0.5)
    animate.add_key(clip, "gain", 2.0, 2.0)
    de_vuelta = sequence_from_dict(sequence_to_dict(w.sequence))
    c2 = de_vuelta.audio_tracks()[0].clips[0]
    assert [kf.value_of(k) for k in animate.keys_for(c2, "gain")] == [0.5, 2.0]


def test_un_clip_viejo_sin_nada_animado_sigue_igual(v):
    w, clip = v
    assert clip.transform.opacity == 1.0 and not clip.anim
    w.effect_controls._rows  # el panel abre sin keyframes
    assert not animate.animated_paths(clip)


# --- lo que se ve es lo que sale -----------------------------------------------------------

def test_preview_y_exportacion_coinciden_con_la_opacidad_animada(v):
    w, clip = v
    animate.add_key(clip, "transform.opacity", 0.0, 1.0)
    animate.add_key(clip, "transform.opacity", 3.0, 0.2)
    seq = w.sequence

    def brillo(img):
        return sum(sum(img.pixelColor(x, y).getRgb()[:3])
                   for y in range(0, img.height(), 8) for x in range(0, img.width(), 8))

    for t in (0.0, 1.5, 2.9):
        w._seek(t)
        w._refresh()
        prev = w.preview.current_image()
        # cuadro de la exportación al mismo tamaño que la pantalla
        sal = next(iter(w._frames(t, t + 1.0 / seq.fps, seq.fps, (prev.width(), prev.height()))))
        a_, b_ = brillo(prev), brillo(sal)
        assert b_ == pytest.approx(a_, rel=0.08), f"preview y exportación difieren en t={t}"
    w._seek(0.0)
    claro = brillo(w.preview.current_image())
    w._seek(2.9)
    assert brillo(w.preview.current_image()) < claro * 0.6


# --- correcciones de la revisión -----------------------------------------------------------

def test_en_una_pista_bloqueada_el_panel_es_de_solo_lectura(v):
    w, clip = v
    w.sequence.track_of(clip).locked = True
    w._sync_effect_controls()
    dock = w.effect_controls
    assert dock.locked and dock._lock_note.isVisibleTo(dock)
    assert not dock._rows["transform.x"].isEnabled()
    dock.edit("transform.x", 50.0)
    assert clip.transform.x == 0.0
    assert not dock.set_stopwatch("transform.scale", True)
    dock.toggle_key_here("transform.y")
    dock.reset_group("movimiento")
    dock._blend_changed("Multiplicar")
    assert not clip.transform.keys and clip.blend == "Normal"
    from vortex_studio.ui.effect_controls import MOVIMIENTO, write_raw
    write_raw(clip, MOVIMIENTO[0], 0.9, 1.0, locked=True)
    assert clip.transform.x == 0.0
    mini = dock.mini
    animate.add_key(clip, "transform.x", 1.0, 0.1)      # (a mano: el modelo no se protege solo)
    w._sync_effect_controls()
    assert mini.drag_key_to("transform.x", 1.0, 2.0) == 1.0
    w.sequence.track_of(clip).locked = False
    w._sync_effect_controls()
    assert not dock.locked and dock._rows["transform.x"].isEnabled()


def _pixel(widget, x, y):
    img = widget.grab().toImage()
    return img.pixelColor(int(x), int(y)).getRgb()[:3]


def test_un_grupo_plegado_resume_los_rombos_de_sus_propiedades(v):
    w, clip = v
    animate.add_key(clip, "transform.x", 0.5, 0.0)
    animate.add_key(clip, "transform.x", 2.5, 0.3)
    dock = w.effect_controls
    w._seek(1.0)
    dock.set_collapsed("movimiento", True)
    mini = dock.mini
    mini.resize(700, mini.height())
    assert all(tipo != "prop" or p.group != "movimiento" for tipo, p, _ in mini.rows)
    tipo, props, h = mini.rows[0]
    assert tipo == "grupo" and "transform.x" in [p.path for p in props]
    fondo = _pixel(mini, mini.x_for(1.5), RULER_H_ + h / 2)
    rombo = _pixel(mini, mini.x_for(0.5), RULER_H_ + h / 2)
    assert rombo != fondo, "el grupo plegado no muestra el resumen"


RULER_H_ = 22


def test_los_keyframes_fuera_del_clip_se_dibujan_huecos_en_el_borde(v):
    w, clip = v
    animate.add_key(clip, "transform.opacity", 0.0, 1.0)
    animate.add_key(clip, "transform.opacity", 1.5, 0.5)
    animate.add_key(clip, "transform.opacity", 5.0, 0.0)
    antes = animate.value_at(clip, "transform.opacity", 2.9)
    from vortex_studio.model import trims
    seq = w.sequence
    trims.ripple_trim(seq, clip, "fin", 3.0)
    assert clip.duration == pytest.approx(3.0)
    # la curva sigue igual y el keyframe de 5 s sigue ahí
    assert animate.value_at(clip, "transform.opacity", 2.9) == pytest.approx(antes)
    assert [kf.time_of(k) for k in animate.keys_for(clip, "transform.opacity")][-1] == 5.0
    w._seek(1.0)
    mini = w.effect_controls.mini
    mini.resize(700, mini.height())
    p_dentro = mini.key_pos("transform.opacity", 1.5)
    p_fuera = mini.key_pos("transform.opacity", 5.0)
    assert p_fuera.x() == pytest.approx(mini.x_for(3.0)), "debe quedar en el borde"
    assert mini._outside(5.0) and not mini._outside(1.5)
    centro_in = _pixel(mini, p_dentro.x(), p_dentro.y())
    lado_in = _pixel(mini, p_dentro.x() + 12, p_dentro.y())
    centro_out = _pixel(mini, p_fuera.x(), p_fuera.y())
    lado_out = _pixel(mini, p_fuera.x() - 12, p_fuera.y())
    assert centro_in != lado_in, "el rombo de dentro va relleno"
    assert centro_out == lado_out, "el de fuera va hueco"


def test_recortar_la_cola_y_alargarla_devuelve_los_keyframes(v):
    from vortex_studio.model import trims
    w, clip = v
    animate.add_key(clip, "transform.x", 0.5, 0.0)
    animate.add_key(clip, "transform.x", 4.5, 0.4)
    trims.ripple_trim(w.sequence, clip, "fin", 2.0)
    assert len(animate.keys_for(clip, "transform.x")) == 2
    clip.duration = 6.0
    assert animate.value_at(clip, "transform.x", 4.5) == pytest.approx(0.4)


def test_el_panel_no_recalcula_ni_repinta_de_mas(v, monkeypatch):
    w, clip = v
    dock = w.effect_controls
    w._seek(1.0)
    llamadas = []
    original = animate.params_for
    monkeypatch.setattr(animate, "params_for", lambda item: llamadas.append(1) or original(item))
    for t in (1.1, 1.2, 1.3):
        w._seek(t)
    assert len(llamadas) == 0, "params_for debe quedar en caché mientras sea el mismo clip"
    # la mini línea no se repinta si nada cambió
    pintadas = []
    monkeypatch.setattr(dock.mini, "update", lambda *a: pintadas.append(1))
    dock.refresh()
    dock.refresh()
    assert pintadas == []
    w._seek(1.4)
    assert pintadas, "cambió el tiempo: sí se repinta"
    # y el spin que tiene el foco no se pisa
    fila = dock._rows["transform.x"]
    fila.spin.lineEdit().setText("12")
    monkeypatch.setattr(fila.spin, "hasFocus", lambda: True)
    clip.transform.x = 0.5
    dock.refresh()
    assert fila.spin.lineEdit().text().startswith("12")


def test_la_curva_de_la_banda_coincide_con_la_evaluacion_punto_a_punto(a):
    import numpy as np
    w, clip = a
    animate.add_key(clip, "gain", 0.5, 0.25)
    animate.add_key(clip, "gain", 2.0, 2.0)
    animate.add_key(clip, "gain", 3.0, 1.0)
    pts = animate.keys_for(clip, "gain")
    xs = np.linspace(-0.5, 3.5, 41)
    por_lote = kf.evaluate_many(pts, xs, animate._default_interp(clip, "gain"))
    for x, valor in zip(xs, por_lote):
        assert valor == pytest.approx(animate.value_at(clip, "gain", float(x)), abs=1e-9)
    area = w.timeline._band_area(w.timeline._band_clip_rect(
        w.sequence.tracks.index(w.sequence.track_of(clip)), clip))
    fr = levels.values_to_fraction(levels.VOLUME, por_lote)
    for valor, f in zip(por_lote, fr):
        assert area.top() + f * area.height() == pytest.approx(
            bands.value_to_y(levels.VOLUME, float(valor), area), abs=1e-6)
    w.timeline.grab()               # y pinta sin errores


def test_la_banda_solo_se_agarra_a_3_px_y_el_clip_se_arrastra_de_lado(a):
    w, clip = a
    tl = w.timeline
    linea = punto_de_banda(w, clip, levels.VOLUME, 1.0)
    # a 6 px de la línea: es el clip, no la banda
    lejos = QPoint(linea.x(), linea.y() + 6)
    arrastrar(tl, lejos, QPoint(lejos.x(), lejos.y() + 6))
    assert clip.gain == 1.0
    # sobre la línea pero con el primer movimiento hacia un lado: arrastra el clip
    inicio = clip.start
    QTest.mousePress(tl, Qt.LeftButton, Qt.NoModifier, linea)
    QTest.mouseMove(tl, QPoint(linea.x() + 12, linea.y() + 1))
    QTest.mouseMove(tl, QPoint(linea.x() + 40, linea.y() + 12))
    QTest.mouseRelease(tl, Qt.LeftButton, Qt.NoModifier, QPoint(linea.x() + 40, linea.y() + 12))
    c = w.sequence.audio_tracks()[0].clips[0]
    assert c.gain == 1.0, "un movimiento horizontal primero no debe tocar el volumen"
    assert c.start > inicio, "debía arrastrar el clip"


def test_el_cursor_de_la_banda_se_ve_antes_del_clic(a):
    w, clip = a
    tl = w.timeline
    linea = punto_de_banda(w, clip, levels.VOLUME, 1.0)
    tl._update_cursor(linea)
    assert tl.cursor().shape() == Qt.SizeVerCursor
    tl._update_cursor(QPoint(linea.x(), linea.y() + 8))
    assert tl.cursor().shape() != Qt.SizeVerCursor


def test_el_tope_del_volumen_es_el_del_modelo():
    assert levels.GAIN_MAX == animate.PARAMS["gain"].maximum
    assert levels.db_to_gain(levels.DB_MAX) == pytest.approx(animate.PARAMS["gain"].maximum)

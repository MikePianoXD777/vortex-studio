"""Manejo de pistas como en Premiere: agregar, quitar, renombrar, alto, miniaturas y huecos."""

import json

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QContextMenuEvent
from PySide6.QtWidgets import QMessageBox

from vortex_studio.model import Clip, Sequence, pistas
from vortex_studio.model.project import Track
from vortex_studio.model.serialize import sequence_from_dict, sequence_to_dict
from vortex_studio.ui import shortcuts
from vortex_studio.ui.clip_thumbs import ThumbCache
from vortex_studio.ui.timeline import (
    HEADER_WIDTH, THUMB_CONT, THUMB_ENDS, THUMB_NONE, THUMB_START, TimelineWidget,
)


def _clip(name, start, dur, source="a.mp4"):
    return Clip(source=source, name=name, start=start, duration=dur, in_point=0.0)


def _nombres(seq, kind):
    return [t.name for t in seq.tracks if t.kind == kind]


# --- modelo: agregar y quitar -------------------------------------------------

def test_agregar_video_va_arriba_y_se_numera():
    seq = Sequence.default()          # T1, V2, V1, A1, A2, A3
    nueva = pistas.add_track(seq, "video")
    assert nueva.name == "V3"
    assert _nombres(seq, "video") == ["V3", "V2", "V1"]      # V3 arriba
    assert seq.tracks.index(nueva) < seq.tracks.index(seq.track_named("V2"))


def test_agregar_audio_va_abajo():
    seq = Sequence.default()
    nueva = pistas.add_track(seq, "audio")
    assert nueva.name == "A4" and seq.tracks[-1] is nueva


def test_agregar_antes_de_la_primera_renumera_las_de_fabrica():
    seq = Sequence.default()
    v1_vieja = seq.track_named("V1")
    nueva = pistas.add_track(seq, "video", pistas.FIRST)
    assert nueva.name == "V1" and v1_vieja.name == "V2"
    assert _nombres(seq, "video") == ["V3", "V2", "V1"]
    assert seq.tracks.index(nueva) > seq.tracks.index(v1_vieja)       # la nueva queda abajo


def test_renumerar_no_toca_nombres_propios():
    seq = Sequence.default()
    seq.track_named("V1").name = "Entrevista"
    pistas.add_track(seq, "video", pistas.FIRST)
    assert "Entrevista" in _nombres(seq, "video")


def test_agregar_varias_de_golpe():
    seq = Sequence.default()
    nuevas = pistas.add_tracks(seq, video=2, audio=3)
    assert len(nuevas) == 5
    assert len(seq.video_tracks()) == 4 and len(seq.audio_tracks()) == 6
    assert _nombres(seq, "audio") == ["A1", "A2", "A3", "A4", "A5", "A6"]


def test_agregar_despues_de_la_seleccionada():
    seq = Sequence.default()
    a1 = seq.track_named("A1")
    nueva = pistas.add_track(seq, "audio", pistas.AFTER, a1)
    assert seq.tracks.index(nueva) == seq.tracks.index(a1) + 1
    assert _nombres(seq, "audio") == ["A1", "A2", "A3", "A4"]


def test_quitar_pista_y_siempre_queda_una():
    seq = Sequence.default()
    v2 = seq.track_named("V2")
    assert pistas.remove_track(seq, v2)
    assert _nombres(seq, "video") == ["V1"]
    seq.tracks = seq.tracks[:1]
    assert not pistas.remove_track(seq, seq.tracks[0])


# --- modelo: alto y guardado ---------------------------------------------------

def test_alto_por_omision_y_topes():
    assert Track("V1").height == 40
    assert pistas.clamp_height(5) == pistas.HEIGHT_MIN
    assert pistas.clamp_height(9999) == pistas.HEIGHT_MAX


def test_alto_y_nombre_se_guardan():
    seq = Sequence.default()
    seq.tracks[1].height = 90
    seq.tracks[1].name = "Cámara 1"
    vuelta = sequence_from_dict(json.loads(json.dumps(sequence_to_dict(seq))))
    assert vuelta.tracks[1].height == 90 and vuelta.tracks[1].name == "Cámara 1"


def test_proyecto_viejo_sin_alto_abre_con_el_de_siempre():
    datos = sequence_to_dict(Sequence.default())
    for t in datos["tracks"]:
        t.pop("height")
    vuelta = sequence_from_dict(datos)
    assert all(t.height == 40 for t in vuelta.tracks)


def test_alto_basura_cae_al_limite():
    datos = sequence_to_dict(Sequence.default())
    datos["tracks"][0]["height"] = "enorme"
    datos["tracks"][1]["height"] = 100000
    vuelta = sequence_from_dict(datos)
    assert vuelta.tracks[0].height == 40 and vuelta.tracks[1].height == pistas.HEIGHT_MAX


def test_subir_y_bajar_todas_por_tipo():
    seq = Sequence.default()
    assert pistas.bump_heights(seq, 16, ("video",))
    assert {t.height for t in seq.video_tracks()} == {56}
    assert {t.height for t in seq.audio_tracks()} == {40}
    pistas.minimize_all(seq)
    assert {t.height for t in seq.tracks} == {pistas.HEIGHT_MIN}
    pistas.expand_all(seq)
    assert all(t.height >= pistas.HEIGHT_THUMBS for t in seq.video_tracks())


# --- modelo: huecos ------------------------------------------------------------

def test_gap_entre_dos_clips_y_al_inicio():
    t = Track("V1", clips=[_clip("a", 1.0, 2.0), _clip("b", 5.0, 1.0)])
    assert pistas.gap_at(t, 3.5) == (3.0, 5.0)
    assert pistas.gap_at(t, 0.5) == (0.0, 1.0)         # antes del primero: desde 0
    assert pistas.gap_at(t, 2.0) is None               # dentro de un clip
    assert pistas.gap_at(t, 9.0) is None               # tras el último no es hueco


def test_cerrar_hueco_recorre_lo_de_despues_en_todas_las_pistas():
    seq = Sequence.default()
    v1, a1 = seq.track_named("V1"), seq.track_named("A1")
    v1.clips = [_clip("a", 0, 2), _clip("b", 5, 2)]
    a1.clips = [_clip("m", 0, 1), _clip("n", 6, 1)]
    cerrado = pistas.close_gap(seq, v1, 2.0, 5.0)
    assert cerrado == pytest.approx(3.0)
    assert v1.clips[1].start == pytest.approx(2.0)
    assert a1.clips[1].start == pytest.approx(3.0)      # sync lock: la otra pista también
    assert a1.clips[0].start == 0


def test_cerrar_hueco_solo_lo_que_cabe_en_todas_las_pistas():
    seq = Sequence.default()
    v1, a1 = seq.track_named("V1"), seq.track_named("A1")
    v1.clips = [_clip("a", 0, 2), _clip("b", 6, 1)]
    a1.clips = [_clip("m", 0, 4), _clip("n", 7, 1)]     # el audio llega hasta 4: solo caben 2 s
    assert pistas.close_gap(seq, v1, 2.0, 6.0) == pytest.approx(2.0)
    assert v1.clips[1].start == pytest.approx(4.0)


def test_hueco_en_pista_bloqueada_no_se_cierra():
    seq = Sequence.default()
    v1 = seq.track_named("V1")
    v1.clips = [_clip("a", 0, 1), _clip("b", 3, 1)]
    v1.locked = True
    assert pistas.close_gap(seq, v1, 1.0, 3.0) == 0.0
    assert v1.clips[1].start == 3


# --- ventana: todo por el historial -------------------------------------------------

def _estado(ventana):
    return [(t.name, t.kind, t.height) for t in ventana.sequence.tracks]


def test_agregar_pista_va_al_historial(ventana):
    antes = _estado(ventana)
    nueva = ventana.add_track("video")
    assert nueva in ventana.sequence.tracks
    assert "Agregar pista" in ventana.history.undo_label
    ventana.undo()
    assert _estado(ventana) == antes
    ventana.redo()
    assert nueva.name in [t.name for t in ventana.sequence.tracks]


def test_agregar_pistas_dialogo_valores(ventana):
    from vortex_studio.ui.pistas_ui import AddTracksDialog
    d = AddTracksDialog(ventana, hay_referencia=True)
    d.video.setValue(2)
    d.audio.setValue(0)
    d.donde.setCurrentIndex(1)
    video, audio, donde = d.values()
    assert (video, audio, donde) == (2, 0, pistas.FIRST)
    assert [d.donde.itemData(i) for i in range(d.donde.count())] == [
        pistas.LAST, pistas.FIRST, pistas.AFTER]
    n = len(ventana.sequence.tracks)
    ventana.add_tracks(video, audio, donde)
    assert len(ventana.sequence.tracks) == n + 2
    ventana.undo()
    assert len(ventana.sequence.tracks) == n


def test_eliminar_pista_con_clips_pregunta(ventana, media, monkeypatch):
    ventana._place_video(media["mudo"])
    v1 = ventana.sequence.video_tracks()[-1]
    preguntas = []

    def no(*a, **k):
        preguntas.append(a[2])
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", staticmethod(no))
    assert not ventana.delete_track(v1)
    assert preguntas and "1 clip" in preguntas[0]
    assert v1 in ventana.sequence.tracks

    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    assert ventana.delete_track(v1)
    assert v1 not in ventana.sequence.tracks
    ventana.undo()
    assert any(t.clips for t in ventana.sequence.video_tracks())


def test_eliminar_pista_vacia_no_pregunta(ventana):
    vacia = ventana.sequence.audio_tracks()[-1]
    assert ventana.delete_track(vacia)          # el candado de diálogos haría fallar si preguntara
    assert vacia not in ventana.sequence.tracks


def test_renombrar_con_historial(ventana):
    pista = ventana.sequence.tracks[1]
    assert ventana.rename_track(pista, "  Voz en off ")
    assert pista.name == "Voz en off"
    ventana.undo()
    assert ventana.sequence.tracks[1].name != "Voz en off"
    assert not ventana.rename_track(ventana.sequence.tracks[1], "   ")


def test_doble_clic_en_el_nombre_pide_renombrar(ventana):
    tl = ventana.timeline
    pedidas = []
    tl.track_rename_requested.connect(pedidas.append)
    pista = ventana.sequence.tracks[2]
    caja = tl.target_rect(2)
    antes = pista.target
    pos = QPointF(caja.center())
    tl.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, pos, Qt.LeftButton,
                                   Qt.LeftButton, Qt.NoModifier))      # el 1.er clic cambia el destino
    tl.mouseDoubleClickEvent(QMouseEvent(QEvent.MouseButtonDblClick, pos, Qt.LeftButton,
                                         Qt.LeftButton, Qt.NoModifier))
    assert pedidas == [pista]
    assert pista.target == antes                                       # y el doble clic lo devuelve


# --- alto: arrastrar el borde, atajos, geometría ---------------------------------------

def _ev(tipo, x, y, boton=Qt.LeftButton):
    botones = Qt.NoButton if tipo == QEvent.MouseButtonRelease else Qt.LeftButton
    return QMouseEvent(tipo, QPointF(x, y), boton, botones, Qt.NoModifier)


def test_geometria_con_altos_distintos(ventana):
    tl = ventana.timeline
    ventana.sequence.tracks[1].height = 100
    tl.refresh()
    y1 = tl._track_top(1)
    assert tl._track_top(2) == pytest.approx(y1 + 100 + 2)
    assert tl._track_index_at(y1 + 99) == 1
    assert tl._track_index_at(tl._track_top(2) + 1) == 2


def test_arrastrar_el_borde_cambia_el_alto_y_va_al_historial(ventana):
    tl = ventana.timeline
    pista = ventana.sequence.tracks[1]
    borde = tl._track_top(1) + pista.height + 1
    assert tl.resize_edge_at(borde) == 1
    tl.mousePressEvent(_ev(QEvent.MouseButtonPress, 20, borde))
    tl.mouseMoveEvent(_ev(QEvent.MouseMove, 20, borde + 30, Qt.NoButton))
    assert pista.height == 70
    tl.mouseReleaseEvent(_ev(QEvent.MouseButtonRelease, 20, borde + 30))
    assert "Alto de pista" in ventana.history.undo_label
    ventana.undo()
    assert ventana.sequence.tracks[1].height == 40


def test_el_alto_arrastrado_respeta_los_limites(ventana):
    tl = ventana.timeline
    pista = ventana.sequence.tracks[1]
    borde = tl._track_top(1) + pista.height + 1
    tl.mousePressEvent(_ev(QEvent.MouseButtonPress, 20, borde))
    tl.mouseMoveEvent(_ev(QEvent.MouseMove, 20, borde - 500, Qt.NoButton))
    assert pista.height == pistas.HEIGHT_MIN
    tl.mouseReleaseEvent(_ev(QEvent.MouseButtonRelease, 20, borde - 500))


def test_atajos_de_alto_sin_choques():
    for nombre in ("premiere", "clasico"):
        mapa = shortcuts.layout(nombre)
        for clave in ("ver.pistas_video_mas", "ver.pistas_video_menos",
                      "ver.pistas_audio_mas", "ver.pistas_audio_menos"):
            tecla = mapa[clave]
            assert tecla and not ("Ctrl" in tecla and "Alt" in tecla)
        usadas = [t.lower() for t in mapa.values() if t]
        assert len(usadas) == len(set(usadas))


def test_las_teclas_de_alto_disparan_de_verdad(ventana):
    """Con eventos de teclado reales (QTest), no solo con `trigger()`.

    Mayús+= no sirve: Qt recibe Shift+Plus y el atajo nunca disparaba.
    """
    from PySide6.QtTest import QTest

    def alto(tipo):
        pistas_ = ventana.sequence.video_tracks() if tipo == "v" else ventana.sequence.audio_tracks()
        return pistas_[0].height

    for tipo, tecla, mods, esperado in [
            ("v", Qt.Key_Equal, Qt.ControlModifier, 56),
            ("v", Qt.Key_Minus, Qt.ControlModifier, 40),
            # En teclado latino el = pide Mayús y Alt+Mayús cambia el idioma: el + va solo.
            ("a", Qt.Key_Plus, Qt.AltModifier, 56),
            ("a", Qt.Key_Minus, Qt.AltModifier, 40)]:
        QTest.keyClick(ventana, tecla, mods)
        assert alto(tipo) == esperado, (tipo, tecla, mods)
    # y cada una mueve solo lo suyo
    assert {t.height for t in ventana.sequence.tracks} == {40}


def test_atajos_agrandan_video_y_audio_por_separado(ventana):
    ventana._actions["ver.pistas_video_mas"].trigger()
    assert {t.height for t in ventana.sequence.video_tracks()} == {56}
    assert {t.height for t in ventana.sequence.audio_tracks()} == {40}
    ventana._actions["ver.pistas_audio_menos"].trigger()
    assert {t.height for t in ventana.sequence.audio_tracks()} == {24}
    ventana._actions["ver.expandir_pistas"].trigger()
    assert all(t.height >= 56 for t in ventana.sequence.video_tracks())
    ventana._actions["ver.minimizar_pistas"].trigger()
    assert {t.height for t in ventana.sequence.tracks} == {pistas.HEIGHT_MIN}
    ventana.undo()
    assert all(t.height >= 56 for t in ventana.sequence.video_tracks())


def test_desplazamiento_vertical_cuando_no_caben(ventana):
    tl = ventana.timeline
    ventana.expand_tracks()
    tl.resize(900, 220)
    assert tl.max_scroll_y() > 0
    tl.set_scroll_y(10_000)
    assert tl.scroll_y == pytest.approx(tl.max_scroll_y())
    ultimo = len(ventana.sequence.tracks) - 1
    tl.ensure_track_visible(0)
    assert tl.scroll_y == 0 or tl._track_top(0) >= 0
    tl.ensure_track_visible(ultimo)
    assert tl._track_top(ultimo) + tl.track_height(ultimo) <= tl.height() + 2


# --- huecos en la ventana --------------------------------------------------------------

def _con_hueco(ventana, media):
    ventana._place_video(media["mudo"])
    ventana._place_video(media["mudo"])
    v1 = ventana.sequence.video_tracks()[-1]
    a, b = v1.clips
    b.start = a.end + 2.0
    ventana._commit("armar hueco")
    return v1, a, b


def test_clic_en_el_hueco_lo_selecciona_y_supr_lo_cierra(ventana, media):
    v1, a, b = _con_hueco(ventana, media)
    tl = ventana.timeline
    indice = ventana.sequence.tracks.index(v1)
    x = tl.x_for(a.end + 1.0)
    y = tl._track_top(indice) + 20
    tl.mousePressEvent(_ev(QEvent.MouseButtonPress, x, y))
    tl.mouseReleaseEvent(_ev(QEvent.MouseButtonRelease, x, y))
    assert tl.selected_gap and tl.selected_gap["track"] is v1
    assert tl.selected_gap["start"] == pytest.approx(a.end)
    inicio_b = b.start
    ventana.delete_selected()
    assert b.start == pytest.approx(inicio_b - 2.0)
    assert tl.selected_gap is None
    assert "hueco" in ventana.history.undo_label.lower()
    ventana.undo()
    assert ventana.sequence.video_tracks()[-1].clips[1].start == pytest.approx(inicio_b)


def test_clic_derecho_en_el_hueco_ofrece_eliminar_con_rizo(ventana, media, monkeypatch):
    monkeypatch.setattr(type(ventana), "_popup", staticmethod(lambda menu, pos: None))
    v1, a, b = _con_hueco(ventana, media)
    tl = ventana.timeline
    pedidos = []
    tl.gap_menu_requested.connect(pedidos.append)
    indice = ventana.sequence.tracks.index(v1)
    pos = QPointF(tl.x_for(a.end + 1.0), tl._track_top(indice) + 20).toPoint()
    tl.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, pos, pos))
    assert pedidos and tl.selected_gap is not None
    menu = ventana.build_gap_menu()
    assert [a.text() for a in menu.actions()] == ["Eliminar con rizo"]
    menu.actions()[0].trigger()
    assert tl.selected_gap is None and b.start == pytest.approx(a.end)


def test_hueco_deja_de_estar_seleccionado_si_lo_tapan(ventana, media):
    v1, a, b = _con_hueco(ventana, media)
    tl = ventana.timeline
    tl.select_gap(v1, a.end, b.start)
    b.start = a.end          # un cambio por fuera que lo cierra
    tl.refresh()
    assert tl.selected_gap is None


def test_menu_de_cabecera(ventana):
    menu = ventana.build_track_menu(ventana.sequence.tracks[1])
    textos = [a.text() for a in menu.actions() if a.text()]
    assert "Agregar pista de video" in textos
    assert "Agregar pistas…" in textos
    assert any(t.startswith("Eliminar pista") for t in textos)
    assert any(t.startswith("Renombrar") for t in textos)
    assert "Minimizar todas las pistas" in textos


# --- miniaturas ----------------------------------------------------------------------------------

def test_miniaturas_en_hilo_aparte_y_cache(qapp, media):
    from PySide6.QtCore import QThread
    cache = ThumbCache()
    assert cache.get(media["mudo"], 1.0) is None            # nunca bloquea: pide y sigue
    assert cache.wait()
    qapp.processEvents()
    img = cache.get(media["mudo"], 1.0)
    assert img is not None and img.height() == 72
    assert QThread.currentThread() is not None
    import threading
    assert threading.get_ident() not in cache.threads
    antes = cache.extracted
    cache.get(media["mudo"], 1.2)                           # misma casilla de medio segundo
    assert cache.extracted == antes


def test_el_cache_de_miniaturas_tiene_tope(qapp, media):
    cache = ThumbCache(max_bytes=150_000)
    for i in range(12):
        cache.get(media["mudo"], i * 0.5)
    assert cache.wait()
    assert cache.cached_bytes <= 150_000 + 72 * 128 * 3 * 2


def test_archivo_ilegible_se_recuerda_como_fallido(qapp, tmp_path):
    malo = tmp_path / "roto.mp4"
    malo.write_bytes(b"no es video")
    cache = ThumbCache()
    cache.get(malo, 0.0)
    assert cache.wait()
    assert cache.get(malo, 0.0) is None
    n = cache.extracted
    cache.get(malo, 0.0)
    assert cache.extracted == n


def test_pistas_altas_dibujan_miniaturas_y_bajas_no(ventana, media, qapp):
    ventana._place_video(media["mudo"])
    tl = ventana.timeline
    tl.thumb_mode = THUMB_CONT
    v1 = ventana.sequence.video_tracks()[-1]
    clip = v1.clips[0]
    tl.grab()                                             # a 40 px no se piden
    assert tl.thumbs.extracted == 0 and not tl.thumbs._pending
    v1.height = 80
    tl.refresh()
    tl.grab()
    assert tl.thumbs.wait()
    qapp.processEvents()
    assert tl.thumbs.get(clip.source, 0.0) is not None
    tl.grab()                                             # sin errores con la imagen ya lista


@pytest.mark.parametrize("modo", [THUMB_NONE, THUMB_START, THUMB_ENDS, THUMB_CONT])
def test_modos_de_miniatura_pintan_sin_fallar(ventana, media, qapp, modo):
    ventana._place_video(media["mudo"])
    ventana.expand_tracks()
    tl = ventana.timeline
    tl.set_thumb_mode(modo)
    tl.grab()
    tl.thumbs.wait()
    qapp.processEvents()
    assert not tl.grab().isNull()
    tl.set_thumb_mode(THUMB_CONT)


def test_modo_de_miniaturas_se_recuerda(ventana):
    from vortex_studio.ui.settings import load_settings
    ventana.timeline.set_thumb_mode(THUMB_ENDS)
    assert load_settings()["miniaturas"] == THUMB_ENDS
    ventana.timeline.set_thumb_mode(THUMB_CONT)


# --- correcciones de la revisión --------------------------------------------------------

def test_un_nombre_de_fabrica_puesto_a_mano_no_se_renumera():
    seq = Sequence.default()
    v1 = seq.track_named("V1")
    v1.name, v1.custom_name = "V2", True          # el usuario lo llamó «V2» a propósito
    pistas.add_track(seq, "video", pistas.FIRST)
    assert v1.name == "V2"
    otra = [t for t in seq.video_tracks() if t is not v1 and t.name == "V2"]
    assert len(otra) <= 1


def test_custom_name_se_guarda_y_los_proyectos_viejos_abren():
    seq = Sequence.default()
    seq.tracks[1].custom_name = True
    vuelta = sequence_from_dict(json.loads(json.dumps(sequence_to_dict(seq))))
    assert vuelta.tracks[1].custom_name and not vuelta.tracks[2].custom_name
    datos = sequence_to_dict(Sequence.default())
    for t in datos["tracks"]:
        t.pop("custom_name")
    assert not any(t.custom_name for t in sequence_from_dict(datos).tracks)


def test_renombrar_marca_el_nombre_como_propio(ventana):
    pista = ventana.sequence.video_tracks()[-1]
    assert ventana.rename_track(pista, "V9")
    assert pista.custom_name
    ventana.add_track("video", pistas.FIRST)
    assert "V9" in [t.name for t in ventana.sequence.tracks]


def test_clamp_height_con_nan_e_inf():
    assert pistas.clamp_height(float("nan")) == pistas.HEIGHT_DEFAULT
    assert pistas.clamp_height(float("inf")) == pistas.HEIGHT_DEFAULT
    assert pistas.clamp_height(float("-inf")) == pistas.HEIGHT_DEFAULT
    assert pistas.clamp_height(None) == pistas.HEIGHT_DEFAULT


def test_la_cuenta_de_bytes_del_cache_no_se_duplica(qapp, media):
    cache = ThumbCache()
    cache.get(media["mudo"], 1.0)
    assert cache.wait()
    qapp.processEvents()
    un_cuadro = cache.cached_bytes
    assert un_cuadro > 0
    # Guardar la misma clave otra vez reemplaza: no suma dos veces.
    clave = cache.key(media["mudo"], 1.0)
    img = cache._cache[clave]
    cache._store(clave, img)
    cache._store(clave, img)
    assert cache.cached_bytes == un_cuadro


def test_una_clave_en_vuelo_no_se_vuelve_a_encolar(qapp, media):
    cache = ThumbCache()
    clave = cache.key(media["mudo"], 2.0)
    cache._inflight.add(clave)                  # el hilo la está sacando ahora
    cache.get(media["mudo"], 2.0)
    assert clave not in cache._pending
    cache._inflight.discard(clave)
    cache.wait()


def test_shutdown_vacia_lo_pendiente_y_cierra_rapido(qapp, media):
    import time
    cache = ThumbCache(max_pending=64)
    for i in range(48):
        cache.get(media["mudo"], i * 0.5)
    t0 = time.monotonic()
    cache.shutdown()
    dt = time.monotonic() - t0
    assert not cache._pending
    assert dt < 0.8, dt
    print(f"cierre con 48 pendientes: {dt * 1000:.0f} ms")


def test_cerrar_la_ventana_apaga_las_miniaturas(qapp):
    from vortex_studio.ui import MainWindow
    w = MainWindow()
    llamadas = []
    original = w.timeline.thumbs.shutdown
    w.timeline.thumbs.shutdown = lambda *a, **k: (llamadas.append(1), original(*a, **k))
    w._dirty = False
    w.close()
    qapp.processEvents()
    w.deleteLater()
    qapp.processEvents()
    assert llamadas


def test_scopes_avisan_vista_reducida(ventana, media):
    from vortex_studio.ui.resolucion import save_scales
    ventana._place_video(media["mudo"])
    ventana.scopes.show()
    ventana.set_preview_resolution(4, 1)
    ventana._playing = True
    ventana._render(0.5)
    assert "reducida" in ventana.scopes.windowTitle()
    ventana._playing = False
    ventana._render(0.5)
    assert ventana.scopes.windowTitle() == "Scopes"
    save_scales(1, 1)

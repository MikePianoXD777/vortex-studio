"""Voz a texto: el JSON de whisper, tiempos de secuencia, editar por texto, subtítulos y el panel."""

import json
import shutil
import threading
import time
from pathlib import Path

import pytest

from vortex_studio.media import transcribe
from vortex_studio.media.encoder import Cancelled
from vortex_studio.model import Clip, Sequence
from vortex_studio.model import transcript as tr
from vortex_studio.model.overlays import Title

EJEMPLO = Path(__file__).parent / "datos" / "whisper_ejemplo.json"
# Lo que dice el ejemplo, con sus tiempos (s): [Música] y los tokens especiales no cuentan.
PALABRAS = ["Hola,", "esto", "es", "una", "prueba.", "Eh,", "o", "sea,", "este...",
            "funciona", "bien."]
EN_6_S = PALABRAS[:-1]      # el video de prueba dura 6 s: «bien.» (5.9–6.3) queda fuera


def transcripcion(fuente="a.mp4") -> transcribe.Transcript:
    return transcribe.parse_whisper_json(EJEMPLO.read_text(encoding="utf-8"), source=fuente)


def secuencia_con(fuente="a.mp4", duracion=7.0):
    """V1 y A1 enlazados, del mismo archivo, más la transcripción de ejemplo."""
    s = Sequence.default()
    v = s.track_named("V1").add(Clip(fuente, 0.0, duracion, link="x"))
    a = s.track_named("A1").add(Clip(fuente, 0.0, duracion, link="x"))
    return s, v, a, {Path(fuente): transcripcion(fuente)}


# --- el JSON de whisper ------------------------------------------------------------------------

def test_lee_las_palabras_con_sus_tiempos():
    t = transcripcion()
    assert [w.text for w in t.words] == PALABRAS
    assert t.language == "es"
    prueba = t.words[4]                       # " prue" + "ba" + "."
    assert (prueba.start, prueba.end) == (1.7, 2.3)
    assert (t.words[0].start, t.words[0].end) == (0.2, 0.6)
    assert all(a.end <= b.start + 1e-9 for a, b in zip(t.words, t.words[1:]))


def test_las_anotaciones_y_los_tokens_especiales_no_son_palabras():
    t = transcripcion()
    textos = " ".join(w.text for w in t.words)
    assert "Música" not in textos and "[_" not in textos and "[" not in textos
    assert all("Música" not in s.text for s in t.segments)


def test_lee_el_json_de_texto_de_ruta_o_diccionario():
    crudo = EJEMPLO.read_text(encoding="utf-8")
    for entrada in (crudo, EJEMPLO, json.loads(crudo)):
        assert len(transcribe.parse_whisper_json(entrada).words) == len(PALABRAS)


def test_una_frase_sin_tokens_por_palabra_tambien_se_parte_en_palabras():
    """Sin `-ml 1` whisper entrega una frase por segmento: las palabras salen igual."""
    ms = lambda a, b: {"offsets": {"from": a, "to": b}}
    datos = {"result": {"language": "en"}, "transcription": [
        {"text": " Hi there", **ms(0, 900), "tokens": [
            {"text": " Hi", "p": 0.9, **ms(0, 300)}, {"text": " the", "p": 0.8, **ms(400, 600)},
            {"text": "re", "p": 0.6, **ms(600, 900)}]}]}
    t = transcribe.parse_whisper_json(datos)
    assert [(w.text, w.start, w.end) for w in t.words] == [("Hi", 0.0, 0.3), ("there", 0.4, 0.9)]


def test_la_transcripcion_va_y_viene_del_cache():
    t = transcripcion()
    otra = transcribe.Transcript.from_dict(json.loads(json.dumps(t.to_dict())))
    assert [(w.text, w.start, w.end) for w in otra.words] == \
        [(w.text, w.start, w.end) for w in t.words]
    assert len(otra.segments) == len(t.segments)


# --- lo que hay en la PC -------------------------------------------------------------------------

def test_sin_whisper_ni_modelo_avisa_que_falta(monkeypatch, tmp_path):
    monkeypatch.setattr(shutil, "which", lambda nombre: None)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    estado = transcribe.availability()
    assert not estado.ok and estado.whisper is None and estado.model is None
    assert "whisper-cli" in estado.message and ".bin" in estado.message
    assert "internet" in estado.message
    with pytest.raises(transcribe.TranscribeUnavailable, match="whisper-cli"):
        transcribe.transcribe_file(tmp_path / "x.wav")


def test_solo_falta_el_modelo(monkeypatch, tmp_path):
    monkeypatch.setattr(shutil, "which", lambda nombre: "/usr/bin/whisper-cli")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    estado = transcribe.availability()
    assert not estado.ok and "whisper-cli" not in estado.message and "modelo" in estado.message


def test_el_modelo_se_busca_en_orden(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    propio = tmp_path / "vortex-studio" / "whisper"
    miku = tmp_path / "vortex" / "miku" / "oido"
    propio.mkdir(parents=True)
    miku.mkdir(parents=True)
    (miku / "miku.bin").write_bytes(b"x")
    assert transcribe.find_model() == miku / "miku.bin"
    (propio / "propio.bin").write_bytes(b"x")
    assert transcribe.find_model() == propio / "propio.bin"
    elegido = tmp_path / "elegido.bin"
    elegido.write_bytes(b"x")
    assert transcribe.find_model(elegido) == elegido
    assert transcribe.find_model(tmp_path / "no-existe.bin") == propio / "propio.bin"


# --- de tiempos del archivo a tiempos de la secuencia ---------------------------------------------

def test_los_tiempos_siguen_el_recorte_y_la_velocidad():
    s = Sequence.default()
    # Usa del archivo de 1.0 s a 2.0 s, al doble de velocidad, desde el segundo 10 de la secuencia.
    clip = s.track_named("A1").add(Clip("a.mp4", 10.0, 0.5, in_point=1.0, speed=2.0))
    palabras = tr.sequence_words(s, {Path("a.mp4"): transcripcion()})
    assert [w.text for w in palabras] == ["esto", "es", "una"]      # 1.0-1.7 s del archivo
    assert palabras[0].start == pytest.approx(10.0)
    assert palabras[0].end == pytest.approx(10.0 + 0.3 / 2)
    assert palabras[2].end == pytest.approx(10.0 + 0.7 / 2)
    assert all(w.clip is clip for w in palabras)


def test_una_palabra_cortada_por_el_recorte_se_recorta_o_no_sale():
    s = Sequence.default()
    s.track_named("A1").add(Clip("a.mp4", 0.0, 0.3, in_point=1.55))   # desde la mitad de «una»
    palabras = tr.sequence_words(s, {Path("a.mp4"): transcripcion()})
    assert [w.text for w in palabras] == ["una"]                      # su mitad está dentro
    assert palabras[0].start == 0.0 and palabras[0].end <= 0.3 + 1e-9


def test_varios_clips_del_mismo_archivo_y_un_clip_mudo_no_estorban():
    s = Sequence.default()
    a = s.track_named("A1")
    a.add(Clip("a.mp4", 0.0, 0.9, in_point=0.0))         # Hola,
    a.add(Clip("a.mp4", 5.0, 1.0, in_point=4.0))         # Eh, o sea, (hasta 5.0 s)
    a.muted = False
    palabras = tr.sequence_words(s, {Path("a.mp4"): transcripcion()})
    assert [w.text for w in palabras] == ["Hola,", "Eh,", "o", "sea,"]
    assert palabras[1].start == pytest.approx(5.0)
    s.track_named("A1").muted = True
    assert tr.sequence_words(s, {Path("a.mp4"): transcripcion()}) == []


def test_sin_transcripcion_no_hay_palabras():
    s, *_ = secuencia_con()
    assert tr.sequence_words(s, {}) == []


def test_los_parrafos_se_parten_en_las_pausas_largas():
    s, v, a, ts = secuencia_con()
    pars = tr.paragraphs(tr.sequence_words(s, ts))
    assert [p.text for p in pars] == ["Hola, esto es una prueba.", "Eh, o sea, este... funciona bien."]


# --- editar por texto --------------------------------------------------------------------------------

def test_eliminar_palabras_corta_video_y_audio_y_cierra_el_hueco():
    s, v, a, ts = secuencia_con()
    palabras = tr.sequence_words(s, ts)
    rangos = tr.word_ranges(palabras, [1, 2, 3], pad=0.0)       # «esto es una»
    assert [(r[1], r[2]) for r in rangos] == [pytest.approx((1.0, 1.7))]
    comando = tr.CutWords(ranges=rangos)
    assert comando.apply(s)
    assert comando.removed == pytest.approx(0.7)
    assert s.duration == pytest.approx(6.3)
    for pista in ("V1", "A1"):                                   # lo enlazado se corta junto
        assert sum(c.duration for c in s.track_named(pista).clips) == pytest.approx(6.3)
    despues = tr.sequence_words(s, ts)
    assert [w.text for w in despues] == [t for t in PALABRAS if t not in ("esto", "es", "una")]
    assert next(w for w in despues if w.text == "prueba.").start == pytest.approx(1.0)


def test_eliminar_con_respiro_abre_un_poco_hacia_el_silencio():
    s, v, a, ts = secuencia_con()
    palabras = tr.sequence_words(s, ts)
    (clip, ini, fin), = tr.word_ranges(palabras, [1, 2, 3], pad=0.06)
    assert ini == pytest.approx(0.94) and fin == pytest.approx(1.7)   # «prueba.» está pegada
    # Con poco hueco, nunca se pasa de la mitad: «es» y «una» están pegadas a «esto».
    (_, ini, fin), = tr.word_ranges(palabras, [2], pad=0.5)
    assert ini == pytest.approx(1.3) and fin == pytest.approx(1.5)


def test_dos_selecciones_separadas_son_dos_cortes_y_se_deshacen_juntos_en_la_ventana(ventana, media):
    ventana.place_media(media["sonoro"])
    fuente = ventana.sequence.track_named("A1").clips[0].source
    dock = ventana.text_panel_dock
    dock.set_transcript(fuente, transcripcion(str(fuente)))
    assert [w.text for w in dock.words] == EN_6_S
    antes = ventana.sequence.duration
    assert dock.delete_words([0, 5]) == 2
    assert ventana.sequence.duration < antes - 0.5
    assert [w.text for w in dock.words] == [p for i, p in enumerate(EN_6_S) if i not in (0, 5)]
    ventana.undo()                                               # un solo Ctrl+Z
    dock.refresh()
    assert ventana.sequence.duration == pytest.approx(antes, abs=0.05)
    assert [w.text for w in dock.words] == EN_6_S


def test_las_muletillas_se_encuentran_y_este_solo_si_se_arrastra():
    s, v, a, ts = secuencia_con()
    palabras = tr.sequence_words(s, ts)
    assert tr.filler_indices(palabras) == [5, 6, 7, 8]           # Eh, / o sea, / este...
    assert [palabras[i].text for i in tr.filler_indices(palabras)] == ["Eh,", "o", "sea,", "este..."]

    # «este libro» sin pausas ni signos es una palabra de verdad.
    s2 = Sequence.default()
    clip = s2.track_named("A1").add(Clip("b.mp4", 0.0, 2.0))
    t = transcribe.Transcript(words=[transcribe.Word("Compré", 0.0, 0.4),
                                     transcribe.Word("este", 0.4, 0.6),
                                     transcribe.Word("libro", 0.6, 1.0)])
    assert tr.filler_indices(tr.sequence_words(s2, {Path("b.mp4"): t})) == []


def test_quitar_muletillas_corta_lo_correcto():
    s, v, a, ts = secuencia_con()
    palabras = tr.sequence_words(s, ts)
    assert tr.CutWords(ranges=tr.word_ranges(palabras, tr.filler_indices(palabras))).apply(s)
    assert [w.text for w in tr.sequence_words(s, ts)] == \
        ["Hola,", "esto", "es", "una", "prueba.", "funciona", "bien."]


def test_quitar_pausas_deja_el_respiro():
    s, v, a, ts = secuencia_con()
    palabras = tr.sequence_words(s, ts)
    rangos = tr.pause_ranges(palabras, min_gap=0.6, keep=0.25)   # solo la de 2.3 s a 4.0 s
    assert len(rangos) == 1
    assert (rangos[0][1], rangos[0][2]) == pytest.approx((2.3 + 0.125, 4.0 - 0.125))
    comando = tr.CutWords(ranges=rangos)
    assert comando.apply(s)
    assert comando.removed == pytest.approx(1.7 - 0.25)
    despues = tr.sequence_words(s, ts)
    prueba, eh = despues[4], despues[5]
    assert eh.start - prueba.end == pytest.approx(0.25)


def test_cortar_en_pista_bloqueada_no_hace_nada():
    s, v, a, ts = secuencia_con()
    s.track_named("A1").locked = True
    palabras = tr.sequence_words(s, ts)
    assert not tr.CutWords(ranges=tr.word_ranges(palabras, [1])).apply(s)
    assert s.duration == pytest.approx(7.0)


def test_video_bloqueado_con_audio_libre_no_corta_nada():
    s, v, a, ts = secuencia_con()
    s.track_named("V1").locked = True
    palabras = tr.sequence_words(s, ts)
    comando = tr.CutWords(ranges=tr.word_ranges(palabras, [1, 2]))
    assert not comando.apply(s)
    assert comando.blocked == "V1"
    assert [(c.start, c.duration) for c in s.track_named("A1").clips] == [(0.0, 7.0)]
    assert [(c.start, c.duration) for c in s.track_named("V1").clips] == [(0.0, 7.0)]


def test_audio_bloqueado_con_video_libre_tampoco_corta(ventana, media):
    ventana.place_media(media["sonoro"])
    fuente = ventana.sequence.track_named("A1").clips[0].source
    dock = ventana.text_panel_dock
    dock.set_transcript(fuente, transcripcion(str(fuente)))
    ventana.sequence.track_named("V1").locked = True
    antes = ventana.sequence.duration
    assert dock.delete_words([1]) == 0
    assert "V1 está bloqueada" in ventana.statusBar().currentMessage()
    assert ventana.sequence.duration == pytest.approx(antes)


def test_una_palabra_partida_entre_dos_clips_se_corta_en_los_dos():
    s = Sequence.default()
    a = s.track_named("A1")
    a.add(Clip("a.mp4", 0.0, 2.1, in_point=0.0))          # «prueba.» (1.7–2.3) cruza el corte
    a.add(Clip("a.mp4", 2.1, 3.9, in_point=2.1))
    ts = {Path("a.mp4"): transcripcion()}
    palabras = tr.sequence_words(s, ts)
    prueba = next(w for w in palabras if w.text == "prueba.")
    assert len(prueba.spill) == 1
    assert tr.CutWords(ranges=tr.word_ranges(palabras, [prueba.index], pad=0.0)).apply(s)
    despues = tr.sequence_words(s, ts)
    assert "prueba." not in [w.text for w in despues]
    # Nada de la palabra queda sonando: ningún clip cubre archivo 1.7–2.3.
    cubierto = [(c.in_point, c.in_point + c.duration) for c in s.track_named("A1").clips]
    assert all(fin <= 1.7 + 1e-6 or ini >= 2.3 - 1e-6 for ini, fin in cubierto)


def test_cerrar_el_panel_no_cancela_la_transcripcion(ventana, media, qapp):
    ventana.place_media(media["sonoro"])
    dock = ventana.text_panel_dock
    soltar = threading.Event()

    def lento(ruta, language, user_model, progress, cancel):
        while not soltar.is_set():
            if cancel():
                raise Cancelled()
            time.sleep(0.01)
        return transcripcion(str(ruta))

    assert dock.transcribe(run=lento)
    dock.close()                                     # la X del panel
    qapp.processEvents()
    assert dock.isHidden() and dock.worker.busy
    soltar.set()
    assert _esperar(qapp, lambda: not dock.worker.busy and dock.words)
    assert dock.isHidden()                           # terminó y avisó sin reabrirse
    assert "Transcripción lista" in ventana.statusBar().currentMessage()


# --- subtítulos -----------------------------------------------------------------------------------------

def palabras_largas(n=60, paso=0.3):
    s = Sequence.default()
    clip = s.track_named("A1").add(Clip("c.mp4", 0.0, n * paso + 1))
    textos = [("palabra%d" % i if i % 7 else "frase%d." % i) for i in range(n)]
    t = transcribe.Transcript(words=[transcribe.Word(x, i * paso, i * paso + 0.2)
                                     for i, x in enumerate(textos)])
    return tr.sequence_words(s, {Path("c.mp4"): t})


@pytest.mark.parametrize("lineas,maximo", [(1, 20), (2, 24), (2, 42), (1, 42)])
def test_los_subtitulos_respetan_los_limites(lineas, maximo):
    opciones = tr.SubtitleOptions(max_chars=maximo, lines=lineas, min_duration=1.0, gap=0.08)
    cues = tr.make_cues(palabras_largas(), opciones)
    assert len(cues) > 3
    for c in cues:
        renglones = c.text.split("\n")
        assert len(renglones) <= lineas
        assert all(len(r) <= maximo for r in renglones), c.text
    for a, b in zip(cues, cues[1:]):
        assert b.start - a.end >= 0.08 - 1e-9                    # separación respetada, nunca se encimen
        # La duración mínima solo cede ante la separación con el siguiente.
        assert a.end - a.start >= 1.0 - 1e-9 or b.start - a.end == pytest.approx(0.08)
    assert cues[-1].end - cues[-1].start >= 1.0 - 1e-9
    texto = " ".join(c.text.replace("\n", " ") for c in cues)
    assert texto == " ".join(w.text for w in palabras_largas())     # no se pierde ni sobra nada


def test_la_duracion_minima_se_estira_si_hay_espacio():
    s = Sequence.default()
    s.track_named("A1").add(Clip("c.mp4", 0.0, 20.0))
    t = transcribe.Transcript(words=[transcribe.Word("Hola", 0.0, 0.3),
                                     transcribe.Word("adiós", 5.0, 5.3)])
    cues = tr.make_cues(tr.sequence_words(s, {Path("c.mp4"): t}),
                        tr.SubtitleOptions(min_duration=1.2, gap=0.1))
    assert [(c.start, c.end) for c in cues] == [pytest.approx((0.0, 1.2)), pytest.approx((5.0, 6.2))]


def test_la_separacion_gana_a_la_duracion_minima():
    s = Sequence.default()
    s.track_named("A1").add(Clip("c.mp4", 0.0, 20.0))
    t = transcribe.Transcript(words=[transcribe.Word("Uno.", 0.0, 0.2),
                                     transcribe.Word("Dos", 0.9, 1.1)])
    cues = tr.make_cues(tr.sequence_words(s, {Path("c.mp4"): t}),
                        tr.SubtitleOptions(min_duration=2.0, gap=0.1, pause=0.5))
    assert len(cues) == 2 and cues[0].end == pytest.approx(0.8)  # 0.9 - 0.1 de separación


def test_dos_lineas_se_balancean():
    assert tr.split_lines("uno dos tres cuatro", 12, 2) == "uno dos\ntres cuatro"
    assert tr.split_lines("corto", 12, 2) == "corto"
    assert "\n" not in tr.split_lines("uno dos tres cuatro", 12, 1)


def test_crear_subtitulos_los_pone_como_textos_de_subtitulo():
    s, v, a, ts = secuencia_con()
    cues = tr.make_cues(tr.sequence_words(s, ts), tr.SubtitleOptions(max_chars=30, lines=1))
    comando = tr.AddSubtitles(cues=cues)
    assert comando.apply(s)
    pista = s.text_tracks()[0]
    assert pista is comando.track and len(pista.clips) == len(cues) == len(comando.created)
    for titulo, cue in zip(pista.clips, cues):
        assert isinstance(titulo, Title) and titulo.text == cue.text
        assert (titulo.x, titulo.y, titulo.size, titulo.bold) == (0.50, 0.88, 0.06, False)
        assert titulo.start == pytest.approx(cue.start)


def test_subtitulos_en_otra_pista_si_la_primera_esta_ocupada():
    s, v, a, ts = secuencia_con()
    cues = tr.make_cues(tr.sequence_words(s, ts))
    assert tr.AddSubtitles(cues=cues).apply(s)
    assert tr.AddSubtitles(cues=cues).apply(s)
    assert len(s.text_tracks()) == 2 and all(p.clips for p in s.text_tracks())


# --- el panel en la ventana ------------------------------------------------------------------------------

@pytest.fixture
def panel(ventana, media):
    ventana.place_media(media["sonoro"])
    fuente = ventana.sequence.track_named("A1").clips[0].source
    dock = ventana.text_panel_dock
    dock.show()
    dock.set_transcript(fuente, transcripcion(str(fuente)))
    return dock


def test_el_panel_tiene_las_dos_pestanas_y_muestra_la_transcripcion(panel):
    assert [panel.tabs.tabText(i) for i in range(2)] == ["Transcripción", "Subtítulos"]
    texto = panel.view.toPlainText()
    assert "Hola, esto es una prueba." in texto and "este... funciona" in texto
    assert panel.stack.currentIndex() == 1
    assert len(panel.view.word_spans) == len(EN_6_S)


def test_clic_en_una_palabra_lleva_el_playhead(panel, ventana):
    a, b = panel.view.word_spans[5]
    panel.view.word_clicked.emit(panel.view.word_at(a + 1))
    assert ventana.timeline.playhead == pytest.approx(4.0, abs=0.05)


def test_la_palabra_que_suena_se_resalta(panel, ventana):
    ventana._seek(1.6)
    panel._poll()
    assert panel._current == 3 and panel.words[panel._current].text == "una"
    assert panel.view.extraSelections()
    ventana._seek(3.0)                       # en el hueco de la [Música]
    panel._poll()
    assert panel._current == -1


def test_el_buscador_cuenta_y_salta(panel, ventana):
    panel.search.setText("eh o sea")        # frase de tres palabras, sin importar mayúsculas ni comas
    assert panel.match_label.text() == "1 coincidencia"
    assert panel.find_next() == 5
    assert ventana.timeline.playhead == pytest.approx(4.0, abs=0.05)
    panel.search.setText("zzz")
    assert panel.match_label.text() == "Sin resultados" and panel.find_next() == -1


def test_seleccionar_y_eliminar_corta_y_se_deshace(panel, ventana):
    from PySide6.QtGui import QTextCursor

    a = panel.view.word_spans[1][0]
    b = panel.view.word_spans[3][1]
    cursor = panel.view.textCursor()
    cursor.setPosition(a)
    cursor.setPosition(b, QTextCursor.KeepAnchor)
    panel.view.setTextCursor(cursor)
    assert panel.selected_indices() == [1, 2, 3]
    antes = ventana.sequence.duration
    assert panel.delete_selection() == 1
    assert ventana.sequence.duration == pytest.approx(antes - 0.76, abs=0.05)
    assert "esto" not in panel.view.toPlainText()
    ventana.undo()
    panel.refresh()
    assert "esto es una" in panel.view.toPlainText()
    assert ventana.sequence.duration == pytest.approx(antes, abs=0.05)


def test_quitar_muletillas_y_pausas_desde_el_panel(panel, ventana):
    antes = ventana.sequence.duration
    assert panel.remove_pauses(0.6) == 1
    assert ventana.sequence.duration < antes - 1.0
    assert panel.remove_fillers() == 1
    assert "Eh," not in panel.view.toPlainText()
    assert panel.remove_fillers() == 0
    assert "No se encontraron muletillas" in ventana.statusBar().currentMessage()


def test_crear_subtitulos_desde_el_panel(panel, ventana):
    panel.sub_chars.setValue(25)
    panel.sub_lines.setCurrentIndex(1)       # 1 línea
    n = panel.create_subtitles()
    assert n >= 2
    pista = ventana.sequence.text_tracks()[0]
    assert len(pista.clips) == n and all(len(t.text) <= 25 for t in pista.clips)
    assert panel.sub_list.count() == n
    assert panel.tabs.currentIndex() == 1
    ventana.undo()
    assert not any(p.clips for p in ventana.sequence.text_tracks())


def test_sin_whisper_el_panel_avisa_y_no_se_rompe(ventana, media, monkeypatch):
    ventana.place_media(media["sonoro"])
    monkeypatch.setattr(transcribe, "availability", lambda modelo=None: transcribe.Availability(
        False, None, None, "Para pasar la voz a texto en tu PC falta el programa «whisper-cli»."))
    dock = ventana.text_panel_dock
    assert dock.transcribe() is False
    assert "whisper-cli" in dock.empty.text() and dock.stack.currentIndex() == 0
    assert not dock.worker.busy and dock.transcribe_button.isEnabled()


def _esperar(qapp, condicion, segundos=10.0):
    fin = time.monotonic() + segundos
    while time.monotonic() < fin and not condicion():
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    return condicion()


def test_transcribir_en_segundo_plano_con_progreso(ventana, media, qapp):
    ventana.place_media(media["sonoro"])
    dock = ventana.text_panel_dock
    avances = []
    dock.worker.progress.connect(lambda f, n: avances.append(f))

    def falso(ruta, language, user_model, progress, cancel):
        for n in range(1, 5):
            assert progress(n, 4)
        return transcripcion(str(ruta))

    assert dock.transcribe(run=falso)
    assert dock.progress_row.isVisible() or not dock.worker.busy
    assert _esperar(qapp, lambda: not dock.worker.busy and dock.words)
    assert [w.text for w in dock.words] == EN_6_S
    assert avances and avances[-1] == pytest.approx(1.0)
    assert dock.transcribe_button.isEnabled() and dock.progress_row.isHidden()


def test_cancelar_detiene_la_transcripcion(ventana, media, qapp):
    ventana.place_media(media["sonoro"])
    dock = ventana.text_panel_dock
    arranco = threading.Event()

    def lento(ruta, language, user_model, progress, cancel):
        arranco.set()
        while True:
            if not progress(1, 100) or cancel():
                raise Cancelled()
            time.sleep(0.01)

    assert dock.transcribe(run=lento)
    assert arranco.wait(5)
    dock.cancel_button.click()
    assert _esperar(qapp, lambda: not dock.worker.busy)
    assert not dock.words and dock.transcribe_button.isEnabled()
    assert "cancelada" in ventana.statusBar().currentMessage()


def test_un_error_de_whisper_sale_como_aviso(ventana, media, qapp):
    ventana.place_media(media["sonoro"])
    dock = ventana.text_panel_dock

    def roto(ruta, **kw):
        raise transcribe.TranscribeError("whisper-cli no pudo transcribir (código 1).")

    assert dock.transcribe(run=roto)
    assert _esperar(qapp, lambda: not dock.worker.busy)
    assert "no pudo transcribir" in dock.empty.text()


# --- con whisper de verdad (solo si está en la PC) --------------------------------------------------------

REAL = transcribe.availability()
requiere_whisper = pytest.mark.skipif(not REAL.ok, reason="hace falta whisper-cli y un modelo")


@pytest.fixture(scope="module")
def tono(tmp_path_factory):
    if shutil.which("ffmpeg") is None:
        pytest.skip("hace falta ffmpeg")
    import subprocess
    ruta = tmp_path_factory.mktemp("voz") / "tono.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "sine=f=200:d=3,tremolo=f=4:d=0.9", "-ar", "44100", "-ac", "2", str(ruta)],
                   check=True)
    return ruta


@requiere_whisper
def test_whisper_real_corre_y_su_json_se_lee(tono, tmp_path):
    """Sin voz (no hay un sintetizador en la PC): comprueba que todo el camino corre,
    con el audio pasado a 16 kHz, el modelo real, el progreso y la caché."""
    avances = []
    t = transcribe.transcribe_file(tono, language="es", threads=4, cache_dir=tmp_path,
                                   progress=lambda a, b: (avances.append(a), True)[1])
    assert isinstance(t, transcribe.Transcript) and t.language == "es"
    assert avances[0] == 0 and avances[-1] == 100 and avances == sorted(avances)
    assert len(list(tmp_path.glob("*.json"))) == 1
    otra = transcribe.transcribe_file(tono, language="es", cache_dir=tmp_path)   # sale de la caché
    assert [w.text for w in otra.words] == [w.text for w in t.words]


@requiere_whisper
def test_el_audio_se_extrae_a_16khz_mono(tono, tmp_path):
    import wave
    salida = tmp_path / "a.wav"
    segundos = transcribe.extract_wav(tono, salida)
    assert segundos == pytest.approx(3.0, abs=0.1)
    with wave.open(str(salida)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
    recorte = tmp_path / "r.wav"
    assert transcribe.extract_wav(tono, recorte, start=1.0, duration=1.0) == pytest.approx(1.0, abs=0.02)


@requiere_whisper
def test_cancelar_mata_el_proceso_de_whisper(tono, tmp_path):
    wav = tmp_path / "a.wav"
    transcribe.extract_wav(tono, wav)
    orden = transcribe.whisper_command(REAL.whisper, REAL.model, wav, tmp_path / "s", "es", 4)
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        transcribe.run_whisper(orden, tmp_path / "s", cancel=lambda: time.monotonic() - t0 > 0.3)
    assert time.monotonic() - t0 < 5


def test_cancelar_atiende_aunque_el_proceso_no_escriba_nada(tmp_path):
    script = tmp_path / "mudo.sh"
    script.write_text("#!/bin/sh\nprintf 'sin salto de linea' >&2\nsleep 30\n")
    script.chmod(0o755)
    t0 = time.monotonic()
    with pytest.raises(Cancelled):
        transcribe.run_whisper([str(script)], tmp_path / "s",
                               cancel=lambda: time.monotonic() - t0 > 0.3)
    assert time.monotonic() - t0 < 3

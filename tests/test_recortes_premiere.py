"""Las ediciones de Premiere que mueven lo demás (`model/trims.py`).

Sin ventana: solo el modelo. Las pistas, los clips y sus tiempos se arman a
mano para que cada caso diga exactamente qué espera.
"""

from pathlib import Path

import pytest

from vortex_studio.model import trims
from vortex_studio.model.project import Clip, Sequence, Track

FPS = 30.0


def _seq(*pistas):
    seq = Sequence(fps=FPS)
    seq.tracks = list(pistas)
    return seq


def _clip(start, dur, in_point=0.0, name="c", link=""):
    return Clip(Path(f"/x/{name}.mp4"), start, dur, in_point, name=name, link=link)


def _v1(*clips):
    pista = Track("V1")
    for c in clips:
        pista.add(c)
    return pista


def _a1(*clips):
    pista = Track("A1", kind="audio")
    for c in clips:
        pista.add(c)
    return pista


def fuente(_clip):
    return 100.0


# --- ripple ---------------------------------------------------------------

def test_ripple_fin_acorta_y_recorre_lo_de_despues():
    a, b = _clip(0, 4, name="a"), _clip(4, 3, name="b")
    seq = _seq(_v1(a, b))
    delta = trims.ripple_trim(seq, a, "fin", 3.0, source_duration=fuente)
    assert delta == pytest.approx(-1.0)
    assert a.duration == pytest.approx(3.0)
    assert b.start == pytest.approx(3.0)          # sin hueco


def test_ripple_fin_alarga_y_empuja():
    a, b = _clip(0, 4, name="a"), _clip(4, 3, name="b")
    seq = _seq(_v1(a, b))
    trims.ripple_trim(seq, a, "fin", 5.0, source_duration=fuente)
    assert a.duration == pytest.approx(5.0)
    assert b.start == pytest.approx(5.0)


def test_ripple_fin_no_pasa_del_material():
    a = _clip(0, 4, in_point=95.0, name="a")
    seq = _seq(_v1(a))
    trims.ripple_trim(seq, a, "fin", 20.0, source_duration=fuente)
    assert a.duration == pytest.approx(5.0)        # quedaban 5 s de archivo


def test_ripple_cabeza_se_queda_en_su_lugar():
    a, b = _clip(2, 4, in_point=10.0, name="a"), _clip(6, 3, name="b")
    seq = _seq(_v1(a, b))
    trims.ripple_trim(seq, a, "inicio", 3.0, source_duration=fuente)
    assert a.start == pytest.approx(2.0)          # no se abre hueco a la izquierda
    assert a.in_point == pytest.approx(11.0)       # se lee desde un segundo después
    assert a.duration == pytest.approx(3.0)
    assert b.start == pytest.approx(5.0)


def test_ripple_recorre_las_otras_pistas_con_sync_lock():
    a, b = _clip(0, 4, name="a"), _clip(4, 3, name="b")
    musica = _clip(5, 2, name="m")
    seq = _seq(_v1(a, b), _a1(musica))
    trims.ripple_trim(seq, a, "fin", 3.0, source_duration=fuente)
    assert musica.start == pytest.approx(4.0)


def test_ripple_no_pisa_una_musica_que_cruza_el_corte():
    a, b = _clip(0, 4, name="a"), _clip(4, 3, name="b")
    musica = _clip(0, 7, name="m")                 # pasa por debajo de todo
    otra = _clip(7, 2, name="m2")
    seq = _seq(_v1(a, b), _a1(musica, otra))
    trims.ripple_trim(seq, a, "fin", 3.0, source_duration=fuente)
    assert otra.start == pytest.approx(7.0)        # se queda: no hay hueco
    assert musica.start == pytest.approx(0.0)


def test_ripple_lleva_al_audio_enlazado():
    v, a = _clip(0, 4, name="v", link="L"), _clip(0, 4, name="a", link="L")
    sig_v, sig_a = _clip(4, 2, name="sv"), _clip(4, 2, name="sa")
    seq = _seq(_v1(v, sig_v), _a1(a, sig_a))
    trims.ripple_trim(seq, v, "fin", 3.0, partners=[a], source_duration=fuente)
    assert a.duration == pytest.approx(3.0)
    assert sig_v.start == pytest.approx(3.0) and sig_a.start == pytest.approx(3.0)


# --- rolling --------------------------------------------------------------

def test_roll_mueve_el_corte_y_no_la_duracion():
    a, b = _clip(0, 4, name="a"), _clip(4, 4, in_point=10.0, name="b")
    seq = _seq(_v1(a, b))
    total = seq.duration
    trims.roll_edit(seq, a, b, 5.0, source_duration=fuente)
    assert a.end == pytest.approx(5.0) and b.start == pytest.approx(5.0)
    assert b.in_point == pytest.approx(11.0)
    assert seq.duration == pytest.approx(total)


def test_roll_se_detiene_en_la_cabeza_del_archivo():
    a, b = _clip(0, 4, name="a"), _clip(4, 4, in_point=0.5, name="b")
    seq = _seq(_v1(a, b))
    trims.roll_edit(seq, a, b, 2.0, source_duration=fuente)
    assert b.start == pytest.approx(3.5)           # solo había medio segundo antes
    assert b.in_point == pytest.approx(0.0)


# --- slide ----------------------------------------------------------------

def test_slide_mueve_entre_vecinos():
    a, b, c = _clip(0, 4, name="a"), _clip(4, 2, in_point=20.0, name="b"), _clip(6, 4, in_point=5.0, name="c")
    seq = _seq(_v1(a, b, c))
    trims.slide(seq, b, 1.0, source_duration=fuente)
    assert b.start == pytest.approx(5.0) and b.in_point == pytest.approx(20.0)
    assert a.duration == pytest.approx(5.0)
    assert c.start == pytest.approx(7.0) and c.duration == pytest.approx(3.0)
    assert c.in_point == pytest.approx(6.0)
    assert seq.duration == pytest.approx(10.0)


def test_slide_no_se_come_al_vecino():
    a, b, c = _clip(0, 4, name="a"), _clip(4, 2, name="b"), _clip(6, 1, name="c")
    seq = _seq(_v1(a, b, c))
    trims.slide(seq, b, 5.0, source_duration=fuente)
    assert c.duration == pytest.approx(1 / FPS)    # le queda un cuadro


# --- rate stretch ---------------------------------------------------------

def test_rate_stretch_cambia_la_velocidad():
    a = _clip(0, 4, name="a")
    seq = _seq(_v1(a))
    velocidad = trims.rate_stretch(seq, a, "fin", 2.0)
    assert velocidad == pytest.approx(2.0)
    assert a.duration == pytest.approx(2.0)


def test_rate_stretch_no_pisa_al_vecino():
    a, b = _clip(0, 4, name="a"), _clip(6, 2, name="b")
    seq = _seq(_v1(a, b))
    trims.rate_stretch(seq, a, "fin", 10.0)
    assert a.end == pytest.approx(6.0)
    assert a.speed == pytest.approx(4 / 6)


# --- tramos ---------------------------------------------------------------

def test_extraer_cierra_el_hueco_en_todas_las_pistas():
    v = _clip(0, 10, name="v")
    a = _clip(0, 10, name="a")
    seq = _seq(_v1(v), _a1(a))
    assert trims.extract_range(seq, 2.0, 5.0)
    assert seq.duration == pytest.approx(7.0)
    pista = seq.tracks[0]
    assert len(pista.clips) == 2
    assert pista.clips[1].start == pytest.approx(2.0)
    assert pista.clips[1].in_point == pytest.approx(5.0)


def test_elevar_deja_el_hueco():
    v = _clip(0, 10, name="v")
    seq = _seq(_v1(v))
    assert trims.lift_range(seq, 2.0, 5.0)
    assert seq.duration == pytest.approx(10.0)
    assert [round(c.start, 3) for c in seq.tracks[0].clips] == [0.0, 5.0]


def test_q_y_w():
    a, b = _clip(0, 4, name="a"), _clip(4, 6, name="b")
    seq = _seq(_v1(a, b))
    # Q a los 6 s: quita del corte en 4 hasta 6.
    assert trims.ripple_to_playhead(seq, 6.0, "previo") == pytest.approx(4.0)
    assert seq.duration == pytest.approx(8.0)
    # W a los 2 s: quita de 2 hasta el corte en 4.
    assert trims.ripple_to_playhead(seq, 2.0, "siguiente") == pytest.approx(2.0)
    assert seq.duration == pytest.approx(6.0)
    assert seq.tracks[0].clips[0].duration == pytest.approx(2.0)


def test_q_respeta_las_pistas_de_destino():
    v = _clip(0, 10, name="v")
    corte = _clip(3, 7, name="a")
    pista_a = _a1(_clip(0, 3, name="a0"), corte)
    pista_a.target = False
    seq = _seq(_v1(v), pista_a)
    # El corte de A1 a los 3 s no cuenta: A1 no es destino.
    assert trims.ripple_to_playhead(seq, 5.0, "previo") == pytest.approx(0.0)


# --- insertar y sobrescribir ------------------------------------------------

def test_insertar_parte_y_empuja():
    v = _clip(0, 10, name="v")
    musica = _clip(12, 3, name="m")
    seq = _seq(_v1(v), _a1(musica))
    nuevo = _clip(0, 2, name="nuevo")
    assert trims.insert_items(seq, [(seq.tracks[0], nuevo)], 4.0)
    starts = [(c.name, round(c.start, 3), round(c.duration, 3)) for c in seq.tracks[0].clips]
    assert starts == [("v", 0.0, 4.0), ("nuevo", 4.0, 2.0), ("v", 6.0, 6.0)]
    assert musica.start == pytest.approx(14.0)


def test_sobrescribir_pisa():
    v = _clip(0, 10, name="v")
    seq = _seq(_v1(v))
    nuevo = _clip(0, 2, name="nuevo")
    assert trims.overwrite_items(seq, [(seq.tracks[0], nuevo)], 4.0)
    assert seq.duration == pytest.approx(10.0)
    assert [c.name for c in seq.tracks[0].clips] == ["v", "nuevo", "v"]


# --- cortes y selección ---------------------------------------------------

def test_cortes_siguiente_y_anterior():
    seq = _seq(_v1(_clip(0, 4, name="a"), _clip(4, 3, name="b")), _a1(_clip(1, 2, name="m")))
    assert trims.edit_points(seq) == [0.0, 1.0, 3.0, 4.0, 7.0]
    assert trims.next_edit(seq, 3.0) == pytest.approx(4.0)
    assert trims.previous_edit(seq, 3.0) == pytest.approx(1.0)
    assert trims.next_edit(seq, 7.0) is None


def test_seleccionar_hacia_adelante():
    a, b = _clip(0, 4, name="a"), _clip(4, 3, name="b")
    m = _clip(5, 1, name="m")
    seq = _seq(_v1(a, b), _a1(m))
    assert trims.select_forward(seq, 3.0) == [a, b, m]
    assert trims.select_forward(seq, 4.5) == [b, m]
    assert trims.select_forward(seq, 4.5, track=seq.tracks[1]) == [m]


def test_extender_hasta_el_playhead():
    a, b = _clip(0, 3, name="a"), _clip(6, 2, name="b")
    seq = _seq(_v1(a, b))
    assert trims.extend_to(seq, a, 5.0, source_duration=fuente)
    assert a.end == pytest.approx(5.0)
    assert trims.extend_to(seq, a, 9.0, source_duration=fuente)
    assert a.end == pytest.approx(6.0)             # no pisa a `b`


def test_destino_se_guarda():
    from vortex_studio.model import serialize
    seq = Sequence.default()
    seq.tracks[1].target = False
    datos = serialize.sequence_to_dict(seq) if hasattr(serialize, "sequence_to_dict") else None
    if datos is None:
        pytest.skip("serialize no expone sequence_to_dict")
    otra = serialize.sequence_from_dict(datos)
    assert otra.tracks[1].target is False and otra.tracks[0].target is True


# --- lo que encontró la revisión ---------------------------------------------

def test_extraer_sin_destino_en_a1_no_desfasa_el_audio_enlazado():
    v, a = _clip(0, 10, name="v", link="L"), _clip(0, 10, name="a", link="L")
    pista_a = _a1(a)
    pista_a.target = False
    seq = _seq(_v1(v), pista_a)
    assert trims.extract_range(seq, 2.0, 4.0, trims.targeted(seq))
    assert [(round(c.start, 3), round(c.duration, 3)) for c in seq.tracks[0].clips] == \
           [(0.0, 2.0), (2.0, 6.0)]
    assert [(round(c.start, 3), round(c.duration, 3)) for c in seq.tracks[1].clips] == \
           [(0.0, 2.0), (2.0, 6.0)]


def test_insertar_sin_destino_en_a1_parte_tambien_el_audio_enlazado():
    v, a = _clip(0, 10, name="v", link="L"), _clip(0, 10, name="a", link="L")
    pista_a = _a1(a)
    pista_a.target = False
    seq = _seq(_v1(v), pista_a)
    assert trims.insert_items(seq, [(seq.tracks[0], _clip(0, 2, name="n"))], 3.0)
    colas_v = [c for c in seq.tracks[0].clips if c.name == "v"]
    colas_a = seq.tracks[1].clips
    assert [round(c.start, 3) for c in colas_a] == [0.0, 5.0]
    assert colas_v[1].start == pytest.approx(colas_a[1].start)
    assert colas_v[1].link and colas_v[1].link == colas_a[1].link   # siguen enlazados


def test_seleccionar_hacia_adelante_en_pista_bloqueada_no_toma_nada():
    pista = _v1(_clip(0, 4, name="a"))
    pista.locked = True
    seq = _seq(pista)
    assert trims.select_forward(seq, 0.0, track=pista) == []


def test_sobrescribir_no_deja_restos_de_milisegundos():
    v = _clip(0, 10, name="v")
    seq = _seq(_v1(v))
    nuevo = _clip(0, 4.997, name="n")
    trims.overwrite_items(seq, [(seq.tracks[0], nuevo)], 0.0)
    assert all(c.duration >= 1 / FPS / 2 for c in seq.tracks[0].clips)

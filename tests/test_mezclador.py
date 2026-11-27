"""Mezclador de pistas: fader en dB, paneo, M/S, Master, medidor por pista y Ganancia de audio."""

import math
import shutil
import subprocess

import av
import numpy as np
import pytest

from vortex_studio.media import gain
from vortex_studio.media.audio import RATE
from vortex_studio.media.encoder import export_audio
from vortex_studio.media.mixer import AudioMixer
from vortex_studio.media.strips import LevelTap
from vortex_studio.model import Clip, Sequence, Track
from vortex_studio.model.serialize import sequence_from_dict, sequence_to_dict
from vortex_studio.model.strips import db_to_gain, pan_gains

FFMPEG = shutil.which("ffmpeg")
MONO = 10 ** (-3 / 20)      # el WAV mono se sube a estéreo con −3 dB por canal


@pytest.fixture(scope="module")
def tonos(tmp_path_factory):
    if FFMPEG is None:
        pytest.skip("hace falta ffmpeg")
    tmp = tmp_path_factory.mktemp("mezclador")
    salida = {}
    for nombre, amp, hz in (("a", 0.4, 440), ("b", 0.2, 660), ("pico", 0.25, 330)):
        ruta = tmp / f"{nombre}.wav"
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"aevalsrc='{amp}*sin(2*PI*{hz}*t)':d=3:s=48000", "-ac", "2", str(ruta)],
                       check=True)
        salida[nombre] = ruta
    return salida


def secuencia(*fuentes, duracion=2.0):
    """Una secuencia con una pista de audio por cada fuente."""
    seq = Sequence()
    seq.tracks = [Track(f"A{i + 1}", kind="audio",
                        clips=[Clip(source=ruta, start=0.0, duration=duracion)])
                  for i, ruta in enumerate(fuentes)]
    return seq


def mezclar(seq, fmt="fltp", **extra):
    opciones = seq.audio_mix_options()
    opciones.update(extra)
    clips = seq.audio_clips()
    marcos = list(AudioMixer(clips, fmt=fmt, **opciones).stream(0.0, 2.0))
    return marcos


def canales(marcos):
    """(izq, der) como flotantes, venga el formato que venga."""
    partes = []
    for f in marcos:
        a = f.to_ndarray()
        if f.format.is_planar:
            partes.append(a.astype(np.float64))
        else:
            partes.append(a.reshape(-1, 2).T.astype(np.float64))
    x = np.concatenate(partes, axis=1)
    return x / 32768.0 if np.issubdtype(marcos[0].to_ndarray().dtype, np.integer) else x


def rms_db(x):
    r = float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))
    return -math.inf if r <= 1e-9 else 20 * math.log10(r)


# --- fader y paneo -----------------------------------------------------------

def test_los_dB_del_fader_son_lineales_y_menos_infinito_calla():
    assert db_to_gain(0.0) == 1.0
    assert db_to_gain(-6.0) == pytest.approx(0.501, abs=0.001)
    assert db_to_gain(6.0) == pytest.approx(1.995, abs=0.001)
    assert db_to_gain(-60.0) == 0.0 and db_to_gain(-200.0) == 0.0
    assert db_to_gain(30.0) == db_to_gain(6.0)          # tope de +6


def test_el_paneo_es_balance():
    assert pan_gains(0.0) == (1.0, 1.0)
    assert pan_gains(-1.0) == (1.0, 0.0)
    assert pan_gains(1.0) == (0.0, 1.0)
    assert pan_gains(-0.5) == (1.0, 0.5)


def test_el_fader_en_menos_6_baja_la_mezcla_6_dB(tonos):
    base = canales(mezclar(secuencia(tonos["a"])))
    seq = secuencia(tonos["a"])
    seq.tracks[0].volume_db = -6.0
    bajo = canales(mezclar(seq))
    assert rms_db(bajo) - rms_db(base) == pytest.approx(-6.0, abs=0.05)


def test_el_fader_solo_afecta_a_su_pista(tonos):
    seq = secuencia(tonos["a"], tonos["b"])
    base = canales(mezclar(seq))
    seq.tracks[0].volume_db = -60.0         # −∞: la pista A calla
    solo_b = canales(mezclar(seq))
    puro_b = canales(mezclar(secuencia(tonos["b"])))
    assert rms_db(solo_b) == pytest.approx(rms_db(puro_b), abs=0.05)
    assert rms_db(base) > rms_db(solo_b) + 1.0


def test_el_paneo_a_la_izquierda_deja_el_derecho_en_silencio(tonos):
    seq = secuencia(tonos["a"])
    seq.tracks[0].pan = -1.0
    x = canales(mezclar(seq))
    assert np.max(np.abs(x[1])) == 0.0
    base = canales(mezclar(secuencia(tonos["a"])))
    assert rms_db(x[0]) == pytest.approx(rms_db(base[0]), abs=0.05)
    seq.tracks[0].pan = 1.0
    x = canales(mezclar(seq))
    assert np.max(np.abs(x[0])) == 0.0 and np.max(np.abs(x[1])) > 0.1


def test_dos_clips_de_la_misma_pista_en_carriles_distintos_llevan_el_mismo_fader(tonos):
    """Los carriles no son pistas: el fader va por clip, según la pista de donde viene."""
    seq = Sequence()
    seq.tracks = [Track("A1", kind="audio", clips=[
        Clip(source=tonos["a"], start=0.0, duration=2.0),
        Clip(source=tonos["b"], start=0.0, duration=2.0)])]      # encimados: 2 carriles
    base = canales(mezclar(seq))
    seq.tracks[0].volume_db = -6.0
    bajo = canales(mezclar(seq))
    assert rms_db(bajo) - rms_db(base) == pytest.approx(-6.0, abs=0.05)


def test_mute_y_solo_dejan_las_pistas_correctas(tonos):
    seq = secuencia(tonos["a"], tonos["b"])
    seq.tracks[0].muted = True
    assert rms_db(canales(mezclar(seq))) == pytest.approx(
        rms_db(canales(mezclar(secuencia(tonos["b"])))), abs=0.05)
    seq.tracks[0].muted = False
    seq.tracks[1].solo = True
    assert rms_db(canales(mezclar(seq))) == pytest.approx(
        rms_db(canales(mezclar(secuencia(tonos["b"])))), abs=0.05)
    seq.tracks[1].muted = True              # silenciar gana sobre solo
    assert seq.audio_clips() == []


def test_el_master_baja_toda_la_mezcla(tonos):
    seq = secuencia(tonos["a"], tonos["b"])
    base = canales(mezclar(seq))
    seq.master_db = -6.0
    bajo = canales(mezclar(seq))
    assert rms_db(bajo) - rms_db(base) == pytest.approx(-6.0, abs=0.05)


def test_el_master_va_antes_del_limitador(tonos):
    """Un Master a +6 en una mezcla fuerte no recorta: lo agarra el limitador."""
    seq = secuencia(tonos["a"], tonos["a"], tonos["a"])
    seq.master_db = 6.0
    x = canales(mezclar(seq))
    assert np.max(np.abs(x)) <= 10 ** (-0.3 / 20) + 1e-4


# --- igual al oír que al exportar ---------------------------------------------

def test_se_oye_igual_que_sale_al_exportar(tonos, tmp_path):
    seq = secuencia(tonos["a"], tonos["b"])
    seq.tracks[0].volume_db = -4.0
    seq.tracks[0].pan = -0.6
    seq.tracks[1].volume_db = 2.0
    seq.master_db = -3.0
    oido = canales(mezclar(seq, fmt="s16"))              # lo que oye el play
    salida = canales(mezclar(seq, fmt="fltp"))           # lo que va al exportar
    n = min(oido.shape[1], salida.shape[1])
    assert rms_db(oido[0, :n]) == pytest.approx(rms_db(salida[0, :n]), abs=0.05)
    assert rms_db(oido[1, :n]) == pytest.approx(rms_db(salida[1, :n]), abs=0.05)

    # Y el archivo de verdad: el AAC conserva el balance y el nivel (±1 dB).
    ruta = tmp_path / "mezcla.m4a"
    opciones = seq.audio_mix_options()
    export_audio(ruta, AudioMixer(seq.audio_clips(), **opciones).stream(0.0, 2.0), 2.0)
    con = av.open(str(ruta))
    pcm = np.concatenate([f.to_ndarray().astype(np.float64)
                          for f in con.decode(audio=0)], axis=-1)
    con.close()
    pcm = pcm.reshape(-1, 2).T if pcm.shape[0] == 1 else pcm
    medio = pcm[:, 4800:-4800]
    esperado = salida[:, 4800:medio.shape[1] + 4800]
    assert rms_db(medio[0]) == pytest.approx(rms_db(esperado[0]), abs=1.0)
    assert rms_db(medio[1]) == pytest.approx(rms_db(esperado[1]), abs=1.0)


# --- guardado -------------------------------------------------------------------

def test_guardado_de_ida_y_vuelta(tonos):
    seq = secuencia(tonos["a"], tonos["b"])
    seq.tracks[0].volume_db, seq.tracks[0].pan = -7.5, 0.4
    seq.tracks[1].volume_db = 3.0
    seq.master_db = -2.0
    vuelta = sequence_from_dict(sequence_to_dict(seq))
    assert [(t.volume_db, t.pan) for t in vuelta.tracks] == [(-7.5, 0.4), (3.0, 0.0)]
    assert vuelta.master_db == -2.0


def test_un_proyecto_viejo_abre_con_los_valores_de_siempre(tonos):
    datos = sequence_to_dict(secuencia(tonos["a"]))
    for pista in datos["tracks"]:
        pista.pop("volume_db"), pista.pop("pan")
    datos.pop("master_db")
    vieja = sequence_from_dict(datos)
    assert vieja.tracks[0].volume_db == 0.0 and vieja.tracks[0].pan == 0.0
    assert vieja.master_db == 0.0
    opciones = vieja.audio_mix_options()
    assert all(s.gain == 1.0 and s.pan == 0.0 for s in opciones["strips"].values())


def test_valores_corruptos_no_tumban_la_carga(tonos):
    datos = sequence_to_dict(secuencia(tonos["a"]))
    datos["tracks"][0]["volume_db"] = "mucho"
    datos["tracks"][0]["pan"] = 99
    datos["master_db"] = float("nan")
    seq = sequence_from_dict(datos)
    assert seq.tracks[0].volume_db == 0.0
    assert seq.tracks[0].pan == 1.0
    assert seq.master_db == 0.0


# --- medidor por pista --------------------------------------------------------------

def test_el_medidor_por_pista_mide_con_el_fader_aplicado(tonos):
    seq = secuencia(tonos["a"], tonos["b"])
    seq.tracks[0].volume_db = -6.0
    tap = LevelTap(RATE)
    list(AudioMixer(seq.audio_clips(), tap=tap, **seq.audio_mix_options()).stream(0.0, 2.0))
    pico_a = max(tap.peak[0])
    pico_b = max(tap.peak[1])
    assert pico_a == pytest.approx(0.4 * MONO * db_to_gain(-6.0), abs=0.01)
    assert pico_b == pytest.approx(0.2 * MONO, abs=0.01)
    leido = tap.poll(RATE)                  # lo que sonó en el primer segundo
    assert leido[0][0] > 0.1 and leido[1][1] > 0.1


def test_el_paneo_se_ve_en_el_medidor(tonos):
    seq = secuencia(tonos["a"])
    seq.tracks[0].pan = -1.0
    tap = LevelTap(RATE)
    list(AudioMixer(seq.audio_clips(), tap=tap, **seq.audio_mix_options()).stream(0.0, 1.0))
    assert tap.peak[0][0] > 0.25 and tap.peak[0][1] == 0.0


# --- ganancia de audio -----------------------------------------------------------------

def test_ganancia_normalizar_pico(tonos):
    clip = Clip(source=tonos["pico"], start=0.0, duration=2.0)       # pico 0.25 en mono, −3 dB por canal
    assert gain.peak_db(clip) == pytest.approx(-15.05, abs=0.1)
    gain.apply([clip], gain.PEAK, -1.0)
    assert 20 * math.log10(clip.gain) == pytest.approx(14.05, abs=0.15)
    x = canales(list(AudioMixer([clip], limit=False).stream(0.0, 2.0)))
    assert 20 * math.log10(np.max(np.abs(x))) == pytest.approx(-1.0, abs=0.15)


def test_ganancia_a_y_en(tonos):
    clip = Clip(source=tonos["pico"], start=0.0, duration=2.0, gain=0.5)
    gain.apply([clip], gain.ADJUST, 6.0)
    assert clip.gain == pytest.approx(0.5 * db_to_gain(6.0))
    gain.apply([clip], gain.SET, -6.0)
    assert clip.gain == pytest.approx(db_to_gain(-6.0))


def test_ganancia_no_normaliza_el_silencio(tmp_path):
    ruta = tmp_path / "mudo.wav"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "anullsrc=r=48000:cl=stereo", "-t", "1", str(ruta)], check=True)
    clip = Clip(source=ruta, start=0.0, duration=1.0)
    assert gain.apply([clip], gain.PEAK, -1.0) == {}
    assert clip.gain == 1.0


def test_ganancia_desde_la_ventana_entra_al_historial(ventana, tonos):
    ventana._place_audio(tonos["pico"])
    clip = ventana.sequence.audio_tracks()[0].clips[0]
    assert ventana.apply_audio_gain([clip], gain.PEAK, -3.0)
    assert 20 * math.log10(clip.gain) == pytest.approx(12.05, abs=0.2)
    assert ventana.history.undo_label == "Ganancia de audio"
    ventana.undo()
    assert ventana.sequence.audio_tracks()[0].clips[0].gain == 1.0


# --- el panel ------------------------------------------------------------------------------

def test_el_panel_edita_el_modelo_y_el_historial(ventana, tonos):
    ventana._place_audio(tonos["a"])
    panel = ventana.mixer_panel
    panel.show()
    ventana.show()
    panel.set_sequence(ventana.sequence)
    pista = ventana.sequence.audio_tracks()[0]
    tira = panel._strips[0][1]
    tira.fader.db = -9.0
    tira.fader.moved.emit(-9.0)
    tira.fader.released.emit()
    assert pista.volume_db == -9.0
    assert ventana.history.undo_label.startswith("Volumen de")
    tira.pan.moved.emit(0.5)
    assert pista.pan == 0.5
    panel.master.fader.moved.emit(-3.0)
    assert ventana.sequence.master_db == -3.0
    # M y S de la tira usan el mismo camino que los botones de la pista.
    tira.mute.click()
    assert pista.muted is True
    ventana.undo()
    assert ventana.sequence.audio_tracks()[0].muted is False


def test_el_panel_dibuja_con_niveles(ventana, tonos, qapp):
    ventana._place_audio(tonos["a"])
    panel = ventana.mixer_panel
    panel.show()
    panel.set_sequence(ventana.sequence)
    indice = ventana.sequence.tracks.index(ventana.sequence.audio_tracks()[0])
    panel.set_levels({indice: (0.5, 0.25)}, (0.4, 0.4))
    qapp.processEvents()
    assert panel._strips[0][1].meter.shown[0] == pytest.approx(-6.0, abs=0.1)
    assert not panel.grab().isNull()


# --- anidadas ------------------------------------------------------------------------

def anidada_con(tonos, interna_db=0.0, interna_pan=0.0, fuera_db=0.0, fuera_pan=0.0):
    """Madre con una anidada en V1; la hija tiene una pista de audio con un tono."""
    from vortex_studio.model.project import NestedClip

    hija = Sequence(name="Hija")
    hija.tracks = [Track("A1", kind="audio", volume_db=interna_db, pan=interna_pan,
                         clips=[Clip(source=tonos["a"], start=0.0, duration=2.0)])]
    madre = Sequence(name="Madre")
    anidada = NestedClip(source="", start=0.0, duration=2.0, sequence_id=hija.id)
    madre.tracks = [Track("V1", kind="video", volume_db=fuera_db, pan=fuera_pan, clips=[anidada])]
    return madre, hija


def sonar(madre, hija):
    clips = madre.audio_clips(lambda i: hija if i == hija.id else None)
    return canales(list(AudioMixer(clips, **madre.audio_mix_options()).stream(0.0, 2.0)))


def test_la_anidada_toma_la_tira_de_su_pista_y_la_de_la_que_la_contiene(tonos):
    base = sonar(*anidada_con(tonos))
    x = sonar(*anidada_con(tonos, interna_db=-6.0, fuera_db=-4.0))
    assert rms_db(x) - rms_db(base) == pytest.approx(-10.0, abs=0.1)


def test_el_paneo_de_adentro_va_primero_y_el_de_afuera_despues(tonos):
    # Adentro a la izquierda y afuera a la derecha: cada uno anula un canal.
    x = sonar(*anidada_con(tonos, interna_pan=-1.0, fuera_pan=1.0))
    assert np.max(np.abs(x)) == 0.0
    x = sonar(*anidada_con(tonos, interna_pan=-0.5, fuera_pan=-0.5))
    base = sonar(*anidada_con(tonos))
    assert rms_db(x[1]) - rms_db(base[1]) == pytest.approx(-12.04, abs=0.1)      # ×0.5 ×0.5
    assert rms_db(x[0]) == pytest.approx(rms_db(base[0]), abs=0.05)


def test_el_mute_de_la_pista_contenedora_calla_la_anidada(tonos):
    madre, hija = anidada_con(tonos)
    madre.tracks[0].muted = True
    assert madre.audio_clips(lambda i: hija) == []


def test_la_misma_hija_en_dos_anidadas_no_comparte_tira(tonos):
    from vortex_studio.model.project import NestedClip

    madre, hija = anidada_con(tonos)
    madre.tracks.append(Track("V2", kind="video", volume_db=-60.0,
                              clips=[NestedClip(source="", start=0.0, duration=2.0,
                                                sequence_id=hija.id)]))
    clips = madre.audio_clips(lambda i: hija)
    assert len({c.uid for c in clips}) == 2
    solo = sonar(*anidada_con(tonos))
    assert rms_db(sonar(madre, hija)) == pytest.approx(rms_db(solo), abs=0.05)


def test_dos_pistas_iguales_tienen_cada_una_su_indice_en_el_medidor(tonos):
    seq = Sequence()
    seq.tracks = [Track("A", kind="audio", clips=[]), Track("A", kind="audio", clips=[])]
    seq.tracks[1].clips = [Clip(source=tonos["a"], start=0.0, duration=1.0)]
    assert list(seq.audio_mix_options()["strips"].values())[0].key == 1


# --- la rueda del ratón ------------------------------------------------------------------

def test_la_rueda_junta_las_muescas_en_un_solo_paso_del_historial(ventana, tonos, qapp):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest

    ventana._place_audio(tonos["a"])
    panel = ventana.mixer_panel
    panel.show()
    panel.set_sequence(ventana.sequence)
    fader = panel._strips[0][1].fader
    antes = len(ventana.history._states)
    for _ in range(6):
        evento = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120),
                             Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        qapp.sendEvent(fader, evento)
    assert ventana.sequence.audio_tracks()[0].volume_db == pytest.approx(3.0)
    assert len(ventana.history._states) == antes          # todavía nada en el historial
    QTest.qWait(700)
    assert len(ventana.history._states) == antes + 1
    ventana.undo()
    assert ventana.sequence.audio_tracks()[0].volume_db == 0.0

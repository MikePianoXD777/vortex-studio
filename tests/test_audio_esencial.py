"""Audio esencial: Diálogo (ruido, reverb, voz, sonoridad), Música (atenuación), Efectos y Ambiente."""

import math
import shutil
import subprocess

import numpy as np
import pytest

from vortex_studio.media.audio import RATE, AudioRenderer
from vortex_studio.media.loudness import integrated
from vortex_studio.media.mixer import AudioMixer
from vortex_studio.model import Clip, Sequence, Track
from vortex_studio.model.audio_essential import (
    AMBIENCE, DIALOGUE, EFFECTS, MUSIC, EssentialSound)
from vortex_studio.model.serialize import sequence_from_dict, sequence_to_dict

FFMPEG = shutil.which("ffmpeg")


def generar(tmp, nombre, expresion, segundos=4, canales=1):
    ruta = tmp / nombre
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"aevalsrc='{expresion}':d={segundos}:s=48000", "-ac", str(canales), str(ruta)],
                   check=True)
    return ruta


@pytest.fixture(scope="module")
def sonidos(tmp_path_factory):
    if FFMPEG is None:
        pytest.skip("hace falta ffmpeg")
    tmp = tmp_path_factory.mktemp("esencial")
    return {
        # Un tono entre 1 s y 3 s sobre ruido blanco parejo (el cuarto): el
        # ruido se mide en las bandas donde no hay tono.
        "ruido": generar(tmp, "ruido.wav",
                         "0.3*sin(2*PI*1000*t)*between(t,1,3)+0.05*(random(0)*2-1)"),
        # Ráfagas de tono (palabras) con una cola baja entre ellas (reverb).
        "cola": generar(tmp, "cola.wav",
                        "0.3*sin(2*PI*500*t)*between(t,0.5,1)+0.3*sin(2*PI*500*t)*between(t,2,2.5)"
                        "+0.004*sin(2*PI*500*t)*(1-between(t,0.5,1))*(1-between(t,2,2.5))"),
        "graves_y_agudos": generar(tmp, "ga.wav",
                                   "0.15*sin(2*PI*200*t)+0.15*sin(2*PI*2000*t)"),
        "medio": generar(tmp, "medio.wav", "0.1*sin(2*PI*440*t)"),
        "voz": generar(tmp, "voz.wav", "if(between(t,1,2),0.3*sin(2*PI*300*t),0)"),
        "musica": generar(tmp, "musica.wav", "0.2*sin(2*PI*660*t)"),
    }


def render(ruta, esencial=None, segundos=4.0):
    clip = Clip(source=ruta, start=0.0, duration=segundos)
    if esencial is not None:
        clip.essential = esencial
    return np.concatenate([f.to_ndarray()[0] for f in AudioRenderer([clip]).stream(0.0, segundos)])


def banda_db(x, a, b, f0, f1):
    """Potencia media (dB) entre f0 y f1 Hz del tramo de a a b segundos."""
    tramo = x[int(a * RATE):int(b * RATE)]
    espectro = np.abs(np.fft.rfft(tramo)) ** 2
    f = np.fft.rfftfreq(len(tramo), 1 / RATE)
    return 10 * math.log10(espectro[(f >= f0) & (f <= f1)].mean() + 1e-30)


def rms_db(x):
    r = float(np.sqrt(np.mean(np.asarray(x, np.float64) ** 2)))
    return -math.inf if r <= 1e-9 else 20 * math.log10(r)


# --- el modelo ---------------------------------------------------------------

def test_sin_etiqueta_no_hace_nada(sonidos):
    base = render(sonidos["ruido"])
    # Aunque tenga valores puestos, sin etiqueta no se aplica.
    es = EssentialSound(tag="", denoise=1.0, loudness=-16.0, volume_db=-12.0, pan=-1.0)
    assert es.is_neutral and es.filters() == []
    assert np.array_equal(render(sonidos["ruido"], es), base)


def test_cada_etiqueta_solo_activa_lo_suyo():
    musica = EssentialSound(tag=MUSIC, denoise=1.0, duck=True)
    assert not musica.has_filters and musica.wants_duck
    dialogo = EssentialSound(tag=DIALOGUE, duck=True, volume_db=-6.0)
    assert not dialogo.wants_duck and not dialogo.has_level
    efectos = EssentialSound(tag=EFFECTS, denoise=1.0, volume_db=-6.0)
    assert efectos.has_level and not efectos.has_filters


def test_guardado_de_ida_y_vuelta_y_proyecto_viejo(sonidos):
    seq = Sequence()
    clip = Clip(source=sonidos["medio"], start=0.0, duration=2.0)
    clip.essential = EssentialSound(tag=DIALOGUE, denoise=0.6, dereverb=0.2, enhance=0.9,
                                    loudness=-16.0)
    seq.tracks = [Track("A1", kind="audio", clips=[clip])]
    datos = sequence_to_dict(seq)
    vuelta = sequence_from_dict(datos).tracks[0].clips[0].essential
    assert vuelta == clip.essential
    for c in datos["tracks"][0]["clips"]:
        c.pop("essential")
    vieja = sequence_from_dict(datos).tracks[0].clips[0].essential
    assert vieja == EssentialSound() and vieja.is_neutral


# --- diálogo ---------------------------------------------------------------------

def test_reducir_ruido_baja_el_ruido_y_respeta_el_tono(sonidos):
    base = render(sonidos["ruido"])
    limpio = render(sonidos["ruido"], EssentialSound(tag=DIALOGUE, denoise=1.0))
    assert len(limpio) == len(base)
    # El ruido (3 a 10 kHz, donde no hay tono) bajó con el tono sonando.
    antes = banda_db(base, 1.2, 2.8, 3000, 10000)
    despues = banda_db(limpio, 1.2, 2.8, 3000, 10000)
    assert despues < antes - 8.0
    # Y el tono sigue ahí.
    assert banda_db(limpio, 1.2, 2.8, 990, 1010) == pytest.approx(
        banda_db(base, 1.2, 2.8, 990, 1010), abs=1.0)


def test_la_intensidad_del_ruido_manda(sonidos):
    poco = banda_db(render(sonidos["ruido"], EssentialSound(tag=DIALOGUE, denoise=0.2)),
                    1.2, 2.8, 3000, 10000)
    mucho = banda_db(render(sonidos["ruido"], EssentialSound(tag=DIALOGUE, denoise=1.0)),
                     1.2, 2.8, 3000, 10000)
    assert mucho < poco - 3.0


def test_reducir_ruido_no_desfasa_el_audio(sonidos):
    base = render(sonidos["ruido"])
    limpio = render(sonidos["ruido"], EssentialSound(tag=DIALOGUE, denoise=1.0))
    tramo = slice(int(1.2 * RATE), int(1.5 * RATE))
    cruzada = np.correlate(limpio[tramo], base[tramo], "full")
    assert abs(int(cruzada.argmax()) - (tramo.stop - tramo.start - 1)) <= 8     # ≤ 0.2 ms


def test_reducir_reverberacion_cierra_la_cola_y_deja_la_palabra(sonidos):
    base = render(sonidos["cola"])
    seco = render(sonidos["cola"], EssentialSound(tag=DIALOGUE, dereverb=1.0))
    assert rms_db(seco[int(1.2 * RATE):int(1.8 * RATE)]) < rms_db(base[int(1.2 * RATE):int(1.8 * RATE)]) - 6.0
    assert rms_db(seco[int(0.6 * RATE):int(0.9 * RATE)]) == pytest.approx(
        rms_db(base[int(0.6 * RATE):int(0.9 * RATE)]), abs=1.5)


def test_mejorar_voz_realza_la_presencia(sonidos):
    base = render(sonidos["graves_y_agudos"])
    mejor = render(sonidos["graves_y_agudos"], EssentialSound(tag=DIALOGUE, enhance=1.0))
    razon_antes = banda_db(base, 1, 3, 1950, 2050) - banda_db(base, 1, 3, 190, 210)
    razon_despues = banda_db(mejor, 1, 3, 1950, 2050) - banda_db(mejor, 1, 3, 190, 210)
    assert razon_despues > razon_antes + 2.0
    assert len(mejor) == len(base)


@pytest.mark.parametrize("meta", (-16.0, -23.0))
def test_igualar_el_volumen_sonoro(sonidos, meta):
    clip = Clip(source=sonidos["medio"], start=0.0, duration=4.0)       # unos −23 LUFS
    clip.essential = EssentialSound(tag=DIALOGUE, loudness=meta)
    lufs = integrated(AudioRenderer([clip]).stream(0.0, 4.0))
    assert lufs == pytest.approx(meta, abs=0.7)


def test_la_sonoridad_se_mide_una_vez(sonidos, monkeypatch):
    clip = Clip(source=sonidos["medio"], start=0.0, duration=4.0)
    clip.essential = EssentialSound(tag=DIALOGUE, loudness=-16.0)
    list(AudioRenderer([clip]).stream(0.0, 4.0))
    llamadas = []
    original = AudioRenderer.stream
    monkeypatch.setattr(AudioRenderer, "stream",
                        lambda self, a, b: llamadas.append(self.measure) or original(self, a, b))
    list(AudioRenderer([clip]).stream(0.0, 4.0))
    assert llamadas == [False]          # ninguna medición nueva: salió del caché


# --- efectos y ambiente ----------------------------------------------------------------

@pytest.mark.parametrize("etiqueta", (EFFECTS, AMBIENCE))
def test_efectos_y_ambiente_llevan_volumen_y_paneo(sonidos, etiqueta):
    clip = Clip(source=sonidos["medio"], start=0.0, duration=2.0)
    base = np.concatenate([f.to_ndarray() for f in AudioRenderer([clip]).stream(0.0, 2.0)], axis=1)
    clip.essential = EssentialSound(tag=etiqueta, volume_db=-6.0, pan=-1.0)
    x = np.concatenate([f.to_ndarray() for f in AudioRenderer([clip]).stream(0.0, 2.0)], axis=1)
    assert np.max(np.abs(x[1])) == 0.0
    assert rms_db(x[0]) - rms_db(base[0]) == pytest.approx(-6.0, abs=0.05)


# --- música: atenuación automática ------------------------------------------------------------

def secuencia_voz_y_musica(sonidos, duck, depth=12.0):
    voz = Clip(source=sonidos["voz"], start=0.0, duration=4.0)
    musica = Clip(source=sonidos["musica"], start=0.0, duration=4.0)
    voz.essential = EssentialSound(tag=DIALOGUE)
    musica.essential = EssentialSound(tag=MUSIC, duck=duck, duck_depth=depth)
    seq = Sequence()
    seq.tracks = [Track("Voz", kind="audio", clips=[voz]),
                  Track("Música", kind="audio", clips=[musica])]
    return seq


def musica_sola(seq, sonidos):
    opciones = seq.audio_mix_options()
    x = np.concatenate([f.to_ndarray()[0] for f in
                        AudioMixer(seq.audio_clips(), **opciones).stream(0.0, 4.0)])
    return x


def test_la_atenuacion_automatica_baja_la_musica_bajo_el_dialogo(sonidos):
    sin = musica_sola(secuencia_voz_y_musica(sonidos, duck=False), sonidos)
    con = musica_sola(secuencia_voz_y_musica(sonidos, duck=True), sonidos)
    # Se mide solo la música (660 Hz; la voz es de 300 Hz). Lejos de la voz
    # (3.2–3.8 s) sale igual; con la voz (1.3–1.7 s) baja los 12 dB pedidos.
    assert banda_db(con, 3.2, 3.8, 650, 670) == pytest.approx(banda_db(sin, 3.2, 3.8, 650, 670), abs=0.5)
    assert banda_db(sin, 1.3, 1.7, 650, 670) - banda_db(con, 1.3, 1.7, 650, 670) == pytest.approx(12.0, abs=1.5)


def test_la_profundidad_de_la_atenuacion_es_la_del_clip(sonidos):
    seq = secuencia_voz_y_musica(sonidos, duck=True, depth=20.0)
    assert seq.audio_mix_options()["depth"] == 20.0
    assert len(seq.audio_mix_options()["ducked"]) == 1
    assert len(seq.audio_mix_options()["voices"]) == 1
    seq2 = secuencia_voz_y_musica(sonidos, duck=False)
    assert seq2.audio_mix_options()["ducked"] == set()


# --- igual al oír que al exportar --------------------------------------------------------------------

def test_se_oye_igual_que_sale(sonidos):
    clip = Clip(source=sonidos["ruido"], start=0.0, duration=4.0)
    clip.essential = EssentialSound(tag=DIALOGUE, denoise=0.8, enhance=0.5, loudness=-23.0)
    seq = Sequence()
    seq.tracks = [Track("A1", kind="audio", clips=[clip])]

    def correr(fmt):
        partes = []
        for f in AudioMixer(seq.audio_clips(), fmt=fmt, **seq.audio_mix_options()).stream(0.0, 4.0):
            a = f.to_ndarray()
            partes.append(a[0] if f.format.is_planar else a.reshape(-1, 2)[:, 0] / 32768.0)
        return np.concatenate(partes)

    oido, salida = correr("s16"), correr("fltp")
    n = min(len(oido), len(salida))
    assert rms_db(oido[:n]) == pytest.approx(rms_db(salida[:n]), abs=0.1)


# --- el panel ------------------------------------------------------------------------------------------

def test_el_panel_etiqueta_y_guarda(ventana, sonidos):
    ventana._place_audio(sonidos["medio"])
    clip = ventana.sequence.audio_tracks()[0].clips[0]
    panel = ventana.essential_panel
    panel.show()
    ventana.timeline.select(clip)
    ventana._selected(clip)
    assert panel._clip is clip
    panel._tags[DIALOGUE].click()
    assert clip.essential.tag == DIALOGUE
    assert ventana.history.undo_label == "Audio esencial: Diálogo"
    assert panel._dialogue.isVisibleTo(panel)
    panel.denoise.set_value(70)
    panel.denoise.changed.emit(70)
    assert clip.essential.denoise == pytest.approx(0.7)
    panel._tags[DIALOGUE].click()               # volver a pulsarla quita la etiqueta
    assert clip.essential.tag == ""
    panel._tags[MUSIC].click()
    assert panel._music.isVisibleTo(panel) and not panel._dialogue.isVisibleTo(panel)
    panel.duck.setChecked(True)
    assert clip.essential.duck is True
    assert not panel.grab().isNull()


# --- validación y cachés ------------------------------------------------------------------

def test_los_campos_de_essential_se_limitan_y_los_nan_vuelven_al_omision():
    es = EssentialSound(tag=DIALOGUE, volume_db=500.0, pan=-9.0, duck_depth=float("inf"),
                        denoise=float("nan"), enhance=7.0, loudness=-500.0)
    assert es.volume_db == 60.0 and es.pan == -1.0
    assert es.duck_depth == 12.0                    # infinito: el de omisión
    assert es.denoise == 0.0 and es.enhance == 1.0
    assert es.loudness == -70.0
    es2 = EssentialSound(volume_db="mucho", duck="si", tag=5)
    assert es2.volume_db == 0.0 and es2.duck is False and es2.tag == ""


def test_un_proyecto_con_essential_corrupto_abre_limpio(sonidos):
    seq = Sequence()
    clip = Clip(source=sonidos["medio"], start=0.0, duration=2.0)
    seq.tracks = [Track("A1", kind="audio", clips=[clip])]
    datos = sequence_to_dict(seq)
    datos["tracks"][0]["clips"][0]["essential"] = {
        "tag": "Efectos", "volume_db": 1e9, "duck_depth": float("nan"), "pan": float("inf"),
        "denoise": -3, "campo_raro": 1}
    es = sequence_from_dict(datos).tracks[0].clips[0].essential
    assert es.volume_db == 60.0 and es.duck_depth == 12.0 and es.pan == 0.0 and es.denoise == 0.0
    assert es.gain == pytest.approx(1000.0)         # +60 dB, ya no 10^50


def test_el_cache_de_sonoridad_se_invalida_si_cambia_el_archivo(tmp_path):
    ruta = generar(tmp_path, "x.wav", "0.1*sin(2*PI*440*t)", 3)
    clip = Clip(source=ruta, start=0.0, duration=3.0)
    clip.essential = EssentialSound(tag=DIALOGUE, loudness=-16.0)
    r = AudioRenderer([clip])
    primera = r._loudness_gain(clip, -16.0)
    generar(tmp_path, "x.wav", "0.4*sin(2*PI*440*t)", 3)          # mismo nombre, otro contenido
    segunda = AudioRenderer([clip])._loudness_gain(clip, -16.0)
    assert segunda < primera * 0.4                                  # más fuerte: pide menos ganancia

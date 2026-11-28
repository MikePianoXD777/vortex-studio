"""Exportar como Media Encoder: presets de Premiere, NVENC con caída a software, tamaño estimado.

Las pruebas que usan la tarjeta son de un segundo de video chico, para no
ocupar la GPU de quien las corre.
"""

from dataclasses import replace

import av
import pytest

from vortex_studio.media import codecs
from vortex_studio.media.encoder import export_video
from vortex_studio.media.presets import (
    AUDIO,
    PRESETS,
    all_presets,
    by_name,
    encode_args,
    output_size,
    presets_path,
    save_user_preset,
    supports_parallel,
    user_presets,
)
from vortex_studio.ui.export_dialog import ExportDialog

NOMBRES_NUEVOS = (
    "Coincidir con la secuencia (alta calidad)", "YouTube 1080p", "YouTube 4K",
    "TikTok / Reels / Shorts 9:16", "Instagram 4:5", "H.265 (HEVC) 4K", "ProRes 422 HQ",
    "DNxHR HQ", "GIF animado", "Solo audio (AAC 320 kbps)", "Solo audio (WAV)",
)

# códec canónico de FFmpeg que tiene que quedar en el archivo
CODEC_ESPERADO = {"h264": "h264", "hevc": "hevc", "av1": "av1", "prores": "prores",
                  "dnxhr": "dnxhd", "gif": "gif"}


@pytest.fixture(autouse=True)
def limpio():
    presets_path().unlink(missing_ok=True)
    codecs.olvidar_deteccion()
    yield
    presets_path().unlink(missing_ok=True)
    codecs.olvidar_deteccion()


def leer(path):
    with av.open(str(path)) as c:
        video = c.streams.video[0] if c.streams.video else None
        audio = c.streams.audio[0] if c.streams.audio else None
        return {
            "video": video.codec_context.codec.canonical_name if video else None,
            "tamano": (video.codec_context.width, video.codec_context.height) if video else None,
            "fps": float(video.average_rate) if video else None,
            "audio": audio.codec_context.codec.canonical_name if audio else None,
            "duracion": float(c.duration / av.time_base) if c.duration else 0.0,
            "cuadros": sum(1 for _ in c.decode(video=0)) if video else 0,
        }


def exportar(ventana, destino, preset, desde=0.0, hasta=1.0):
    job = ventana.queue_export(destino, desde, hasta, "Borrador", True, preset)
    assert ventana.render_queue.wait(120)
    assert job.status == "Listo", job.error
    return job


# --- el catálogo ------------------------------------------------------------

def test_estan_todos_los_presets_de_media_encoder():
    nombres = [p.name for p in PRESETS]
    for nombre in NOMBRES_NUEVOS:
        assert nombre in nombres, nombre
    assert nombres[:4] == ["Tamaño de la secuencia", "H.264 1080p", "H.264 4K",
                           "Solo audio (AAC)"]


def test_los_tamanos_de_los_presets_de_redes():
    assert output_size(by_name("TikTok / Reels / Shorts 9:16"), 1920, 1080) == (1080, 1920)
    assert output_size(by_name("Instagram 4:5"), 1920, 1080) == (1080, 1350)
    assert output_size(by_name("YouTube 4K"), 1920, 1080) == (3840, 2160)
    assert output_size(by_name("H.265 (HEVC) 4K"), 1280, 720) == (3840, 2160)
    assert output_size(by_name("Coincidir con la secuencia (alta calidad)"), 1280, 720) \
        == (1280, 720)


def test_cada_preset_dice_su_codec_y_su_extension():
    assert by_name("ProRes 422 HQ").extension == ".mov" and by_name("ProRes 422 HQ").codec == "prores"
    assert by_name("DNxHR HQ").extension == ".mov" and by_name("DNxHR HQ").codec == "dnxhr"
    assert by_name("GIF animado").extension == ".gif"
    assert by_name("Solo audio (WAV)").extension == ".wav"
    assert by_name("Solo audio (WAV)").kind == AUDIO
    assert encode_args(by_name("YouTube 1080p"))["bitrate_mbps"] == 16.0
    assert not supports_parallel(by_name("YouTube 1080p"))        # con tasa de bits no
    assert supports_parallel(by_name("H.264 1080p"))
    assert not supports_parallel(by_name("ProRes 422 HQ"))


# --- cada preset produce un archivo válido -------------------------------------

@pytest.mark.parametrize("nombre", [
    "Coincidir con la secuencia (alta calidad)", "YouTube 1080p", "TikTok / Reels / Shorts 9:16",
    "Instagram 4:5", "H.265 (HEVC) 4K", "ProRes 422 HQ", "DNxHR HQ", "GIF animado"])
def test_cada_preset_de_video_produce_un_archivo_valido(tmp_path, ventana, media, nombre):
    ventana._place_video(media["sonoro"])
    preset = by_name(nombre)
    if preset.short_side and preset.short_side > 1080:
        preset = replace(preset, short_side=720)       # el 4K completo es de más para una prueba
    destino = tmp_path / f"salida{preset.extension}"
    job = exportar(ventana, destino, preset)

    datos = leer(destino)
    ancho, alto = output_size(preset, ventana.sequence.width, ventana.sequence.height)
    assert datos["video"] == CODEC_ESPERADO[preset.codec]
    assert datos["tamano"] == (ancho, alto)
    fps = preset.fps or ventana.sequence.fps
    assert datos["fps"] == pytest.approx(fps, abs=0.5)
    assert datos["duracion"] == pytest.approx(1.0, abs=0.2)
    assert datos["cuadros"] == pytest.approx(fps, abs=2)
    if preset.codec == "gif":
        assert datos["audio"] is None
    elif preset.extension == ".mov":
        assert datos["audio"] == "pcm_s16le"
    else:
        assert datos["audio"] == "aac"
    assert job.encoder


def test_av1_se_codifica_aunque_la_tarjeta_no_pueda(tmp_path, ventana, media):
    """La RTX 3080 no codifica AV1: el export sigue por software sin tronar."""
    ventana._place_video(media["mudo"])
    preset = replace(by_name("YouTube 1080p"), codec="av1", short_side=360, bitrate_mbps=None,
                     quality="Borrador")
    exportar(ventana, tmp_path / "av1.mp4", preset)
    assert leer(tmp_path / "av1.mp4")["video"] == "av1"


@pytest.mark.parametrize("nombre,extension,esperado", [
    ("Solo audio (AAC)", ".m4a", "aac"),
    ("Solo audio (AAC 320 kbps)", ".m4a", "aac"),
    ("Solo audio (WAV)", ".wav", "pcm_s16le"),
])
def test_los_presets_de_solo_audio(tmp_path, ventana, media, nombre, extension, esperado):
    ventana._place_video(media["sonoro"])
    destino = tmp_path / f"a{extension}"
    exportar(ventana, destino, by_name(nombre), 0.0, 2.0)
    datos = leer(destino)
    assert datos["audio"] == esperado and datos["video"] is None
    assert datos["duracion"] == pytest.approx(2.0, abs=0.15)


def test_el_aac_de_320_pesa_mas_que_el_de_128(tmp_path, ventana, media):
    ventana._place_video(media["sonoro"])
    pesos = {}
    for kbps in (128, 320):
        destino = tmp_path / f"a{kbps}.m4a"
        exportar(ventana, destino, replace(by_name("Solo audio (AAC)"), audio_kbps=kbps), 0.0, 4.0)
        pesos[kbps] = destino.stat().st_size
    assert pesos[320] > pesos[128] * 1.5


# --- NVENC --------------------------------------------------------------------

def frames(n, ancho, alto):
    from PySide6.QtGui import QColor, QImage, QPainter

    for i in range(n):
        imagen = QImage(ancho, alto, QImage.Format_RGB888)
        imagen.fill(QColor(i * 8 % 255, 90, 200 - i * 5 % 200))
        pintor = QPainter(imagen)
        pintor.fillRect(i * 3 % ancho, 10, 40, 40, QColor("yellow"))
        pintor.end()
        yield imagen


def test_la_deteccion_abre_el_codificador_de_verdad_y_se_recuerda(monkeypatch):
    llamadas = []
    monkeypatch.setattr(codecs, "_abrir_de_prueba", lambda nombre: llamadas.append(nombre) or True)
    assert codecs.nvenc_available("h264") and codecs.nvenc_available("h264")
    assert llamadas == ["h264_nvenc"]                  # una sola vez
    assert not codecs.nvenc_available("prores")        # ese no existe en la tarjeta
    monkeypatch.setattr(codecs, "_abrir_de_prueba", lambda nombre: False)
    codecs.olvidar_deteccion()
    assert not codecs.nvenc_available("h264")


def test_vortex_nvenc_cero_lo_apaga(monkeypatch):
    monkeypatch.setenv("VORTEX_NVENC", "0")
    assert not codecs.nvenc_available("h264")
    assert codecs.codificador("h264", hardware=True) == "libx264"


def test_software_cuando_no_se_pide_hardware(tmp_path):
    info = {}
    export_video(tmp_path / "s.mp4", frames(10, 320, 180), 10, 320, 180, 30, info=info,
                 codec="h264", hardware=False)
    assert info == {"fallback": False, "encoder": "libx264"}
    assert leer(tmp_path / "s.mp4")["video"] == "h264"


@pytest.mark.skipif(not codecs.nvenc_available("h264"), reason="Esta máquina no tiene NVENC")
def test_h264_y_hevc_por_nvenc_si_hay_tarjeta(tmp_path):
    for codec, canonico in (("h264", "h264"), ("hevc", "hevc")):
        info = {}
        destino = tmp_path / f"n_{codec}.mp4"
        export_video(destino, frames(20, 320, 180), 20, 320, 180, 30, info=info,
                     codec=codec, hardware=True)
        assert info["encoder"] == f"{codec}_nvenc" and not info["fallback"]
        datos = leer(destino)
        assert datos["video"] == canonico and datos["tamano"] == (320, 180)
        assert datos["cuadros"] == 20


def test_si_nvenc_falla_al_abrir_cae_a_software(tmp_path, monkeypatch):
    """Se simula que la tarjeta dice que sirve y luego truena al abrir (driver ocupado)."""
    monkeypatch.setattr(codecs, "nvenc_available", lambda codec="h264": codec == "h264")
    original = codecs.configurar

    def roto(nombre, codec, quality="Normal", bitrate_mbps=None, extra=None):
        cfg = original(nombre, codec, quality, bitrate_mbps, extra)
        if nombre.endswith("_nvenc"):
            cfg.opciones = {"preset": "no-existe-este-preset", "rc": "tampoco"}
        return cfg

    monkeypatch.setattr(codecs, "configurar", roto)
    info = {}
    destino = tmp_path / "caida.mp4"
    export_video(destino, frames(15, 320, 180), 15, 320, 180, 30, info=info,
                 codec="h264", hardware=True)
    assert info["fallback"] and info["encoder"] == "libx264"
    datos = leer(destino)
    assert datos["video"] == "h264" and datos["cuadros"] == 15
    assert not list(tmp_path.glob("*.parte*")), "no debe quedar el temporal"


def test_si_nvenc_truena_al_crear_el_flujo_tambien_cae(tmp_path, monkeypatch):
    """Una máquina sin NVIDIA: el codificador ni se puede crear."""
    monkeypatch.setattr(codecs, "nvenc_available", lambda codec="h264": codec == "h264")
    monkeypatch.setitem(codecs.NVENC, "h264", "h264_nvenc_que_no_existe")
    info = {}
    export_video(tmp_path / "sin.mp4", frames(10, 320, 180), 10, 320, 180, 30, info=info,
                 codec="h264", hardware=True)
    assert info["fallback"] and info["encoder"] == "libx264"
    assert leer(tmp_path / "sin.mp4")["cuadros"] == 10


def test_la_cola_cae_a_software_y_lo_anota(tmp_path, ventana, media, monkeypatch):
    ventana._place_video(media["mudo"])
    monkeypatch.setattr(codecs, "nvenc_available", lambda codec="h264": codec == "h264")
    monkeypatch.setitem(codecs.NVENC, "h264", "h264_nvenc_que_no_existe")
    job = exportar(ventana, tmp_path / "cola.mp4", by_name("YouTube 1080p"))
    assert job.fallback and job.encoder == "libx264"
    assert leer(tmp_path / "cola.mp4")["video"] == "h264"


def test_una_falla_apaga_nvenc_solo_hasta_que_empiece_otra_exportacion(monkeypatch):
    monkeypatch.setattr(codecs, "_abrir_de_prueba", lambda nombre: True)
    assert codecs.nvenc_available("h264")
    codecs.marcar_nvenc_roto("h264")
    assert not codecs.nvenc_available("h264")
    codecs.reintentar_nvenc("h264")             # lo que hace export_video al empezar
    assert codecs.nvenc_available("h264")


# --- tamaño estimado --------------------------------------------------------------

def test_el_tamano_estimado_es_razonable():
    # 1080p30 de 60 s a calidad normal en H.264: de unos 20 a 40 MB.
    n = codecs.estimar_bytes("h264", 1920, 1080, 30, 60, "Normal", con_audio=True)
    assert 15e6 < n < 50e6
    # La tasa de bits manda: 16 Mbps × 60 s = 120 MB (más el audio).
    n = codecs.estimar_bytes("h264", 1920, 1080, 30, 60, bitrate_mbps=16, con_audio=False)
    assert n == pytest.approx(120e6, rel=0.01)
    # Más calidad pesa más, HEVC pesa menos, ProRes pesa muchísimo.
    chico = codecs.estimar_bytes("h264", 1920, 1080, 30, 60, "Borrador")
    grande = codecs.estimar_bytes("h264", 1920, 1080, 30, 60, "Máxima")
    assert grande > chico * 3
    assert codecs.estimar_bytes("hevc", 1920, 1080, 30, 60, "Normal") < \
        codecs.estimar_bytes("h264", 1920, 1080, 30, 60, "Normal")
    prores = codecs.estimar_bytes("prores", 1920, 1080, 30, 60, con_audio=False)
    assert prores == pytest.approx(147e6 * 60 / 8, rel=0.02)
    # WAV: 48 kHz × 2 canales × 16 bits.
    assert codecs.estimar_bytes("wav", 0, 0, 0, 10) == 48000 * 2 * 2 * 10


def test_el_estimado_se_acerca_al_archivo_real(tmp_path):
    """Con 1 Mbps pedido, el archivo no pasa de lo estimado (una imagen quieta cabe en menos)."""
    destino = tmp_path / "t.mp4"
    export_video(destino, frames(60, 320, 180), 60, 320, 180, 30, bitrate_mbps=1.0,
                 codec="h264", hardware=False)
    estimado = codecs.estimar_bytes("h264", 320, 180, 30, 2.0, bitrate_mbps=1.0, con_audio=False)
    # Una imagen casi estática cabe en mucho menos que la tasa pedida; nunca pasa de ella.
    assert 0 < destino.stat().st_size < estimado * 1.5


def test_texto_del_tamano():
    assert codecs.texto_tamano(120 * 1024 ** 2) == "120 MB"
    assert codecs.texto_tamano(int(1.5 * 1024 ** 3)) == "1.5 GB"
    assert codecs.texto_tamano(500 * 1024) == "500 KB"


# --- el diálogo ----------------------------------------------------------------------

def test_el_dialogo_resume_lo_que_va_a_salir(ventana, media):
    ventana._place_video(media["mudo"])
    dialogo = ExportDialog(ventana, 0.0, 6.0, ventana.sequence)
    dialogo._preset.setCurrentText("YouTube 1080p")
    texto = dialogo._resumen.text()
    assert "1920×1080" in texto and "30 fps" in texto and "H.264" in texto and "~" in texto
    if codecs.nvenc_available("h264"):
        assert "NVIDIA" in texto and dialogo._hardware.currentData() == "hardware"
    dialogo._hardware.setCurrentIndex(dialogo._hardware.findData("software"))
    assert "NVIDIA" not in dialogo._resumen.text()
    # 16 Mbps durante 6 s: 12 MB de video (+ nada de audio: el clip es mudo).
    assert dialogo.estimated_bytes() == pytest.approx(12e6, rel=0.05)


def test_el_resumen_cambia_con_la_resolucion_el_codec_y_los_cuadros(ventana, media):
    ventana._place_video(media["mudo"])
    dialogo = ExportDialog(ventana, 0.0, 6.0, ventana.sequence)
    dialogo._preset.setCurrentText("H.264 1080p")
    antes = dialogo.estimated_bytes()
    dialogo._resolucion.setCurrentIndex(dialogo._resolucion.findData(2160))
    assert "3840×2160" in dialogo._resumen.text() and dialogo.estimated_bytes() > antes * 3
    dialogo._fps.setCurrentIndex(dialogo._fps.findData(60.0))
    assert "60 fps" in dialogo._resumen.text()
    dialogo._codec.setCurrentIndex(dialogo._codec.findData("hevc"))
    assert "H.265" in dialogo._resumen.text()
    assert dialogo.export_preset().codec == "hevc"
    assert dialogo.export_preset().short_side == 2160


def test_el_dialogo_cambia_de_formato_y_codec(ventana, media):
    ventana._place_video(media["mudo"])
    dialogo = ExportDialog(ventana, 0.0, 2.0, ventana.sequence)
    dialogo._preset.setCurrentText("ProRes 422 HQ")
    assert dialogo._formato.currentData() == ".mov" and dialogo._codec.currentData() == "prores"
    assert not dialogo._quality.isEnabled() and not dialogo._modo_calidad.isEnabled()
    assert not dialogo._hardware.isEnabled() and not dialogo.parallel()
    ep = dialogo.export_preset()
    assert (ep.codec, ep.extension, ep.hardware) == ("prores", ".mov", "software")
    dialogo._formato.setCurrentIndex(dialogo._formato.findData(".mkv"))
    assert dialogo._codec.currentData() == "h264" and dialogo.export_preset().extension == ".mkv"
    dialogo._preset.setCurrentText("GIF animado")
    assert dialogo.export_preset().extension == ".gif" and not dialogo._audio.isEnabled()


def test_el_dialogo_solo_audio_wav_y_aac(ventana, media):
    ventana._place_video(media["sonoro"])
    dialogo = ExportDialog(ventana, 0.0, 6.0, ventana.sequence)
    dialogo._preset.setCurrentText("Solo audio (WAV)")
    assert dialogo.export_preset().kind == AUDIO and dialogo.export_preset().codec == "wav"
    assert "WAV" in dialogo._resumen.text() and "fps" not in dialogo._resumen.text()
    assert dialogo.estimated_bytes() == 48000 * 4 * 6
    dialogo._preset.setCurrentText("Solo audio (AAC 320 kbps)")
    assert "320 kbps" in dialogo._resumen.text()
    assert dialogo._audio_kbps.currentData() == 320


def test_el_modo_de_tasa_de_bits_se_guarda_en_el_preset(ventana, media):
    ventana._place_video(media["mudo"])
    dialogo = ExportDialog(ventana, 0.0, 2.0, ventana.sequence)
    dialogo._preset.setCurrentText("H.264 1080p")
    assert dialogo.export_preset().bitrate_mbps is None
    dialogo._modo_calidad.setCurrentIndex(dialogo._modo_calidad.findData("tasa"))
    dialogo._bitrate.setValue(8.0)
    assert dialogo.export_preset().bitrate_mbps == 8.0
    assert not dialogo._quality.isEnabled() and dialogo._bitrate.isEnabled()


def test_nombre_de_salida_con_ubicacion(tmp_path, ventana, media):
    ventana._place_video(media["mudo"])
    dialogo = ExportDialog(ventana, 0.0, 2.0, ventana.sequence, default_path=tmp_path / "mi.mp4")
    assert dialogo.output_path() == tmp_path / "mi.mp4"
    dialogo._formato.setCurrentIndex(dialogo._formato.findData(".mkv"))
    assert dialogo.output_path() == tmp_path / "mi.mkv"       # la extensión sigue al formato
    por_marcadores = ExportDialog(ventana, 0.0, 2.0, ventana.sequence,
                                  default_path=tmp_path / "x.mp4", by_markers=True)
    assert por_marcadores.output_path() is None


def test_el_dialogo_guarda_un_preset_con_todo_lo_nuevo(ventana, media):
    ventana._place_video(media["mudo"])
    dialogo = ExportDialog(ventana, 0.0, 2.0, ventana.sequence)
    dialogo._preset.setCurrentText("YouTube 1080p")
    dialogo._bitrate.setValue(20.0)
    nuevo = dialogo.save_current_as("Mi YouTube")
    assert nuevo and (nuevo.codec, nuevo.bitrate_mbps, nuevo.extension) == ("h264", 20.0, ".mp4")
    otro = ExportDialog(ventana, 0.0, 2.0, ventana.sequence)
    otro._preset.setCurrentText("Mi YouTube")
    assert otro._bitrate.value() == 20.0 and otro.export_preset().bitrate_mbps == 20.0


def test_exportar_desde_el_dialogo_hasta_el_archivo(tmp_path, ventana, media):
    ventana._place_video(media["sonoro"])
    dialogo = ExportDialog(ventana, 0.0, 2.0, ventana.sequence)
    dialogo._preset.setCurrentText("TikTok / Reels / Shorts 9:16")
    dialogo._audio_kbps.setCurrentIndex(dialogo._audio_kbps.findData(320))
    job = ventana.queue_export(tmp_path / "t.mp4", 0.0, 1.0, dialogo.quality(),
                               dialogo.with_audio(), dialogo.export_preset())
    assert ventana.render_queue.wait(120) and job.status == "Listo", job.error
    datos = leer(tmp_path / "t.mp4")
    assert datos["tamano"] == (1080, 1920) and datos["audio"] == "aac"


# --- por marcadores y presets viejos / propios ------------------------------------

def test_exportar_por_marcadores_usa_el_preset_nuevo(tmp_path, ventana, media):
    ventana._place_video(media["mudo"])
    ventana._seek(0.0)
    ventana.add_marker("Uno")
    ventana._seek(1.0)
    ventana.add_marker("Dos")
    preset = replace(by_name("DNxHR HQ"))
    trabajos = ventana.queue_marker_exports(tmp_path, preset, "Borrador", False)
    assert [t.path.name for t in trabajos] == ["01 - Uno.mov", "02 - Dos.mov"]
    assert ventana.render_queue.wait(120)
    for t in trabajos:
        assert t.status == "Listo", t.error
        assert leer(t.path)["video"] == "dnxhd"


def test_un_preset_propio_viejo_sin_campos_nuevos_sigue_funcionando(tmp_path, ventana, media):
    """Un presets.json de antes de Media Encoder: sin codec, tasa ni tamaño fijo."""
    presets_path().parent.mkdir(parents=True, exist_ok=True)
    presets_path().write_text(
        '[{"name": "Mi viejo", "kind": "video", "short_side": 360, "extension": ".mp4", '
        '"description": "Preset propio.", "quality": "Alta", "fps": 24.0},'
        ' {"name": "Mi audio", "kind": "audio", "short_side": null, "extension": ".m4a",'
        '  "description": "", "quality": null, "fps": null}]', encoding="utf-8")
    viejo, audio = by_name("Mi viejo"), by_name("Mi audio")
    assert viejo.user and viejo.codec == "h264" and viejo.hardware == "auto"
    assert viejo.bitrate_mbps is None and viejo.width is None
    assert encode_args(audio)["codec"] == "aac"            # un preset de audio viejo sigue en AAC

    ventana._place_video(media["sonoro"])
    exportar(ventana, tmp_path / "v.mp4", viejo)
    datos = leer(tmp_path / "v.mp4")
    assert datos["video"] == "h264" and datos["tamano"][1] == 360
    assert datos["fps"] == pytest.approx(24.0, abs=0.5)
    exportar(ventana, tmp_path / "v.m4a", audio, 0.0, 1.0)
    assert leer(tmp_path / "v.m4a")["audio"] == "aac"


def test_los_presets_propios_nuevos_se_guardan_y_no_pisan_los_de_fabrica():
    propio = save_user_preset(replace(by_name("H.265 (HEVC) 4K"), name="Mi HEVC", bitrate_mbps=18.0))
    leido = by_name("Mi HEVC")
    assert leido.user and (leido.codec, leido.bitrate_mbps, leido.short_side) == ("hevc", 18.0, 2160)
    assert propio in user_presets() and len(all_presets()) == len(PRESETS) + 1
    with pytest.raises(ValueError):
        save_user_preset(replace(propio, name="YouTube 1080p"))
    with pytest.raises(ValueError):
        save_user_preset(replace(propio, name="ProRes 422 HQ"))


# --- correcciones de la revisión --------------------------------------------------

def test_el_gif_no_junta_los_cuadros_en_memoria(tmp_path):
    """300 cuadros a 854×480 son ~370 MB: la memoria no puede crecer con la duración."""
    import os
    import subprocess
    import sys

    codigo = f"""
import sys
from PySide6.QtGui import QColor, QImage, QPainter
from vortex_studio.media.encoder import export_video

def pico():
    for linea in open('/proc/self/status'):
        if linea.startswith('VmHWM'):
            return int(linea.split()[1]) / 1024

def cuadros(n):
    for i in range(n):
        im = QImage(854, 480, QImage.Format_RGB888)
        im.fill(QColor(i % 255, 100, 200 - i % 200))
        p = QPainter(im); p.fillRect(i * 3 % 854, 10, 60, 60, QColor('yellow')); p.end()
        yield im

export_video(r'{tmp_path / "calienta.gif"}', cuadros(3), 3, 854, 480, 20, codec='gif')
base = pico()
export_video(r'{tmp_path / "grande.gif"}', cuadros(300), 300, 854, 480, 20, codec='gif')
print('DELTA', pico() - base)
"""
    salida = subprocess.run([sys.executable, "-c", codigo], env=dict(os.environ),
                            capture_output=True, text=True, timeout=240)
    assert salida.returncode == 0, salida.stderr[-500:]
    delta = float(salida.stdout.split("DELTA")[1])
    assert delta < 100, f"el GIF subió {delta:.0f} MB"
    with av.open(str(tmp_path / "grande.gif")) as c:
        assert sum(1 for _ in c.decode(video=0)) == 300


def test_el_gif_cancelado_no_deja_archivos(tmp_path):
    from vortex_studio.media.encoder import Cancelled

    with pytest.raises(Cancelled):
        export_video(tmp_path / "c.gif", frames(20, 160, 90), 20, 160, 90, 10, codec="gif",
                     progress=lambda hecho, total: hecho < 5)
    assert list(tmp_path.iterdir()) == []


def test_un_error_de_la_fuente_no_marca_nvenc_como_roto(tmp_path, monkeypatch):
    monkeypatch.setattr(codecs, "_abrir_de_prueba", lambda nombre: True)
    assert codecs.nvenc_available("h264")

    def fuente_rota():
        raise RuntimeError("la fuente se cayó")
        yield

    with pytest.raises(RuntimeError, match="fuente"):
        export_video(tmp_path / "r.mp4", fuente_rota(), 5, 320, 180, 30,
                     codec="h264", hardware=True)
    assert codecs.nvenc_available("h264")
    assert not list(tmp_path.glob("*.parte*"))


def test_un_no_pasajero_de_la_prueba_no_queda_en_cache(monkeypatch):
    monkeypatch.setattr(codecs, "_existe", lambda nombre: True)
    monkeypatch.setattr(codecs, "_abrir_de_prueba", lambda nombre: False)
    assert not codecs.nvenc_available("h264")
    monkeypatch.setattr(codecs, "_abrir_de_prueba", lambda nombre: True)   # el driver se liberó
    assert codecs.nvenc_available("h264")


@pytest.mark.skipif(not codecs.nvenc_available("h264"), reason="Esta máquina no tiene NVENC")
def test_si_nvenc_cae_a_media_exportacion_se_repite_con_software(tmp_path, monkeypatch):
    from vortex_studio.media import encoder

    original = encoder._codificar
    cuenta = {"n": 0}

    def cae(stream, frame):
        if stream.codec_context.name.endswith("nvenc"):
            cuenta["n"] += 1
            if cuenta["n"] == 6:
                raise ValueError("NVENC se cayó a media exportación")
        return original(stream, frame)

    monkeypatch.setattr(encoder, "_codificar", cae)
    info = {}
    destino = tmp_path / "mitad.mp4"
    export_video(destino, lambda: frames(20, 320, 180), 20, 320, 180, 30, info=info,
                 codec="h264", hardware=True)
    assert info["fallback"] and info["encoder"] == "libx264"
    assert leer(destino)["cuadros"] == 20                    # el video completo, no la mitad
    assert not list(tmp_path.glob("*.parte*"))
    assert not codecs.nvenc_available("h264")                # quedó apuntada la falla

    # Con un iterador (que no se puede rebobinar) el error sube en vez de salir truncado.
    cuenta["n"] = 0
    codecs.olvidar_deteccion()
    with pytest.raises(ValueError, match="NVENC"):
        export_video(tmp_path / "iter.mp4", frames(20, 320, 180), 20, 320, 180, 30,
                     codec="h264", hardware=True)
    assert not list((tmp_path).glob("iter*"))


@pytest.mark.skipif(not codecs.nvenc_available("h264"), reason="Esta máquina no tiene NVENC")
def test_cada_exportacion_vuelve_a_probar_nvenc(tmp_path):
    codecs.marcar_nvenc_roto("h264")
    info = {}
    export_video(tmp_path / "otra.mp4", frames(10, 320, 180), 10, 320, 180, 30, info=info,
                 codec="h264", hardware=True)
    assert info["encoder"] == "h264_nvenc" and not info["fallback"]


def test_exportar_por_marcadores_no_pisa_lo_que_ya_existe(tmp_path, ventana, media):
    ventana._place_video(media["mudo"])
    ventana._seek(0.0)
    ventana.add_marker("Uno")
    ventana._seek(1.0)
    ventana.add_marker("Dos")
    previo = tmp_path / "01 - Uno.mp4"
    previo.write_bytes(b"entrega anterior")
    trabajos = ventana.queue_marker_exports(tmp_path, by_name("Tamaño de la secuencia"),
                                            "Borrador", False)
    assert [t.path.name for t in trabajos] == ["01 - Uno (2).mp4", "02 - Dos.mp4"]
    assert ventana.render_queue.wait(120)
    assert previo.read_bytes() == b"entrega anterior"
    assert "(2)" in ventana.statusBar().currentMessage()


def test_exportar_por_marcadores_no_pisa_el_material_del_proyecto(tmp_path, ventana, media,
                                                                 monkeypatch):
    ventana._place_video(media["mudo"])
    ventana._seek(0.0)
    ventana.add_marker("Uno")
    ventana._seek(1.0)
    ventana.add_marker("Dos")
    en_uso = tmp_path / "01 - Uno.mp4"
    monkeypatch.setattr(type(ventana), "_media_in_use",
                        lambda self, destino: destino == en_uso)
    trabajos = ventana.queue_marker_exports(tmp_path, by_name("Tamaño de la secuencia"),
                                            "Borrador", False)
    assert trabajos[0].path.name == "01 - Uno (2).mp4"
    ventana.render_queue.wait(120)


def test_un_preset_propio_con_nombre_de_fabrica_se_renombra(tmp_path):
    presets_path().parent.mkdir(parents=True, exist_ok=True)
    presets_path().write_text(
        '[{"name": "YouTube 1080p", "kind": "video", "short_side": 720, "extension": ".mp4",'
        ' "description": "mío", "quality": "Alta", "fps": 24.0},'
        ' {"name": "YouTube 1080p (propio)", "kind": "video", "short_side": 480,'
        '  "extension": ".mp4", "description": "otro", "quality": null, "fps": null}]',
        encoding="utf-8")
    nombres = [p.name for p in all_presets()]
    assert nombres.count("YouTube 1080p") == 1
    assert by_name("YouTube 1080p").bitrate_mbps == 16.0 and not by_name("YouTube 1080p").user
    mio = by_name("YouTube 1080p (propio)")
    assert mio.user and mio.short_side == 720 and mio.fps == 24.0
    assert by_name("YouTube 1080p (propio) (propio)").short_side == 480


def test_la_extension_se_cambia_no_se_duplica(tmp_path, ventana, media):
    from pathlib import Path

    assert codecs.con_extension(Path("video.mov"), ".mp4") == Path("video.mp4")
    assert codecs.con_extension(Path("video.mp4"), ".mp4") == Path("video.mp4")
    assert codecs.con_extension(Path("corte final v1.2"), ".mp4") == Path("corte final v1.2.mp4")
    assert codecs.con_extension(Path("sin_extension"), ".mov") == Path("sin_extension.mov")
    from vortex_studio.ui.main_window import _con_extension

    assert _con_extension(Path("a/video.mkv"), ".mp4") == Path("a/video.mp4")

    ventana._place_video(media["mudo"])
    dialogo = ExportDialog(ventana, 0.0, 2.0, ventana.sequence, base_dir=tmp_path)
    dialogo._salida.setText(str(tmp_path / "video.mov"))
    assert dialogo.output_path() == tmp_path / "video.mp4"
    dialogo._salida.setText(str(tmp_path / "sin"))
    assert dialogo.output_path() == tmp_path / "sin.mp4"


def test_las_rutas_relativas_cuelgan_del_proyecto(tmp_path, ventana, media):
    from pathlib import Path

    ventana._place_video(media["mudo"])
    ventana._path = tmp_path / "proyecto.vortex"
    assert ventana._export_base_dir() == tmp_path
    dialogo = ExportDialog(ventana, 0.0, 2.0, ventana.sequence, base_dir=ventana._export_base_dir())
    dialogo._salida.setText("entregas/final")
    assert dialogo.output_path() == tmp_path / "entregas" / "final.mp4"
    ventana._path = None
    assert ventana._export_base_dir() in (Path.home() / "Videos", Path.home())


@pytest.mark.skipif(not codecs.nvenc_available("h264"), reason="Esta máquina no tiene NVENC")
def test_el_dialogo_avisa_que_el_paralelo_no_usa_nvenc(ventana, media):
    ventana._place_video(media["mudo"])
    dialogo = ExportDialog(ventana, 0.0, 6.0, ventana.sequence)
    dialogo._preset.setCurrentText("H.264 1080p")
    assert "NVIDIA" in dialogo._resumen.text() and dialogo._nota_paralelo.isHidden()
    dialogo._parallel.setChecked(True)
    assert not dialogo._nota_paralelo.isHidden()
    assert "procesador" in dialogo._nota_paralelo.text()
    assert "NVIDIA" not in dialogo._resumen.text()

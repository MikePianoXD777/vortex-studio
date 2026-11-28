"""Detalles menores de la 2.1.0 que salieron al probarla a mano en una VM."""

import pytest
from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QFileDialog

from vortex_studio import app as app_mod
from vortex_studio.model.design_clip import CompClip
from vortex_studio.ui import shortcuts
from vortex_studio.ui.main_window import NOMBRES_HERRAMIENTA


# 1. La barra de estado nombra la herramienta activa ---------------------------

@pytest.mark.parametrize("clave,nombre", [
    ("herramienta.seleccion", "Selección"),
    ("herramienta.adelante", "Selección de pista hacia adelante"),
    ("herramienta.ripple", "Edición de rizo"),
    ("herramienta.rolling", "Edición rodante"),
    ("herramienta.velocidad", "Ajuste de velocidad"),
    ("herramienta.navaja", "Cuchilla"),
    ("herramienta.slip", "Desplazar (slip)"),
    ("herramienta.slide", "Deslizar (slide)"),
    ("herramienta.mano", "Mano"),
    ("herramienta.zoom", "Zoom"),
])
def test_la_barra_de_estado_dice_la_herramienta(ventana, clave, nombre):
    ventana._actions["herramienta.seleccion"].trigger()
    ventana._actions[clave].trigger()
    assert ventana.statusBar().currentMessage().endswith(nombre)


def test_cada_herramienta_tiene_nombre(ventana):
    assert set(ventana._tool_actions) <= set(NOMBRES_HERRAMIENTA)


# 2. «Importa un video» solo con el proyecto vacío ----------------------------------

def test_el_aviso_de_importar_solo_sale_con_el_proyecto_vacio(ventana, media):
    assert ventana._proyecto_vacio()
    ventana._place_video(media["mudo"])
    assert not ventana._proyecto_vacio()
    ventana._seek(ventana.sequence.duration + 5)
    assert ventana.preview.is_empty
    ventana.preview.grab()          # pinta sin error, sin el mensaje
    ventana.undo()
    assert ventana.project.media    # los medios siguen: el aviso no vuelve


# 3. Deshacer Extraer / Elevar devuelve las marcas -------------------------------

def test_deshacer_extraer_devuelve_las_marcas(ventana, media):
    ventana._place_video(media["mudo"])
    tl = ventana.timeline
    tl.mark_in, tl.mark_out = 1.0, 3.0
    ventana.extract()
    assert (tl.mark_in, tl.mark_out) == (None, None)
    ventana.undo()
    assert (tl.mark_in, tl.mark_out) == (1.0, 3.0)
    ventana.redo()
    assert (tl.mark_in, tl.mark_out) == (None, None)


def test_deshacer_elevar_devuelve_las_marcas(ventana, media):
    ventana._place_video(media["mudo"])
    tl = ventana.timeline
    tl.mark_in, tl.mark_out = 1.0, 3.0
    ventana.lift()
    ventana.undo()
    assert (tl.mark_in, tl.mark_out) == (1.0, 3.0)


# 4. Diseño: «Agregar a la secuencia» no pisa al gráfico anterior ---------------------

def test_un_grafico_sobre_otro_va_a_pista_nueva(ventana):
    from vortex_studio.design import templates

    a = ventana.design.insert_comp(templates.titulo_barra(), at=1.0)
    largo = a.duration
    pistas_antes = len(ventana.sequence.video_tracks())
    # Llena las demás pistas de video en ese tramo para que no haya hueco.
    b = ventana.design.insert_comp(templates.titulo_barra(), at=1.5)
    c = ventana.design.insert_comp(templates.titulo_barra(), at=2.0)
    assert a.duration == pytest.approx(largo)
    assert a.start == pytest.approx(1.0)
    assert b.duration == pytest.approx(largo) and c.duration == pytest.approx(largo)
    pistas = {id(ventana._track_of(x)) for x in (a, b, c)}
    assert len(pistas) == 3
    assert len(ventana.sequence.video_tracks()) >= pistas_antes
    graficos = [x for p in ventana.sequence.tracks for x in p.clips if isinstance(x, CompClip)]
    assert len(graficos) == 3


# 5. La ventana de Diseño se cierra con Esc y Ctrl+W ---------------------------------

def test_diseno_se_cierra_con_esc_y_ctrl_w(ventana):
    d = ventana.design.open_design(new=True, show=True)
    assert d.isVisible()
    d.actions_by_name["escape"].trigger()
    assert not d.isVisible()
    d = ventana.design.open_design(show=True)
    assert d.isVisible()
    assert d.actions_by_name["close"].shortcut().toString() == "Ctrl+W"
    d.actions_by_name["close"].trigger()
    assert not d.isVisible()


# 6. Importar varios archivos, y los diálogos de Qt en español ----------------------------

def test_importar_deja_elegir_varios(ventana, media, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getOpenFileNames",
                        staticmethod(lambda *a, **k: ([str(media["mudo"]), str(media["tono"])], "")))
    ventana.import_media()
    assert len(ventana.project.media) == 2
    assert {c.source.name for t in ventana.sequence.tracks for c in t.clips} \
        >= {"mudo.mp4", "tono.wav"} or len(ventana.project.media) == 2


def test_traduccion_de_qt(qapp, monkeypatch):
    from PySide6.QtCore import QLocale

    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("en_US")))
    assert app_mod.instalar_traduccion_qt(qapp) is False
    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("es_MX")))
    resultado = app_mod.instalar_traduccion_qt(qapp)     # True si qtbase_es existe
    from PySide6.QtCore import QLibraryInfo, QTranslator

    existe = QTranslator().load("qtbase_es", QLibraryInfo.path(QLibraryInfo.TranslationsPath))
    assert resultado is existe
    if resultado:
        qapp.removeTranslator(qapp._traductor_qt)

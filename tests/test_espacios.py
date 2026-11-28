"""Espacios de trabajo: la barra, los seis de fábrica, guardarlos y los atajos."""

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence

from vortex_studio.ui import shortcuts
from vortex_studio.ui.settings import load_settings
from vortex_studio.ui.workspaces import FACTORY, SHORTCUT_COUNT


@pytest.fixture
def config_propia(tmp_path, monkeypatch):
    """Cada prueba con su propio ajustes.json: los espacios se guardan ahí."""
    monkeypatch.setenv("VORTEX_CONFIG_DIR", str(tmp_path / "config"))
    return tmp_path / "config"


def visible(ventana, *nombres) -> dict:
    return {n: not getattr(ventana, n).isHidden() for n in nombres}


def test_la_barra_trae_los_seis_de_fabrica(config_propia, ventana):
    assert ventana.workspaces.names == list(FACTORY)
    assert list(ventana.workspaces.bar._buttons) == list(FACTORY)
    assert ventana.workspaces.bar.button("Edición").isChecked()


def test_al_arrancar_la_disposicion_no_cambia(config_propia, ventana):
    v = visible(ventana, "media_bin", "panel", "mixer_panel", "scopes", "essential_panel")
    assert v == {"media_bin": True, "panel": True, "mixer_panel": False,
                 "scopes": False, "essential_panel": False}


def test_color_muestra_los_scopes_y_el_panel_de_color(config_propia, ventana):
    ventana.workspaces.apply("Color")
    v = visible(ventana, "scopes", "panel", "media_bin", "mixer_panel")
    assert v == {"scopes": True, "panel": True, "media_bin": False, "mixer_panel": False}
    assert ventana.panel.current_is(ventana.color_panel)
    assert ventana.workspaces.current == "Color"
    assert ventana.workspaces.bar.button("Color").isChecked()


def test_audio_muestra_el_mezclador_y_audio_esencial(config_propia, ventana):
    ventana.workspaces.apply("Audio")
    assert visible(ventana, "mixer_panel", "essential_panel", "scopes") == {
        "mixer_panel": True, "essential_panel": True, "scopes": False}


def test_efectos_muestra_efectos_y_keyframes(config_propia, ventana):
    ventana.workspaces.apply("Efectos")
    assert visible(ventana, "effects_dock", "panel", "keyframe_editor", "mixer_panel") == {
        "effects_dock": True, "panel": True, "keyframe_editor": True, "mixer_panel": False}


def test_graficos_muestra_texto_y_la_pestana_de_texto_de_medios(config_propia, ventana):
    ventana.workspaces.apply("Gráficos")
    assert visible(ventana, "text_panel_dock", "panel", "media_bin") == {
        "text_panel_dock": True, "panel": True, "media_bin": True}
    assert ventana.panel.current_is(ventana.text_panel)
    assert ventana.media_bin.pages.currentIndex() == 1


def test_graficos_trae_graficos_esenciales_junto_a_medios(config_propia, ventana):
    ventana.workspaces.apply("Gráficos")
    assert not ventana.graphics_panel.isHidden()
    assert ventana.media_bin in ventana.tabifiedDockWidgets(ventana.graphics_panel)
    ventana.workspaces.apply("Color")
    assert ventana.graphics_panel.isHidden()


def test_montaje_deja_los_medios_grandes_en_iconos(config_propia, ventana):
    ventana.workspaces.apply("Montaje")
    assert visible(ventana, "media_bin", "panel", "effects_dock") == {
        "media_bin": True, "panel": False, "effects_dock": False}
    assert ventana.media_bin.width() > 400
    assert ventana.source_monitor.isVisible()


def test_volver_a_edicion_regresa_lo_de_siempre(config_propia, ventana):
    ventana.workspaces.apply("Audio")
    ventana.workspaces.apply("Edición")
    assert visible(ventana, "media_bin", "panel", "mixer_panel") == {
        "media_bin": True, "panel": True, "mixer_panel": False}


def test_cambiar_deja_la_ventana_repintando(config_propia, ventana):
    for nombre in FACTORY:
        ventana.workspaces.apply(nombre)
        assert ventana.updatesEnabled()


def test_restablecer_regresa_al_diseno_guardado(config_propia, ventana):
    ventana.workspaces.apply("Color")
    ventana.scopes.hide()
    ventana.media_bin.show()
    ventana.workspaces.reset()
    assert visible(ventana, "scopes", "media_bin") == {"scopes": True, "media_bin": False}


def test_guardar_los_cambios_se_recuerda_en_los_ajustes(config_propia, ventana):
    ventana.workspaces.apply("Color")
    ventana.mixer_panel.show()
    ventana.workspaces.save_current()
    ventana.workspaces.apply("Edición")
    assert ventana.mixer_panel.isHidden()
    ventana.workspaces.apply("Color")
    assert not ventana.mixer_panel.isHidden()
    assert "Color" in load_settings()["espacios"]["guardados"]


def test_lo_guardado_vuelve_en_otra_sesion(config_propia, ventana, qapp):
    from vortex_studio.ui.workspaces import Workspaces

    ventana.workspaces.apply("Efectos")
    ventana.mixer_panel.show()
    ventana.workspaces.save_current()
    otra = Workspaces(ventana)
    assert otra.current == "Efectos"
    assert "Efectos" in otra._saved
    ventana.workspaces.apply("Edición")
    otra.apply("Efectos")
    assert not ventana.mixer_panel.isHidden()


def test_no_se_guarda_en_el_proyecto(config_propia, ventana):
    from vortex_studio.model.serialize import project_to_dict

    ventana.workspaces.save_current()
    assert "espacios" not in json.dumps(project_to_dict(ventana.project))


def test_guardar_como_espacio_nuevo(config_propia, ventana):
    ventana.workspaces.apply("Audio")
    assert ventana.workspaces.save_as("Mi mezcla")
    assert ventana.workspaces.names[-1] == "Mi mezcla"
    assert ventana.workspaces.bar.button("Mi mezcla").isChecked()
    assert not ventana.workspaces.save_as("Mi mezcla")       # el nombre ya existe
    assert not ventana.workspaces.save_as("   ")
    ventana.workspaces.apply("Color")
    ventana.workspaces.apply("Mi mezcla")
    assert not ventana.mixer_panel.isHidden()


def test_editar_renombra_borra_y_ordena(config_propia, ventana):
    w = ventana.workspaces
    w.edit([("Montaje", "Montaje"), ("Color", "Color fino"), ("Edición", "Edición")])
    assert w.names == ["Montaje", "Color fino", "Edición"]
    assert w.bar.button("Color fino") is not None and w.bar.button("Audio") is None
    w.apply("Color fino")                           # el renombrado conserva su diseño de fábrica
    assert not ventana.scopes.isHidden()
    assert load_settings()["espacios"]["orden"] == ["Montaje", "Color fino", "Edición"]
    w.edit([("Edición", "Edición")])                # no se puede quedar sin espacios
    assert w.names == ["Edición"]


def test_editar_dialogo_no_deja_borrar_el_ultimo(config_propia, ventana, qapp):
    from vortex_studio.ui.workspaces import EditDialog

    d = EditDialog(ventana, ["A", "B"])
    d.list.setCurrentRow(0)
    d._delete()
    d._delete()
    assert d.names() == ["B"]
    d._move(1)
    assert d.result_rows() == [("B", "B")]


def test_los_atajos_alt_numero_cambian_de_espacio(config_propia, ventana):
    for numero, nombre in enumerate(FACTORY, 1):
        accion = ventana._actions[f"ventana.espacio_{numero}"]
        assert accion.shortcut().toString(QKeySequence.PortableText) == f"Alt+{numero}"
        accion.trigger()
        assert ventana.workspaces.current == nombre


def test_los_atajos_no_chocan_en_ninguna_distribucion():
    claves = [f"ventana.espacio_{n}" for n in range(1, SHORTCUT_COUNT + 1)]
    for nombre in ("premiere", "clasico"):
        mapa = shortcuts.layout(nombre)
        teclas = [t for t in mapa.values() if t]
        assert len(teclas) == len(set(teclas)), nombre
        for clave in claves:
            assert mapa[clave] == f"Alt+{clave[-1]}"
        assert not any(shortcuts.uses_altgr(t) for t in teclas)
        # Alt+Mayús cambia el idioma del teclado en Windows y en Vortexine's OS
        # (grp:alt_shift_toggle): la app nunca recibe la Mayús.
        assert not [t for t in teclas if "Alt+Shift" in t or "Shift+Alt" in t], nombre
    assert shortcuts.validate({})[1] == []


def test_alt_numero_con_tecla_de_verdad_cambia_de_espacio(config_propia, ventana, qapp):
    from PySide6.QtTest import QTest
    ventana.show()
    qapp.processEvents()
    QTest.keyClick(ventana, Qt.Key_3, Qt.AltModifier)
    qapp.processEvents()
    assert ventana.workspaces.current == "Audio"


def test_la_barra_cambia_al_hacer_clic(config_propia, ventana):
    ventana.workspaces.bar.button("Audio").click()
    assert ventana.workspaces.current == "Audio"
    assert not ventana.mixer_panel.isHidden()


def test_el_menu_ventana_lista_los_espacios(config_propia, ventana):
    acciones = {a.text() for a in ventana.workspaces.actions if a.isVisible()}
    assert acciones == set(FACTORY)
    assert set(ventana.workspaces.menu_actions) == {"reset", "save", "save_as", "edit"}
    ventana.workspaces.apply("Audio")
    marcadas = [a.text() for a in ventana.workspaces.actions if a.isChecked()]
    assert marcadas == ["Audio"]


# --- correcciones de la revisión ---------------------------------------------

@pytest.mark.parametrize("orden", [
    ["", "Color"], ["Color", "Color"], [3, None, {}], "no es lista", {"a": 1}, [],
    ["  Color "], ["Edición", ""],
])
def test_un_orden_danado_no_borra_los_de_fabrica(config_propia, ventana, orden):
    from vortex_studio.ui.settings import save_settings
    from vortex_studio.ui.workspaces import Workspaces

    save_settings({"espacios": {"orden": orden, "actual": "Color", "guardados": {}}})
    w = Workspaces(ventana)
    assert set(FACTORY) <= set(w.names) and len(w.names) == len(set(w.names))


def test_un_orden_sano_se_respeta(config_propia, ventana):
    from vortex_studio.ui.settings import save_settings
    from vortex_studio.ui.workspaces import Workspaces

    save_settings({"espacios": {"orden": ["Montaje", "Color"], "actual": "Color",
                                "guardados": {}}})
    assert Workspaces(ventana).names == ["Montaje", "Color"]


def test_restaurar_los_de_fabrica_en_editar(config_propia, ventana):
    from vortex_studio.ui.workspaces import EditDialog

    w = ventana.workspaces
    w.apply("Color")
    ventana.mixer_panel.show()
    w.save_current()
    w.save_as("Mío")
    w.edit([("Edición", "Edición"), ("Mío", "Mío")])            # borra cinco de fábrica
    assert "Color" not in w.names
    d = EditDialog(ventana, w.names)
    d.restore_factory()
    assert d.names() == list(FACTORY) + ["Mío"]
    w.edit(d.result_rows(), d.restore_requested)
    assert w.names == list(FACTORY) + ["Mío"]
    assert "Color" not in w._saved and "Mío" in w._saved        # lo guardado de Color se olvidó
    w.apply("Color")
    assert ventana.mixer_panel.isHidden()


def test_apply_con_estado_guardado_tambien_pone_la_pagina(config_propia, ventana):
    w = ventana.workspaces
    w.apply("Color")
    w.save_current()
    ventana.panel.show_page(ventana.clip_panel)
    w.apply("Edición")
    w.apply("Color")                                            # ahora con estado guardado
    assert ventana.panel.current_is(ventana.color_panel)


def test_ajustes_ilegibles_se_respaldan_y_se_escribe_atomico(config_propia, tmp_path):
    from vortex_studio.ui import settings

    ruta = settings.settings_path()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("{esto no es json", encoding="utf-8")
    settings.save_settings({"proxies": True})
    assert (ruta.parent / "ajustes.json.dañado").read_text(encoding="utf-8") == "{esto no es json"
    assert json.loads(ruta.read_text(encoding="utf-8")) == {"proxies": True}
    assert not (ruta.parent / "ajustes.json.tmp").exists()
    settings.save_settings({"otro": 1})                         # uno sano no se respalda otra vez
    (ruta.parent / "ajustes.json.dañado").unlink()
    settings.save_settings({"mas": 2})
    assert not (ruta.parent / "ajustes.json.dañado").exists()
    assert settings.load_settings() == {"proxies": True, "otro": 1, "mas": 2}


def test_ajustes_con_otra_forma_tambien_se_respaldan(config_propia):
    from vortex_studio.ui import settings

    ruta = settings.settings_path()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("[1, 2]", encoding="utf-8")
    settings.save_settings({"a": 1})
    assert (ruta.parent / "ajustes.json.dañado").exists()

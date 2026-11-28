"""La ventana de Diseño: la sesión (el puente con el lienzo de Photo), la
línea de tiempo de capas y lo que se hace desde los paneles."""

import gc

import pytest
from ayuda_diseno import caja, centro_de_masa, comp_vacia, pixeles, texto
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtTest import QTest

from vortex_studio.design import link, templates
from vortex_studio.design import model as dm
from vortex_studio.model import keyframes as kf
from vortex_studio.photo.document import KIND_SHAPE, KIND_TEXT
from vortex_studio.ui.design import timeline as tl
from vortex_studio.ui.design.window import DesignWindow, clock


@pytest.fixture
def diseno(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("VORTEX_CONFIG_DIR", str(tmp_path / "config"))
    w = DesignWindow()
    w.resize(1440, 860)
    w.show()
    qapp.processEvents()
    yield w
    w.close()
    w.deleteLater()
    qapp.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()
    gc.collect()


@pytest.fixture
def con_caja(diseno):
    """La ventana con una composición de 4 s y una caja roja."""
    comp = comp_vacia(640, 360, duracion=4.0)
    cl = caja(comp, cx=320, cy=180, ancho=120, alto=60)
    diseno.add_comp(comp)
    return diseno, diseno.session, cl


# --- la sesión ---------------------------------------------------------------------

def test_abre_con_una_composicion_vacia(diseno):
    s = diseno.session
    assert len(diseno.project.comps) == 1
    assert s.comp is diseno.project.comps[0]
    assert (s.doc.width, s.doc.height) == (s.comp.width, s.comp.height)
    assert link.get(s.comp.id) is not None, "queda publicada para el timeline"


def test_el_lienzo_ve_la_composicion_en_el_instante_actual(con_caja):
    d, s, cl = con_caja
    dm.toggle_stopwatch(cl, "position", 0.0)
    dm.set_value(cl, "position", (520.0, 180.0), 2.0)
    s.change("preparar")
    s.set_time(0.0)
    assert s.doc.layer(cl.id).transform.cx == pytest.approx(320.0)
    s.set_time(2.0)
    assert s.doc.layer(cl.id).transform.cx == pytest.approx(520.0)
    d.canvas.flush()
    assert d.canvas._frame is not None


def test_mover_en_el_lienzo_sin_cronometro_cambia_el_valor_fijo(con_caja):
    d, s, cl = con_caja
    s.set_time(1.0)
    s.select([cl.id])
    s.move_selected(40, 10)
    assert (cl.layer.transform.cx, cl.layer.transform.cy) == (360.0, 190.0)
    assert not dm.is_animated(cl, "position")


def test_mover_en_el_lienzo_con_cronometro_pone_un_keyframe(con_caja):
    d, s, cl = con_caja
    s.toggle_stopwatch(cl, "position")
    s.set_time(2.0)
    s.select([cl.id])
    s.move_selected(100, 0)
    assert dm.key_times(cl, "position") == [0.0, 2.0]
    assert dm.prop_value(cl, "position", 0.0)[0] == pytest.approx(320.0)
    assert dm.prop_value(cl, "position", 2.0)[0] == pytest.approx(420.0)
    s.set_time(1.0)
    assert 320.0 < s.doc.layer(cl.id).transform.cx < 420.0


def test_lo_que_no_esta_animado_no_gana_keyframes_al_mover(con_caja):
    d, s, cl = con_caja
    s.toggle_stopwatch(cl, "position")
    s.set_time(1.0)
    s.select([cl.id])
    s.move_selected(10, 0)
    assert set(cl.anim) == {"x", "y"}


def test_agregar_texto_y_forma_crea_capas_de_la_composicion(con_caja):
    d, s, cl = con_caja
    s.set_time(1.5)
    capa = s.add_text(0)
    nueva = s.comp.layer(capa.id)
    assert nueva is not None and nueva.kind == KIND_TEXT
    assert nueva.inp == pytest.approx(1.5), "entra donde está el cursor"
    assert nueva.out == pytest.approx(4.0)
    forma = s.add_shape("ellipse")
    assert s.comp.layer(forma.id).kind == KIND_SHAPE
    assert s.comp.layers[-1].id == forma.id
    assert len(s.doc.layers) == 3


def test_borrar_y_duplicar(con_caja):
    d, s, cl = con_caja
    s.toggle_stopwatch(cl, "position")
    s.set_time(1.0)
    s.set_prop(cl, "position", (400.0, 180.0))
    cl.anim_in = "Subir"
    s.select([cl.id])
    copias = s.duplicate_selected()
    assert len(s.comp.layers) == 2
    copia = s.comp.layer(copias[0].id)
    assert copia.id != cl.id and copia.anim_in == "Subir"
    assert dm.key_times(copia, "position") == [0.0, 1.0], "la copia lleva los keyframes"
    assert copia.anim["x"][0][1] != cl.anim["x"][0][1], "y queda corrida para que se vea"
    s.delete_selected()
    assert [c.id for c in s.comp.layers] == [cl.id]


def test_deshacer_y_rehacer_conservan_el_mismo_objeto(con_caja):
    """El proyecto y los clips apuntan a la composición: deshacer no la cambia por otra."""
    d, s, cl = con_caja
    comp = s.comp
    s.set_prop(cl, "opacity", 30.0)
    s.toggle_stopwatch(cl, "rotation")
    assert d.btn_undo.isEnabled()
    d.undo()
    d.undo()
    assert s.comp is comp and comp is d.project.comps[-1]
    actual = comp.layers[0]
    assert dm.prop_value(actual, "opacity", 0.0) == (100.0,)
    assert not dm.is_animated(actual, "rotation")
    d.redo()
    assert dm.prop_value(comp.layers[0], "opacity", 0.0) == (30.0,)
    assert link.get(comp.id).layers[0].layer.opacity == pytest.approx(0.3)


def test_el_tiempo_se_ajusta_al_cuadro_y_a_la_composicion(con_caja):
    d, s, cl = con_caja
    s.set_time(1.017)
    assert s.time == pytest.approx(1.0333, abs=1e-3)
    s.set_time(99.0)
    assert s.time == pytest.approx(4.0 - 1 / 30)
    s.set_time(-3.0)
    assert s.time == 0.0
    s.step(3)
    assert s.time == pytest.approx(0.1)
    assert d.time_label.text() == "0:00:03"
    assert clock(61.5, 30.0) == "1:01:15"


def test_reproducir_avanza_con_el_reloj_y_manda_cuadros_al_lienzo(con_caja, qapp):
    d, s, cl = con_caja
    cuadros = []
    s.on_frame = lambda img, escala: cuadros.append((img.width(), escala))
    s.play()
    assert s.playing and d.btn_play.toolTip().startswith("Pausar")
    QTest.qWait(160)
    qapp.processEvents()
    assert s.time > 0.05
    assert cuadros, "no llegó ningún cuadro"
    ancho, escala = cuadros[-1]
    assert ancho == pytest.approx(640 * escala, abs=1)
    assert s.last_frame_ms > 0
    s.pause()
    assert not s.playing
    assert s.time == pytest.approx(s.comp.snap(s.time)), "al pausar cae en un cuadro"


def test_al_llegar_al_final_repite_o_se_detiene(con_caja):
    d, s, cl = con_caja
    s.play()
    s._origin = 10.0            # como si ya hubiera pasado el final
    s._tick()
    assert s.playing and s.time == 0.0, "con repetir, vuelve a empezar"
    s.loop = False
    s._origin = 10.0
    s._tick()
    assert not s.playing and s.time == pytest.approx(s.last_time())


def test_la_escala_al_reproducir_no_pasa_de_la_elegida(con_caja):
    d, s, cl = con_caja
    d.canvas.set_zoom(1.0)
    d.quality.setCurrentIndex(d.quality.findData(0.25))
    assert d._play_scale() == pytest.approx(0.25)
    d.quality.setCurrentIndex(d.quality.findData(1.0))
    assert d._play_scale() == pytest.approx(1.0)
    d.canvas.set_zoom(0.3)
    assert d._play_scale() <= 0.3 * d.canvas.devicePixelRatioF() + 1e-6, "no más de lo que se ve"


def test_entrada_de_un_clic_desde_la_sesion(con_caja):
    d, s, cl = con_caja
    assert not s.apply_preset("Zoom"), "sin capa elegida no hace nada"
    s.select([cl.id])
    assert s.apply_preset("Zoom")
    assert cl.anim_in == "Zoom" and s.playing, "se reproduce para que se vea"
    s.pause()
    assert s.apply_preset("Aparecer", out=True) and cl.anim_out == "Aparecer"
    assert s.apply_preset("") and cl.anim_in == ""
    assert s.history.undo_label.startswith("Entrada")


def test_las_entradas_de_texto_no_se_aplican_a_una_forma(con_caja):
    d, s, cl = con_caja
    s.select([cl.id])
    s.apply_preset("Escribirse", "char")
    s.pause()
    assert cl.anim_in == ""


def test_contador_y_convertir_en_keyframes(con_caja):
    d, s, cl = con_caja
    capa = s.add_text(0)
    t = s.comp.layer(capa.id)
    t.layer.text = "2500"
    s.select([t.id])
    assert s.apply_counter() and t.counter.enabled
    s.select([cl.id])
    assert not s.apply_counter()
    assert not s.bake_presets()
    s.apply_preset("Subir")
    s.pause()
    assert s.bake_presets()
    assert cl.anim_in == "" and dm.is_animated(cl, "position")


def test_emparentar_desde_la_sesion(con_caja):
    d, s, cl = con_caja
    otra = s.comp.layer(s.add_shape("rect").id)
    assert s.set_parent(otra, cl.id) and otra.parent == cl.id
    avisos = []
    s.message.connect(avisos.append)
    assert not s.set_parent(cl, otra.id)
    assert avisos
    assert s.set_parent(otra, "") and otra.parent == ""


def test_saltar_entre_keyframes(con_caja):
    d, s, cl = con_caja
    s.toggle_stopwatch(cl, "opacity")
    s.set_time(1.0)
    s.set_prop(cl, "opacity", 50.0)
    s.set_time(3.0)
    s.set_prop(cl, "opacity", 0.0)
    s.set_time(2.0)
    d.jump_key(-1)
    assert s.time == pytest.approx(1.0)
    d.jump_key(1)
    assert s.time == pytest.approx(3.0)
    d.jump_key(1)
    assert s.time == pytest.approx(3.0), "no hay más adelante"
    s.toggle_key(cl, "opacity")
    assert dm.key_times(cl, "opacity") == [0.0, 1.0]
    s.toggle_key(cl, "opacity")
    assert dm.key_times(cl, "opacity") == [0.0, 1.0, 3.0]


# --- la línea de tiempo de capas ---------------------------------------------------------

def test_una_fila_por_capa_la_de_arriba_primero(con_caja):
    d, s, cl = con_caja
    arriba = s.comp.layer(s.add_shape("rect").id)
    t = d.timeline
    assert [f[1].id for f in t.rows()] == [arriba.id, cl.id]
    t.expand(cl.id)
    filas = t.rows()
    assert filas[1] == ("layer", cl)
    assert [f[2].id for f in filas[2:]][:4] == ["position", "scale", "rotation", "opacity"]
    assert t.row_of(cl, "opacity") == 5
    t.expand(cl.id, False)
    assert len(t.rows()) == 2


def test_mover_y_recortar_la_barra(con_caja):
    d, s, cl = con_caja
    t = d.timeline
    s.toggle_stopwatch(cl, "position")
    t.move_layer(cl, 1.0)
    assert (cl.inp, cl.out, cl.offset) == (1.0, 5.0, 1.0)
    assert dm.key_times(cl, "position") == [0.0], "los keyframes viajan con la capa"
    t.trim_layer(cl, inp=2.0)
    t.trim_layer(cl, out=3.0)
    assert (cl.inp, cl.out, cl.offset) == (2.0, 3.0, 1.0), "recortar no corre la animación"
    t.trim_layer(cl, inp=9.0)
    assert cl.inp < cl.out, "siempre queda al menos un cuadro"
    assert s.history.undo_label == "Recortar capa"


def test_mover_keyframes_en_el_tiempo(con_caja):
    d, s, cl = con_caja
    t = d.timeline
    s.toggle_stopwatch(cl, "opacity")
    s.set_time(1.0)
    s.set_prop(cl, "opacity", 0.0)
    nuevos = t.move_keys({(cl.id, "opacity", 1.0)}, 0.5)
    assert nuevos == {(cl.id, "opacity", 1.5)}
    assert dm.key_times(cl, "opacity") == [0.0, 1.5]
    t.selected_keys = set(nuevos)
    t.set_selected_interp(kf.LINEAR)
    assert dm.interp_at(cl, "opacity", 1.5) == kf.LINEAR
    assert t.delete_selected_keys()
    assert dm.key_times(cl, "opacity") == [0.0]
    assert not t.delete_selected_keys()


def test_arrastrar_un_keyframe_con_el_mouse(con_caja, qapp):
    d, s, cl = con_caja
    t = d.timeline
    s.toggle_stopwatch(cl, "opacity")
    s.set_time(1.0)
    s.set_prop(cl, "opacity", 0.0)
    t.expand(cl.id)
    qapp.processEvents()
    fila = t.row_of(cl, "opacity")
    y = int(t.row_top(fila) + tl.ROW / 2)
    x0, x1 = int(t.x_for(1.0)), int(t.x_for(2.0))
    assert t.hit(x0, y)[0] == "key"
    pasos = s.history._index if hasattr(s.history, "_index") else None
    QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, QPoint(x0, y))
    for x in range(x0, x1 + 1, 8):
        QTest.mouseMove(t, QPoint(x, y))
    QTest.mouseMove(t, QPoint(x1, y))
    QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, QPoint(x1, y))
    assert dm.key_times(cl, "opacity") == [0.0, pytest.approx(2.0, abs=0.05)]
    assert s.history.undo_label == "Mover keyframes"
    d.undo()
    assert dm.key_times(s.comp.layers[0], "opacity") == [0.0, 1.0], "todo el arrastre es un solo paso"


def test_arrastrar_la_barra_con_el_mouse_y_mover_el_cursor_en_la_regla(con_caja, qapp):
    d, s, cl = con_caja
    t = d.timeline
    qapp.processEvents()
    QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, QPoint(int(t.x_for(2.0)), 10))
    assert s.time == pytest.approx(2.0, abs=0.04)
    y = int(t.row_top(0) + tl.ROW / 2)
    x0 = int(t.x_for(2.0))
    assert t.hit(x0, y) == ("bar", cl)
    QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, QPoint(x0, y))
    QTest.mouseMove(t, QPoint(x0 + 20, y))
    QTest.mouseMove(t, QPoint(int(t.x_for(2.5)), y))
    QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, QPoint(int(t.x_for(2.5)), y))
    assert cl.inp == pytest.approx(0.5, abs=0.05) and cl.offset == pytest.approx(cl.inp)
    assert s.selection == [cl.id]


def test_clics_del_lado_izquierdo(con_caja, qapp):
    d, s, cl = con_caja
    t = d.timeline
    y = int(t.row_top(0) + tl.ROW / 2)
    assert t.hit(12, y)[0] == "twirl" and t.hit(33, y)[0] == "eye" and t.hit(54, y)[0] == "lock"
    QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, QPoint(33, y))
    assert not cl.layer.visible
    QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, QPoint(12, y))
    assert cl.id in t.expanded
    fila = t.row_of(cl, "scale")
    yp = int(t.row_top(fila) + tl.ROW / 2)
    assert t.hit(38, yp)[0] == "stopwatch"
    QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, QPoint(38, yp))
    assert dm.is_animated(cl, "scale")
    assert t.hit(tl.LEFT - 100, yp)[0] == "value"
    assert t.hit(tl.LEFT - 44 + 15, yp)[0] == "toggle"


def test_arrastrar_el_valor_lo_cambia(con_caja, qapp):
    d, s, cl = con_caja
    t = d.timeline
    t.expand(cl.id)
    fila = t.row_of(cl, "rotation")
    y = int(t.row_top(fila) + tl.ROW / 2)
    x = tl.LEFT - 100
    QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
    QTest.mouseMove(t, QPoint(x + 10, y))
    QTest.mouseMove(t, QPoint(x + 45, y))
    QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, QPoint(x + 45, y))
    assert cl.layer.transform.rotation == pytest.approx(45.0)
    assert s.history.undo_label == "Rotación"


def test_el_zoom_de_la_linea_de_tiempo(con_caja):
    d, s, cl = con_caja
    t = d.timeline
    t.fit()
    assert t.x_for(4.0) <= t.width()
    antes = t.pps
    t.zoom(2.0)
    assert t.pps == pytest.approx(antes * 2)
    assert t.time_for(t.x_for(1.25)) == pytest.approx(1.25)
    t.zoom(0.01)
    assert t.pps >= antes * 0.99, "no se aleja más allá de la composición"
    assert tl.format_value(dm.PROPS["position"], (10.0, 20.5)) == "10.0, 20.5"
    assert tl.format_value(dm.PROPS["opacity"], (50.0,)).startswith("50")


def test_la_linea_de_tiempo_se_pinta(con_caja, qapp):
    d, s, cl = con_caja
    s.toggle_stopwatch(cl, "position")
    s.select([cl.id])
    s.apply_preset("Subir")
    s.pause()
    d.timeline.expand(cl.id)
    qapp.processEvents()
    img = d.timeline.grab().toImage()
    assert not img.isNull() and img.width() > 600
    colores = {img.pixelColor(x, y).name() for x in range(0, img.width(), 7) for y in range(0, img.height(), 5)}
    assert len(colores) > 6


# --- la ventana ----------------------------------------------------------------------------

def test_varias_composiciones_cada_una_con_su_historial(con_caja):
    d, s, cl = con_caja
    primera = s.comp
    s.set_prop(cl, "opacity", 10.0)
    segunda = d.new_comp(ask=False)
    assert s.comp is segunda and segunda.name != primera.name
    assert (segunda.width, segunda.height) == (primera.width, primera.height), "hereda el tamaño"
    assert not s.history.can_undo
    d._comp_picked(d.comp_box.findData(primera.id))
    assert s.comp is primera and s.history.can_undo, "al volver, su Ctrl+Z sigue ahí"
    d.undo()
    assert dm.prop_value(primera.layers[0], "opacity", 0.0) == (100.0,)
    assert d.comp_box.count() == len(d.project.comps) == 3


def test_una_plantilla_se_abre_como_composicion_nueva(diseno):
    plantilla = templates.builtin()[3]
    avisos = []
    diseno.comps_changed.connect(lambda: avisos.append(1))
    diseno.templates_panel.chosen.emit(templates.instantiate(plantilla))
    assert diseno.session.comp.name == plantilla.name
    assert diseno.session.comp.id != plantilla.id
    assert len(diseno.session.doc.layers) == len(plantilla.layers)
    assert avisos
    diseno.templates_panel.chosen.emit(templates.instantiate(plantilla))
    assert diseno.session.comp.name == plantilla.name + " 2", "los nombres no se repiten"


def test_renombrar_duplicar_y_eliminar(con_caja):
    d, s, cl = con_caja
    d.rename_comp("Intro")
    assert s.comp.name == "Intro" and d.comp_box.currentText() == "Intro"
    assert "Intro" in d.windowTitle()
    copia = d.duplicate_comp()
    assert copia.name == "Intro copia" and copia.id != d.project.comps[1].id
    n = len(d.project.comps)
    d.in_use = lambda ident: True
    d.delete_comp()
    assert len(d.project.comps) == n, "con clips en el timeline no se borra"
    d.in_use = lambda ident: False
    d.delete_comp()
    assert len(d.project.comps) == n - 1 and copia not in d.project.comps
    assert link.get(copia.id) is None


def test_al_borrar_la_ultima_queda_una_en_blanco(diseno):
    diseno.delete_comp()
    assert len(diseno.project.comps) == 1 and diseno.session.comp is diseno.project.comps[0]


def test_ajustes_de_la_composicion(con_caja):
    d, s, cl = con_caja
    otra = s.comp.layer(s.add_shape("rect").id)
    otra.out = 2.0
    s.set_time(3.5)
    d.apply_settings({"name": "Vertical", "width": 1080, "height": 1920, "fps": 60.0,
                      "duration": 2.5, "background": "#102030"})
    comp = s.comp
    assert (comp.width, comp.height, comp.fps, comp.duration) == (1080, 1920, 60.0, 2.5)
    assert (s.doc.width, s.doc.height) == (1080, 1920)
    assert cl.out == pytest.approx(2.5), "la que llegaba al final sigue llegando"
    assert otra.out == pytest.approx(2.0), "la que terminaba antes no se estira"
    assert s.time <= s.last_time() + 1e-9
    d.undo()
    assert (s.comp.width, s.comp.duration) == (640, 4.0)


def test_el_dialogo_de_ajustes_lee_y_escribe(con_caja, qapp):
    from vortex_studio.ui.design.panels import CompDialog

    d, s, cl = con_caja
    dialogo = CompDialog(s.comp, d)
    assert dialogo.values()["width"] == 640 and dialogo.values()["background"] is None
    dialogo.size.setCurrentIndex(1)
    dialogo.duration.setValue(8.0)
    dialogo.transparent.setChecked(False)
    v = dialogo.values()
    assert (v["width"], v["height"], v["duration"]) == (1080, 1920, 8.0)
    assert v["background"].startswith("#")
    dialogo.deleteLater()


def test_exportar_como_plantilla_aparece_en_mis_plantillas(con_caja, tmp_path):
    from vortex_studio.design import io as design_io

    d, s, cl = con_caja
    ruta = d.export_template("La mía")
    assert ruta.exists() and ruta.parent == tmp_path / "config" / "plantillas-diseno"
    assert [c.name for _r, c in design_io.user_templates()] == ["La mía"]
    d.templates_panel.rebuild()
    assert any(t.comp.name == "La mía" for t in d.templates_panel.cards)


def test_agregar_a_la_secuencia_avisa_con_la_composicion(con_caja):
    d, s, cl = con_caja
    recibidas = []
    d.add_requested.connect(recibidas.append)
    d.btn_add.click()
    assert recibidas == [s.comp]


def test_el_panel_animar_refleja_la_capa_elegida(con_caja):
    d, s, cl = con_caja
    p = d.animate_panel
    assert not p.in_buttons["Zoom|"].isEnabled()
    s.select([cl.id])
    assert p.in_buttons["Zoom|"].isEnabled()
    assert not p.text_grid.isVisibleTo(p), "lo de texto no sale con una forma"
    p.in_buttons["Zoom|"].click()
    s.pause()
    assert cl.anim_in == "Zoom" and p.in_buttons["Zoom|"].isChecked()
    p.in_time.committed.emit(1.5)
    assert cl.anim_in_time == pytest.approx(1.5)
    p.motion_blur.setChecked(True)
    assert s.comp.motion_blur
    t = s.comp.layer(s.add_text(0).id)
    s.select([t.id])
    d.show_panel("animar")
    assert p.text_grid.isVisibleTo(p)
    p.text_buttons["Subir|char"].click()
    s.pause()
    assert (t.anim_in, t.anim_unit) == ("Subir", "char")
    p.unit.set_value("word", emit=True)
    s.pause()
    assert t.anim_unit == "word"


def test_el_editor_de_curvas_escribe_en_la_capa(con_caja, qapp):
    d, s, cl = con_caja
    s.toggle_stopwatch(cl, "opacity")
    s.set_time(2.0)
    s.set_prop(cl, "opacity", 0.0)
    d.open_curve(cl.id, "opacity")
    dialogo = d.curve_dialog
    grafica = dialogo.graph
    assert [kf.time_of(k) for k in grafica.points] == [0.0, 2.0]
    grafica.selected = 0.0
    dialogo._interp(kf.BEZIER)
    assert dm.interp_at(cl, "opacity", 0.0) == kf.BEZIER
    grafica.move_handle(0.0, 1, 0.2, 100.0)
    grafica.released.emit("Curva")
    assert kf.handles_of(cl.anim["opacity"][0])[0] == pytest.approx(0.1)
    grafica.add_key(1.0)
    grafica.released.emit("Poner keyframe")
    assert dm.key_times(cl, "opacity") == [0.0, 1.0, 2.0]
    dialogo.close()


def test_atajos_de_tiempo(con_caja):
    d, s, cl = con_caja
    a = d.actions_by_name
    a["end"].trigger()
    assert s.time == pytest.approx(s.last_time())
    a["start"].trigger()
    assert s.time == 0.0
    a["frame_next"].trigger()
    assert s.time == pytest.approx(1 / 30)
    s.select([cl.id])
    s.set_time(1.0)
    a["trim_in"].trigger()
    s.set_time(2.0)
    a["trim_out"].trigger()
    assert cl.inp == pytest.approx(1.0) and cl.out == pytest.approx(2.0 + 1 / 30)
    a["reveal"].trigger()
    assert cl.id in d.timeline.expanded
    a["play"].trigger()
    assert s.playing
    a["escape"].trigger()
    assert not s.playing
    assert a["play"].shortcut().toString() == "Space"


def test_la_ventana_se_pinta_entera(con_caja, qapp):
    d, s, cl = con_caja
    d.canvas.flush()
    qapp.processEvents()
    img = d.grab().toImage()
    assert (img.width(), img.height()) == (1440, 860)
    rojo = centro_de_masa(pixeles(s.comp_renderer.render(s.comp, 0.0)))
    assert rojo[0] == pytest.approx(320, abs=1)


def test_el_inicio_ofrece_el_modo_diseno(qapp):
    from vortex_studio.ui.launcher import DISENO, FOTOS, VIDEO, Launcher, ModeCard

    inicio = Launcher("0.0")
    modos = [t.mode for t in inicio.findChildren(ModeCard)]
    assert modos == [VIDEO, FOTOS, DISENO]
    tarjeta = inicio.findChildren(ModeCard)[2]
    tarjeta.clicked.emit(DISENO)
    assert inicio.choice == DISENO
    inicio.deleteLater()


def test_abrir_diseno_desde_el_editor_usa_el_proyecto_del_editor(ventana):
    d = ventana.design.open_design(show=False)
    assert d.project is ventana.project
    assert ventana.project.comps == [d.session.comp]
    comp = d.add_comp(templates.instantiate(templates.builtin()[0]))
    assert comp in ventana.project.comps
    assert comp.id in ventana.design.panel.comp_buttons, "el panel del editor se entera"
    d.btn_add.click()
    assert ventana.timeline.selected.comp_id == comp.id


def test_con_diseno_al_frente_los_atajos_del_editor_no_se_cruzan(ventana):
    from PySide6.QtGui import QAction

    puente = ventana.design
    d = puente.open_design(show=False)
    globales = [a for a in ventana.findChildren(QAction)
                if a.shortcutContext() == Qt.ApplicationShortcut and not a.shortcut().isEmpty()]
    assert globales
    puente._suspend(True)
    assert all(a.shortcutContext() == Qt.WindowShortcut for a in globales)
    assert d.actions_by_name["play"].shortcutContext() == Qt.WindowShortcut
    puente._suspend(False)
    assert all(a.shortcutContext() == Qt.ApplicationShortcut for a in globales)

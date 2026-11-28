"""La composición como clip del editor de video: se ve igual en el preview y
en la exportación, deja pasar lo de abajo, y se actualiza al editarla."""

import av
import numpy as np
import pytest
from ayuda_diseno import ROJO, caja, comp_vacia, texto

from vortex_studio.design import link
from vortex_studio.design import model as dm
from vortex_studio.media.encoder import export_video
from vortex_studio.model.design_clip import CompClip
from vortex_studio.model.serialize import load_project, save_project
from vortex_studio.photo.render import from_qimage


def cuadro(ventana, t, tam=None):
    sec = ventana.sequence
    ancho, alto = tam or (sec.width, sec.height)
    return from_qimage(ventana._renderer().compose(t, ancho, alto))


def comp_de_prueba(ventana, **extra):
    """Una caja roja a la izquierda, del tamaño de la secuencia."""
    sec = ventana.sequence
    comp = comp_vacia(sec.width, sec.height, duracion=3.0, fps=sec.fps, **extra)
    caja(comp, cx=sec.width * 0.25, cy=sec.height * 0.5, ancho=sec.width * 0.25,
         alto=sec.height * 0.25, color=ROJO)
    return comp


@pytest.fixture
def con_grafico(ventana):
    comp = comp_de_prueba(ventana)
    clip = ventana.design.insert_comp(comp)
    return ventana, comp, clip


def test_agregar_a_la_secuencia_pone_un_clip_con_la_duracion_de_la_composicion(con_grafico):
    ventana, comp, clip = con_grafico
    assert isinstance(clip, CompClip)
    assert clip.comp_id == comp.id and clip.duration == pytest.approx(3.0)
    assert clip.scale == pytest.approx(1.0), "entra llenando el cuadro, no al 35 % de una imagen"
    assert comp in ventana.project.comps
    assert any(clip in p.clips for p in ventana.sequence.tracks if p.kind == "video")
    assert ventana.timeline.selected is clip
    assert ventana.sequence.duration == pytest.approx(3.0)


def test_el_grafico_se_ve_en_su_lugar(con_grafico):
    ventana, comp, clip = con_grafico
    sec = ventana.sequence
    img = cuadro(ventana, 1.0)
    dentro = img[sec.height // 2, sec.width // 4]
    assert tuple(dentro[:3]) == (255, 0, 0)
    fuera = img[sec.height // 2, int(sec.width * 0.75)]
    assert tuple(fuera[:3]) == (0, 0, 0)


def test_no_pisa_lo_que_ya_habia_y_deja_ver_el_video_de_abajo(ventana, media):
    ventana._place_video(media["sonoro"])
    antes = cuadro(ventana, 1.0).copy()
    videos = sum(len(p.clips) for p in ventana.sequence.tracks if p.kind == "video")
    ventana._seek(0.0)
    comp = comp_de_prueba(ventana)
    clip = ventana.design.insert_comp(comp)
    assert sum(len(p.clips) for p in ventana.sequence.tracks if p.kind == "video") == videos + 1
    despues = cuadro(ventana, 1.0)
    sec = ventana.sequence
    y, x_dentro, x_fuera = sec.height // 2, sec.width // 4, int(sec.width * 0.75)
    assert tuple(despues[y, x_dentro][:3]) == (255, 0, 0)
    assert np.array_equal(despues[:, x_fuera - 10:x_fuera + 10], antes[:, x_fuera - 10:x_fuera + 10]), \
        "donde el gráfico es transparente se ve el video tal cual"
    assert antes[..., :3].max() > 0, "el video de prueba no es negro"


def test_el_preview_y_la_exportacion_pintan_lo_mismo(con_grafico):
    """El preview compone a menos tamaño; la exportación, al de la secuencia.
    Es el mismo dibujo: reducido, uno cae sobre el otro."""
    ventana, comp, clip = con_grafico
    texto(comp, "Igual", cx=comp.width * 0.6, cy=comp.height * 0.3, ancho=comp.width * 0.5,
          letra=comp.height * 0.15)
    link.publish(comp)
    sec = ventana.sequence
    exportado = next(ventana._frames(1.0, 1.0 + 1 / sec.fps, sec.fps))
    grande = from_qimage(exportado).astype(float)
    chico = cuadro(ventana, 1.0, (sec.width // 2, sec.height // 2)).astype(float)
    reducido = grande.reshape(sec.height // 2, 2, sec.width // 2, 2, 4).mean(axis=(1, 3))
    assert np.abs(reducido[..., :3] - chico[..., :3]).mean() < 2.5
    assert np.array_equal(from_qimage(exportado), cuadro(ventana, 1.0)), \
        "a tamaño completo, exportar y ver son el mismo cuadro"


def test_el_archivo_exportado_trae_el_grafico(tmp_path, con_grafico):
    ventana, comp, clip = con_grafico
    sec = ventana.sequence
    salida = tmp_path / "grafico.mp4"
    total = int(round(1.0 * sec.fps))
    export_video(salida, ventana._frames(0.0, 1.0, sec.fps), total, sec.width, sec.height,
                 sec.fps, "Borrador")
    with av.open(str(salida)) as c:
        img = next(c.decode(video=0)).to_ndarray(format="rgb24")
    y, x = img.shape[0] // 2, img.shape[1] // 4
    r, g, b = (int(v) for v in img[y, x])
    assert r > 180 and g < 70 and b < 70, (r, g, b)
    assert img[y, int(img.shape[1] * 0.75)].max() < 40


def test_editar_la_composicion_actualiza_el_clip(con_grafico):
    ventana, comp, clip = con_grafico
    sec = ventana.sequence
    y, x = sec.height // 2, sec.width // 4
    assert tuple(cuadro(ventana, 1.0)[y, x][:3]) == (255, 0, 0)
    rev = link.revision(comp.id)
    d = ventana.design.open_design(comp.id, show=False)
    cl = d.session.comp.layers[0]
    d.session.change("Color", lambda: setattr(cl.layer, "fill", "#0000ff"))
    assert link.revision(comp.id) != rev
    assert tuple(cuadro(ventana, 1.0)[y, x][:3]) == (0, 0, 255)
    assert ventana._dirty, "el proyecto quedó con cambios"
    d.undo()
    assert tuple(cuadro(ventana, 1.0)[y, x][:3]) == (255, 0, 0), "deshacer en Diseño también llega"


def test_las_animaciones_corren_con_el_tiempo_del_clip(ventana):
    comp = comp_de_prueba(ventana)
    cl = comp.layers[0]
    sec = ventana.sequence
    dm.toggle_stopwatch(cl, "position", 0.0)
    dm.set_value(cl, "position", (sec.width * 0.75, sec.height * 0.5), 2.0)
    clip = ventana.design.insert_comp(comp, at=1.0)
    assert clip.start == pytest.approx(1.0)
    y = sec.height // 2
    assert cuadro(ventana, 1.0)[y, sec.width // 4, 0] == 255, "el segundo 0 de la composición"
    assert cuadro(ventana, 3.0)[y, int(sec.width * 0.75), 0] == 255, "su segundo 2"
    assert cuadro(ventana, 3.0)[y, sec.width // 4, 0] == 0
    clip.in_point = 2.0
    assert cuadro(ventana, 1.0)[y, int(sec.width * 0.75), 0] == 255, "recortado por delante"


def test_doble_clic_abre_la_composicion_en_diseno(con_grafico):
    ventana, comp, clip = con_grafico
    otra = comp_de_prueba(ventana)
    otra.name = "Otra"
    ventana.design.insert_comp(otra, at=5.0)
    d = ventana.design.open_design(show=False)
    assert d.session.comp is not comp or len(ventana.project.comps) == 2
    ventana.timeline.clip_activated.emit(clip)
    assert ventana.design.design.session.comp is comp
    assert not ventana.design.edit_clip(object())


def test_deshacer_en_el_editor_quita_el_clip(con_grafico):
    ventana, comp, clip = con_grafico
    ventana.undo()
    assert not any(isinstance(c, CompClip) for p in ventana.sequence.tracks for c in p.clips)
    ventana.redo()
    assert any(isinstance(c, CompClip) for p in ventana.sequence.tracks for c in p.clips)


def test_cambiar_el_texto_del_clip_no_toca_la_composicion(ventana):
    comp = comp_de_prueba(ventana)
    t = texto(comp, "Original", cx=comp.width * 0.6, cy=comp.height * 0.3,
              ancho=comp.width * 0.6, letra=comp.height * 0.12)
    clip = ventana.design.insert_comp(comp)
    antes = cuadro(ventana, 1.0).copy()
    assert ventana.design.set_override(clip, t.id, "text", "Otro texto más largo")
    assert t.layer.text == "Original"
    assert not np.array_equal(cuadro(ventana, 1.0), antes)
    # Otro clip de la misma composición sigue diciendo lo original.
    otro = ventana.design.insert_comp(comp, at=10.0)
    assert otro.overrides == {}
    assert np.array_equal(cuadro(ventana, 11.0), antes)


def test_los_cambios_del_clip_se_deshacen_con_el_historial_del_editor(ventana):
    comp = comp_de_prueba(ventana)
    cl = comp.layers[0]
    ventana.design.insert_comp(comp)
    clip = ventana.timeline.selected
    sec = ventana.sequence
    y, x = sec.height // 2, sec.width // 4
    ventana.design.set_override(clip, cl.id, "fill", "#00ff00")
    assert tuple(cuadro(ventana, 1.0)[y, x][:3]) == (0, 255, 0)
    ventana.undo()
    assert tuple(cuadro(ventana, 1.0)[y, x][:3]) == (255, 0, 0)
    ventana.redo()
    assert tuple(cuadro(ventana, 1.0)[y, x][:3]) == (0, 255, 0)


def test_escribir_se_ve_al_momento_y_entra_una_sola_vez_al_historial(ventana):
    comp = comp_de_prueba(ventana)
    t = texto(comp, "Hola", cx=comp.width * 0.6, cy=comp.height * 0.3, ancho=comp.width * 0.6,
              letra=comp.height * 0.12)
    clip = ventana.design.insert_comp(comp)
    pasos = ventana.history._index
    for parcial in ("A", "Ad", "Adi", "Adiós"):
        ventana.design.set_override(clip, t.id, "text", parcial, commit=False)
    assert clip.overrides[t.id]["text"] == "Adiós"
    assert ventana.history._index == pasos, "a media escritura no se llena el historial"
    ventana.design.set_override(clip, t.id, "text", "Adiós", commit=True)
    assert ventana.history._index == pasos + 1
    assert not ventana.design.set_override(clip, t.id, "text", "Adiós", commit=True), \
        "salir del campo sin cambiar nada no cuenta"


def test_restablecer_quita_los_cambios_del_clip(con_grafico):
    ventana, comp, clip = con_grafico
    ventana.design.set_override(clip, comp.layers[0].id, "fill", "#00ff00")
    clip = ventana.timeline.selected
    assert ventana.design.reset_overrides(clip)
    assert clip.overrides == {}
    assert not ventana.design.reset_overrides(clip)


def test_campos_que_no_se_pueden_cambiar_por_clip(con_grafico):
    ventana, comp, clip = con_grafico
    assert not ventana.design.set_override(clip, comp.layers[0].id, "locked", True)
    assert clip.overrides == {}


def test_el_clip_mas_largo_que_su_composicion_sostiene_el_ultimo_cuadro(con_grafico):
    ventana, comp, clip = con_grafico
    clip.duration = 6.0
    sec = ventana.sequence
    assert cuadro(ventana, 5.0)[sec.height // 2, sec.width // 4, 0] == 255
    assert ventana.design.fit_duration(clip)
    assert clip.duration == pytest.approx(3.0)


def test_composicion_de_otra_proporcion_cabe_entera(ventana):
    sec = ventana.sequence
    comp = comp_vacia(sec.height, sec.width * 2, duracion=2.0)     # muy vertical
    caja(comp, cx=comp.width / 2, cy=comp.height / 2, ancho=comp.width, alto=comp.height)
    clip = ventana.design.insert_comp(comp)
    img = cuadro(ventana, 0.5)
    assert clip.scale < 1.0
    assert img[2, sec.width // 2, 0] == 255 and img[sec.height - 3, sec.width // 2, 0] == 255
    assert img[sec.height // 2, 2, 0] == 0, "a los lados queda libre"


def test_guardar_y_abrir_conserva_el_grafico(tmp_path, ventana):
    comp = comp_de_prueba(ventana)
    cl = comp.layers[0]
    clip = ventana.design.insert_comp(comp)
    ventana.design.set_override(clip, cl.id, "fill", "#00ff00")
    clip = ventana.timeline.selected
    antes = cuadro(ventana, 1.0).copy()
    ruta = save_project(ventana.project, tmp_path / "con-grafico.vortex")
    link.forget(comp.id)
    proyecto = load_project(ruta)
    assert [c.id for c in proyecto.comps] == [comp.id]
    cargado = next(c for p in proyecto.active.tracks for c in p.clips)
    assert isinstance(cargado, CompClip)
    assert cargado.comp_id == comp.id and cargado.overrides == clip.overrides
    ventana.adopt_project(proyecto, None)
    assert np.array_equal(cuadro(ventana, 1.0), antes)


def test_el_grafico_sin_composicion_avisa_en_vez_de_desaparecer(con_grafico):
    ventana, comp, clip = con_grafico
    ventana.project.comps.clear()
    link.forget(comp.id)
    img = cuadro(ventana, 1.0)
    sec = ventana.sequence
    centro = img[sec.height // 2 - 60:sec.height // 2 + 60, sec.width // 2 - 400:sec.width // 2 + 400]
    assert centro[..., :3].max() > 150, "no se pintó el aviso «Composición no encontrada»"
    assert img[:100, :100, :3].max() == 0, "el aviso es chico: no tapa el cuadro"
    assert not ventana.design.edit_clip(clip)


def test_el_panel_sigue_la_seleccion(con_grafico):
    ventana, comp, clip = con_grafico
    panel = ventana.design.panel
    assert panel.clip is clip
    assert (comp.layers[0].id, "fill") in panel.fields
    ventana.timeline.select(None)
    assert panel.clip is None and panel.fields == {}


def test_el_panel_edita_el_texto_del_clip(ventana, qapp):
    comp = comp_de_prueba(ventana)
    t = texto(comp, "Nombre", cx=comp.width * 0.6, cy=comp.height * 0.3, ancho=comp.width * 0.6,
              letra=comp.height * 0.12)
    ventana.design.insert_comp(comp)
    panel = ventana.design.panel
    campo = panel.fields[(t.id, "text")]
    assert campo.text() == "Nombre"
    campo.setText("Mike")
    campo.textEdited.emit("Mike")
    campo.editingFinished.emit()
    clip = ventana.timeline.selected
    assert clip.overrides[t.id]["text"] == "Mike"
    assert t.layer.text == "Nombre"


def test_composiciones_del_proyecto_en_el_panel_y_en_uso(con_grafico):
    ventana, comp, clip = con_grafico
    panel = ventana.design.panel
    assert comp.id in panel.comp_buttons
    assert ventana.design.comp_in_use(comp.id)
    panel.comp_chosen.emit(comp.id)
    graficos = [c for p in ventana.sequence.tracks for c in p.clips if isinstance(c, CompClip)]
    assert len(graficos) == 2


def test_proyecto_nuevo_no_arrastra_las_composiciones_del_anterior(con_grafico):
    ventana, comp, clip = con_grafico
    ventana._dirty = False
    ventana.new_project()
    assert ventana.project.comps == []
    assert ventana.design.panel.comps == []
    assert ventana.design.panel.clip is None

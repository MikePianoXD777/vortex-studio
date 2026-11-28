"""Máscaras libres con pluma: trazado bezier, calado, modos, animación, ratón y guardado."""

import time

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from vortex_studio.model import Mask, Sequence
from vortex_studio.model import animate
from vortex_studio.model import mask as M
from vortex_studio.model.mask import MaskPath, vertex
from vortex_studio.model.serialize import sequence_from_dict, sequence_to_dict
from vortex_studio.ui import mask_raster
from vortex_studio.ui.compositor import clear_mask_cache


@pytest.fixture(autouse=True)
def sin_cache():
    clear_mask_cache()
    yield
    clear_mask_cache()


def alfa(img, x, y):
    return img.pixelColor(min(img.width() - 1, int(img.width() * x)),
                          min(img.height() - 1, int(img.height() * y))).alpha()


def cuadro(x0=0.25, y0=0.25, x1=0.75, y1=0.75, **kw):
    return MaskPath(points=[vertex(x0, y0), vertex(x1, y0), vertex(x1, y1), vertex(x0, y1)],
                    closed=True, feather=kw.pop("feather", 0.0), **kw)


def mascara(*paths):
    m = Mask()
    m.paths = list(paths)
    return m


# --- la forma cerrada -------------------------------------------------------

def test_un_trazado_sin_cerrar_no_recorta(qapp):
    p = cuadro()
    p.closed = False
    assert mascara(p).is_off
    p.closed = True
    assert not mascara(p).is_off
    assert Mask().is_off


def test_forma_cerrada_sin_curvas(qapp):
    img = mask_raster.mask_image(200, 100, mascara(cuadro()))
    assert alfa(img, 0.5, 0.5) == 255
    assert alfa(img, 0.1, 0.5) == 0
    assert alfa(img, 0.5, 0.1) == 0
    assert alfa(img, 0.9, 0.9) == 0


def test_forma_cerrada_con_curvas(qapp):
    """Con manejadores el borde se abomba: un rombo de vértices en esquina deja
    fuera un punto que el mismo rombo con curvas ya cubre."""
    # Un trazado con curvas llega más lejos hacia la esquina que la cuerda recta
    # que une los vértices; uno sin manejadores no.
    recto = MaskPath(points=[vertex(0.5, 0.1), vertex(0.9, 0.5), vertex(0.5, 0.9), vertex(0.1, 0.5)],
                     closed=True, feather=0.0)
    curvo = MaskPath(points=[vertex(0.5, 0.1, -0.2, 0, 0.2, 0), vertex(0.9, 0.5, 0, -0.2, 0, 0.2),
                             vertex(0.5, 0.9, 0.2, 0, -0.2, 0), vertex(0.1, 0.5, 0, 0.2, 0, -0.2)],
                     closed=True, feather=0.0)
    a = mask_raster.mask_image(200, 200, mascara(recto))
    b = mask_raster.mask_image(200, 200, mascara(curvo))
    assert alfa(a, 0.74, 0.26) == 0           # fuera del rombo
    assert alfa(b, 0.74, 0.26) == 255         # dentro de la forma abombada
    assert alfa(b, 0.5, 0.5) == 255
    assert alfa(b, 0.02, 0.02) == 0


def test_invertir(qapp):
    normal = mask_raster.mask_image(100, 100, mascara(cuadro()))
    inv = mask_raster.mask_image(100, 100, mascara(cuadro(invert=True)))
    for x, y in ((0.5, 0.5), (0.1, 0.1), (0.9, 0.5)):
        assert alfa(normal, x, y) + alfa(inv, x, y) == 255


def test_calado(qapp):
    duro = mask_raster.mask_image(200, 200, mascara(cuadro(feather=0.0)))
    suave = mask_raster.mask_image(200, 200, mascara(cuadro(feather=0.08)))
    # En el borde (x=0.25) el duro salta de 0 a 255; el calado deja valores intermedios
    medios = [suave.pixelColor(x, 100).alpha() for x in range(20, 80)]
    assert any(20 < a < 235 for a in medios)
    assert not any(20 < duro.pixelColor(x, 100).alpha() < 235 for x in range(20, 80)
                   if abs(x - 50) > 1)
    assert alfa(suave, 0.5, 0.5) > 250


def test_opacidad_y_expansion(qapp):
    tenue = mask_raster.mask_image(100, 100, mascara(cuadro(opacity=0.5)))
    assert 120 <= alfa(tenue, 0.5, 0.5) <= 135
    base = mask_raster.mask_image(200, 200, mascara(cuadro()))
    grande = mask_raster.mask_image(200, 200, mascara(cuadro(expansion=0.05)))
    chico = mask_raster.mask_image(200, 200, mascara(cuadro(expansion=-0.05)))
    assert alfa(base, 0.22, 0.5) == 0 and alfa(grande, 0.22, 0.5) == 255
    assert alfa(base, 0.27, 0.5) == 255 and alfa(chico, 0.27, 0.5) == 0


# --- varias máscaras y sus modos ---------------------------------------------

def test_sumar_dos_mascaras(qapp):
    m = mascara(cuadro(0.1, 0.1, 0.4, 0.4), cuadro(0.6, 0.6, 0.9, 0.9))
    img = mask_raster.mask_image(100, 100, m)
    assert alfa(img, 0.25, 0.25) == 255 and alfa(img, 0.75, 0.75) == 255
    assert alfa(img, 0.75, 0.25) == 0


def test_restar_una_mascara(qapp):
    hueco = cuadro(0.4, 0.4, 0.6, 0.6, mode=M.MODE_SUBTRACT)
    img = mask_raster.mask_image(100, 100, mascara(cuadro(0.1, 0.1, 0.9, 0.9), hueco))
    assert alfa(img, 0.2, 0.2) == 255
    assert alfa(img, 0.5, 0.5) == 0


def test_intersecar(qapp):
    m = mascara(cuadro(0.1, 0.1, 0.6, 0.6), cuadro(0.4, 0.4, 0.9, 0.9, mode=M.MODE_INTERSECT))
    img = mask_raster.mask_image(100, 100, m)
    assert alfa(img, 0.5, 0.5) == 255
    assert alfa(img, 0.2, 0.2) == 0 and alfa(img, 0.8, 0.8) == 0


def test_una_sola_mascara_que_resta_parte_de_toda_la_capa(qapp):
    img = mask_raster.mask_image(100, 100, mascara(cuadro(mode=M.MODE_SUBTRACT)))
    assert alfa(img, 0.5, 0.5) == 0 and alfa(img, 0.05, 0.05) == 255


def test_convive_con_la_forma_de_siempre(qapp):
    from vortex_studio.ui.compositor import mask_image
    m = Mask(shape="Rectángulo", x=0.25, y=0.5, width=0.4, height=0.8, feather=0.0)
    m.paths = [cuadro(0.6, 0.2, 0.9, 0.8)]
    img = mask_raster.mask_image(100, 100, m, mask_image)
    assert alfa(img, 0.25, 0.5) == 255 and alfa(img, 0.75, 0.5) == 255
    assert alfa(img, 0.5, 0.5) == 0


def test_la_rasterizacion_a_1080p_es_rapida(qapp):
    p = cuadro(0.2, 0.2, 0.8, 0.8, feather=0.02, expansion=0.01)
    m = mascara(p)
    tiempos = []
    for _ in range(5):
        mask_raster.clear_cache()
        t = time.perf_counter()
        mask_raster.mask_image(1920, 1080, m)
        tiempos.append(time.perf_counter() - t)
    print(f"mascara de pluma con calado a 1080p: {min(tiempos) * 1000:.1f} ms")
    assert min(tiempos) < 0.12


# --- geometría ---------------------------------------------------------------

def test_agregar_vertice_en_un_tramo_no_cambia_la_forma(qapp):
    p = MaskPath(points=[vertex(0.2, 0.5, -0.1, 0, 0.1, -0.2), vertex(0.8, 0.5, -0.1, -0.2, 0.1, 0),
                         vertex(0.5, 0.9)], closed=True)
    antes = M.flatten(p, steps=64)
    pts = [list(v) for v in p.points]
    M.split_segment(pts, True, 0, 0.4)
    p.points = pts
    assert len(pts) == 4
    despues = M.flatten(p, steps=64)
    # Cada punto de antes sigue cerca de la nueva curva
    for x, y in antes[::7]:
        assert min(((x - u) ** 2 + (y - v) ** 2) ** 0.5 for u, v in despues) < 0.01


def test_esquina_y_curva(qapp):
    pts = [vertex(0.2, 0.2), vertex(0.8, 0.2), vertex(0.5, 0.8)]
    assert M.toggle_corner(pts, True, 1) is True
    assert abs(pts[1][M.OX]) + abs(pts[1][M.OY]) > 0
    assert pts[1][M.IX] == -pts[1][M.OX]
    assert M.toggle_corner(pts, True, 1) is False
    assert pts[1][2:] == [0.0, 0.0, 0.0, 0.0]


# --- animación del trazado ------------------------------------------------------

def test_animar_el_trazado_interpola_los_puntos(qapp):
    p = cuadro()
    p.keys = [[0.0, [list(v) for v in p.points]],
              [2.0, [[v[0] + 0.2, v[1], *v[2:]] for v in p.points]]]
    medio = p.points_at(1.0)
    assert medio[0][0] == pytest.approx(0.35)
    assert p.points_at(-1.0)[0][0] == pytest.approx(0.25)
    assert p.points_at(5.0)[0][0] == pytest.approx(0.45)


def test_distinto_numero_de_vertices_no_se_mezcla(qapp):
    p = cuadro()
    seis = [vertex(0.1, 0.1), vertex(0.5, 0.0), vertex(0.9, 0.1), vertex(0.9, 0.9),
            vertex(0.5, 1.0), vertex(0.1, 0.9)]
    p.keys = [[0.0, [list(v) for v in p.points]], [1.0, seis]]
    assert len(p.points_at(0.5)) == 4


def test_el_compositor_ve_el_trazado_animado(qapp):
    class Item:
        anim = {}
        mask = None

    item = Item()
    item.mask = mascara(cuadro())
    p = item.mask.paths[0]
    p.keys = [[0.0, [list(v) for v in p.points]],
              [2.0, [[v[0] + 0.2, v[1], *v[2:]] for v in p.points]]]
    vista = animate.view(item, 2.0)
    assert vista is not item
    assert vista.mask.paths[0].points[0][0] == pytest.approx(0.45)
    assert vista.mask.paths[0].keys == []
    assert p.points[0][0] == pytest.approx(0.25)        # el original no se tocó
    img = mask_raster.mask_image(100, 100, vista.mask)
    assert alfa(img, 0.3, 0.5) == 0 and alfa(img, 0.6, 0.5) == 255


def test_editar_un_trazado_animado_pone_un_keyframe(qapp):
    p = cuadro()
    p.set_animated(0.0, True)
    p.set_points_at(1.0, [[v[0] + 0.1, *v[1:]] for v in p.points])
    assert len(p.keys) == 2
    p.set_points_at(1.0, [[v[0] + 0.1, *v[1:]] for v in p.points])
    assert len(p.keys) == 2         # el mismo instante reemplaza, no duplica
    p.set_animated(0.0, False)
    assert p.keys == [] and len(p.points) == 4


# --- guardar y abrir --------------------------------------------------------------

def _secuencia_con_mascara():
    from vortex_studio.model import Clip
    s = Sequence.default()
    clip = Clip(source=__import__("pathlib").Path("/tmp/x.mp4"), start=0.0, duration=3.0)
    s.tracks[0].add(clip)
    return s, clip


def test_ida_y_vuelta_del_proyecto(qapp):
    s, clip = _secuencia_con_mascara()
    p = cuadro(feather=0.02, opacity=0.8, expansion=0.01, invert=True, mode=M.MODE_SUBTRACT)
    p.points[1][M.OX] = 0.1
    p.set_animated(0.0, True)
    p.set_points_at(1.0, [[v[0] + 0.1, *v[1:]] for v in p.points])
    clip.mask.paths = [p]
    otra = sequence_from_dict(sequence_to_dict(s))
    leido = [c for t in otra.tracks for c in t.clips][0].mask.paths
    assert len(leido) == 1
    q = leido[0]
    assert q.closed and q.mode == M.MODE_SUBTRACT and q.invert
    assert (q.feather, q.opacity, q.expansion) == (0.02, 0.8, 0.01)
    assert q.points == p.points and q.keys == p.keys


def test_un_proyecto_viejo_abre_igual(qapp):
    """Un archivo de antes: la máscara no trae `paths`."""
    s, clip = _secuencia_con_mascara()
    clip.mask.shape, clip.mask.feather, clip.mask.invert = "Círculo", 0.1, True
    datos = sequence_to_dict(s)
    for pista in datos["tracks"]:
        for item in pista.get("items", pista.get("clips", [])):
            if "mask" in item:
                item["mask"].pop("paths", None)
    otra = sequence_from_dict(datos)
    m = [c for t in otra.tracks for c in t.clips][0].mask
    assert (m.shape, m.feather, m.invert, m.paths) == ("Círculo", 0.1, True, [])
    assert not m.is_off


def test_una_mascara_dañada_no_truena(qapp):
    m = Mask.from_dict({"shape": "Círculo", "paths": [
        {"points": [[0, 0], "basura", [float("nan"), 1]], "closed": True, "mode": "???",
         "feather": "mucho"}, 5, None]})
    assert len(m.paths) == 1 and m.paths[0].mode == M.MODE_ADD
    mask_raster.mask_image(50, 50, m)


# --- el ratón sobre el monitor ------------------------------------------------------

def _evento(tipo, pos, botones, mods=Qt.NoModifier, boton=Qt.LeftButton):
    return QMouseEvent(tipo, QPointF(pos), QPointF(pos), boton if tipo != QEvent.MouseMove
                       else Qt.NoButton, botones, mods)


def _clic(w, nx, ny, mods=Qt.NoModifier, arrastre=None):
    marco = w._fit(w._aspect)
    pos = QPointF(marco.left() + nx * marco.width(), marco.top() + ny * marco.height())
    QApplication.sendEvent(w, _evento(QEvent.MouseButtonPress, pos, Qt.LeftButton, mods))
    if arrastre:
        fin = QPointF(marco.left() + arrastre[0] * marco.width(),
                      marco.top() + arrastre[1] * marco.height())
        QApplication.sendEvent(w, _evento(QEvent.MouseMove, fin, Qt.LeftButton, mods))
        pos = fin
    QApplication.sendEvent(w, _evento(QEvent.MouseButtonRelease, pos, Qt.NoButton, mods))


@pytest.fixture
def con_clip(ventana, media):
    ventana._place_video(media["gris"])
    ventana._seek(0.5)
    clip = ventana.sequence.top_clip_at(0.5)
    ventana.timeline.select(clip)
    ventana._sync_panels(0.5)
    return ventana, clip


def test_dibujar_con_la_pluma_y_cerrar(con_clip):
    v, clip = con_clip
    pasos = len(v.history._states)
    v.set_pen_tool(True)
    assert v.mask_pen.active
    pv = v.preview
    _clic(pv, 0.25, 0.25)
    _clic(pv, 0.75, 0.25)
    _clic(pv, 0.75, 0.75)
    assert len(clip.mask.paths) == 1 and not clip.mask.paths[0].closed
    assert clip.mask.is_off                  # sin cerrar no recorta
    _clic(pv, 0.25, 0.75)
    _clic(pv, 0.25, 0.25)                   # clic en el primer vértice: cierra
    p = clip.mask.paths[0]
    assert p.closed and len(p.points) == 4 and not clip.mask.is_off
    assert p.points[0][:2] == pytest.approx([0.25, 0.25], abs=0.01)
    assert len(v.history._states) > pasos   # todo por el historial
    v.undo()
    assert len(v.sequence.top_clip_at(0.5).mask.paths[0].points) == 4   # deshizo el cierre
    assert not v.sequence.top_clip_at(0.5).mask.paths[0].closed


def test_clic_con_arrastre_pone_un_vertice_con_curva(con_clip):
    v, clip = con_clip
    v.set_pen_tool(True)
    _clic(v.preview, 0.3, 0.3, arrastre=(0.4, 0.3))
    pt = clip.mask.paths[0].points[0]
    assert pt[M.OX] == pytest.approx(0.1, abs=0.01)
    assert pt[M.IX] == pytest.approx(-0.1, abs=0.01)     # manejadores simétricos


def _cuadro_cerrado(v):
    pv = v.preview
    v.set_pen_tool(True)
    for x, y in ((0.25, 0.25), (0.75, 0.25), (0.75, 0.75), (0.25, 0.75), (0.25, 0.25)):
        _clic(pv, x, y)
    v.set_pen_tool(False)
    return pv


def test_arrastrar_vertice_y_mascara_entera(con_clip):
    v, clip = con_clip
    pv = _cuadro_cerrado(v)
    p = clip.mask.paths[0]
    v.mask_pen.select(0, -1)
    v.mask_pen.visible = True
    _clic(pv, 0.75, 0.25, arrastre=(0.85, 0.15))             # un vértice
    assert p.points[1][:2] == pytest.approx([0.85, 0.15], abs=0.01)
    assert p.points[0][:2] == pytest.approx([0.25, 0.25], abs=0.01)
    _clic(pv, 0.5, 0.6, arrastre=(0.6, 0.7))                 # desde adentro: toda
    assert p.points[0][:2] == pytest.approx([0.35, 0.35], abs=0.01)
    assert p.points[3][:2] == pytest.approx([0.35, 0.85], abs=0.01)


def test_alt_cambia_esquina_y_curva_ctrl_agrega_y_supr_borra(con_clip):
    v, clip = con_clip
    pv = _cuadro_cerrado(v)
    p = clip.mask.paths[0]
    v.mask_pen.select(0, -1)
    v.mask_pen.visible = True
    _clic(pv, 0.75, 0.25, mods=Qt.AltModifier)
    assert abs(p.points[1][M.OX]) + abs(p.points[1][M.OY]) > 0
    _clic(pv, 0.75, 0.25, mods=Qt.AltModifier)
    assert p.points[1][M.OX] == 0 and p.points[1][M.OY] == 0
    n = len(p.points)
    _clic(pv, 0.5, 0.25, mods=Qt.ControlModifier)             # sobre un tramo
    assert len(p.points) == n + 1
    assert v.mask_pen.vertex_index == 1
    v.set_pen_tool(True)
    v.mask_pen.select(0, 1)
    v.delete_selected()                                        # Supr: borra el vértice, no el clip
    assert len(p.points) == n
    assert v.sequence.top_clip_at(0.5) is clip


def test_pluma_sin_clip_avisa(ventana):
    ventana.set_pen_tool(True)
    assert not ventana.mask_pen.active


def test_el_atajo_p_no_choca():
    from vortex_studio.ui import shortcuts
    for nombre in ("premiere", "clasico"):
        mapa = shortcuts.layout(nombre)
        assert mapa["herramienta.pluma"] == "P"
        teclas = [t for t in mapa.values() if t]
        assert len(teclas) == len(set(teclas)), nombre


# --- preview contra exportación -----------------------------------------------------

def test_preview_y_exportacion_dan_lo_mismo(tmp_path, con_clip):
    from vortex_studio.media import VideoSource
    from vortex_studio.media.encoder import export_video

    v, clip = con_clip
    p = MaskPath(points=[vertex(0.3, 0.2, -0.1, 0, 0.1, 0), vertex(0.7, 0.5, 0, -0.2, 0, 0.2),
                         vertex(0.3, 0.8)], closed=True, feather=0.03)
    clip.mask.paths = [p]
    v._refresh()
    w, h = v.sequence.width, v.sequence.height
    prev = v.preview.current_image()
    assert (prev.width(), prev.height()) == (w, h)
    en_preview = {(x, y): prev.pixelColor(int(w * x), int(h * y)).red()
                  for x, y in ((0.5, 0.5), (0.05, 0.05), (0.95, 0.9), (0.4, 0.5))}

    salida = tmp_path / "pluma.mp4"
    export_video(salida, v._frames(0.0, 0.5, 30), 15, w, h, 30, "Máxima")
    fuente = VideoSource(salida)
    try:
        f = fuente.frame_at(0.2)
        for (x, y), esperado in en_preview.items():
            i = int(f.height * y) * f.stride + int(f.width * x) * 3
            assert abs(f.data[i] - esperado) < 25, (x, y, f.data[i], esperado)
    finally:
        fuente.close()
    assert en_preview[(0.5, 0.5)] > 100 and en_preview[(0.05, 0.05)] < 30


# --- correcciones de la revisión ------------------------------------------------------

def test_combinar_no_ensucia_el_cache_de_la_forma(qapp):
    from vortex_studio.ui.compositor import mask_image
    forma = Mask(shape="Rectángulo", x=0.25, y=0.5, width=0.4, height=0.8, feather=0.0)
    antes = mask_image(100, 100, forma).copy()
    m = forma.copy()
    m.paths = [cuadro(0.6, 0.2, 0.9, 0.8)]
    mask_raster.mask_image(100, 100, m, mask_image)
    despues = mask_image(100, 100, forma)
    assert despues == antes
    assert alfa(despues, 0.75, 0.5) == 0


def _clip_con_trazo_animado(inicio=0.0):
    from pathlib import Path
    from vortex_studio.model import Clip
    s = Sequence.default()
    clip = Clip(source=Path("/tmp/x.mp4"), start=inicio, duration=4.0)
    s.tracks[0].add(clip)
    p = cuadro()
    p.keys = [[0.0, [list(v) for v in p.points]],
              [4.0, [[v[0] + 0.4, *v[1:]] for v in p.points]]]
    clip.mask.paths = [p]
    return s, clip, p


def test_dividir_recorre_los_keyframes_del_trazado(qapp):
    from vortex_studio.model.commands import split_item
    s, clip, p = _clip_con_trazo_animado()
    segunda = split_item(s, clip, 1.0)
    q = segunda.mask.paths[0]
    # En la segunda mitad, el instante 0 es el 1.0 del clip original
    assert q.points_at(0.0)[0][0] == pytest.approx(p.points_at(1.0)[0][0])
    assert q.points_at(1.0)[0][0] == pytest.approx(p.points_at(2.0)[0][0])
    assert clip.mask.paths[0].points_at(0.5)[0][0] == pytest.approx(p.points_at(0.5)[0][0])


def test_recortar_el_inicio_recorre_los_keyframes_del_trazado(qapp):
    from vortex_studio.model.commands import trim_head
    s, clip, p = _clip_con_trazo_animado()
    esperado = p.points_at(1.0)[0][0]
    trim_head(clip, 1.0)
    assert clip.mask.paths[0].points_at(0.0)[0][0] == pytest.approx(esperado)


def test_agregar_vertice_en_trazado_animado_lo_pone_en_todos_los_keyframes(qapp):
    _, _, p = _clip_con_trazo_animado()
    antes = [M.flatten(p, k[1], steps=32) for k in p.keys]
    nuevo = []
    assert M.edit_structure(p, 0.0, lambda q: nuevo.append(M.split_segment(q, True, 0, 0.5)))
    assert len(p.keys) == 2 and all(len(k[1]) == 5 for k in p.keys)
    for k, viejo in zip(p.keys, antes):
        despues = M.flatten(p, k[1], steps=32)
        for x, y in viejo[::5]:
            assert min(((x - u) ** 2 + (y - v) ** 2) ** 0.5 for u, v in despues) < 0.01
    assert len(p.points_at(2.0)) == 5
    assert M.edit_structure(p, 0.0, lambda q: q.pop(nuevo[0]))
    assert all(len(k[1]) == 4 for k in p.keys)


def test_keyframes_con_distinto_numero_de_vertices_caen_al_comportamiento_viejo(qapp):
    _, _, p = _clip_con_trazo_animado()
    p.keys[1][1].append(vertex(0.5, 0.9))
    assert not M.can_edit_structure(p)
    assert M.edit_structure(p, 0.0, lambda q: q.append(vertex(0.1, 0.1))) is False
    assert p.keys == [] and len(p.points) == 5


def test_supr_y_ctrl_clic_en_trazado_animado_conservan_la_animacion(con_clip):
    v, clip = con_clip
    pv = _cuadro_cerrado(v)
    p = clip.mask.paths[0]
    p.set_animated(0.0, True)
    p.set_points_at(1.0, [[x[0] + 0.1, *x[1:]] for x in p.points])
    v.set_pen_tool(True)
    v.mask_pen.select(0, -1)
    _clic(pv, 0.5, 0.25, mods=Qt.ControlModifier)
    assert len(p.keys) == 2 and all(len(k[1]) == 5 for k in p.keys)
    v.mask_pen.select(0, 1)
    v.delete_selected()
    assert len(p.keys) == 2 and all(len(k[1]) == 4 for k in p.keys)


def test_supr_con_la_pluma_apagada_borra_el_clip(con_clip):
    v, clip = con_clip
    pv = _cuadro_cerrado(v)
    v.mask_pen.select(0, 1)
    v.mask_pen.visible = True
    assert not v.mask_pen.active
    v.delete_selected()
    assert clip not in [c for t in v.sequence.tracks for c in t.clips]


def test_los_campos_base_de_la_mascara_se_sanean(qapp):
    m = Mask.from_dict({"shape": "Círculo", "x": float("nan"), "y": "dos", "width": None,
                        "height": float("inf"), "rotation": [1], "feather": float("-inf"),
                        "invert": "sí"})
    base = Mask()
    assert (m.x, m.y, m.width, m.height, m.rotation, m.feather) == (
        base.x, base.y, base.width, base.height, base.rotation, base.feather)
    assert m.shape == "Círculo" and m.invert is False


def test_puntos_de_ahora_con_otro_numero_de_vertices(qapp):
    p = cuadro()
    p.keys = [[0.0, [list(x) for x in p.points]],
              [1.0, [vertex(0.1, 0.1), vertex(0.9, 0.1), vertex(0.9, 0.5), vertex(0.9, 0.9),
                     vertex(0.1, 0.9)]]]
    p.points = [list(x) for x in p.keys[0][1]]
    pts = p.points_at(5.0)
    assert len(pts) == 5 and len(p.points) == 4
    assert len(M.flatten(p, pts, steps=4)) == 5 * 4
    assert p.n_segments(len(pts)) == 5
    img = mask_raster.mask_image(60, 60, mascara(p.resolved(5.0)))
    assert alfa(img, 0.8, 0.7) == 255


def test_calado_menor_a_un_pixel_se_suaviza_en_baja_resolucion(qapp):
    # 0.002 de 100 px de alto = 0.2 px: antes no se suavizaba nada
    p = cuadro(0.25, 0.25, 0.75, 0.75, feather=0.002)
    img = mask_raster.mask_image(100, 100, mascara(p))
    fila = [img.pixelColor(x, 50).alpha() for x in range(20, 30)]
    assert any(5 < a < 250 for a in fila)


def test_el_cache_de_mascaras_tiene_tope_en_bytes(qapp, monkeypatch):
    monkeypatch.setattr(mask_raster, "CACHE_BYTES", 3 * 100 * 100 * 4)
    mask_raster.clear_cache()
    for i in range(6):
        mask_raster.mask_image(100, 100, mascara(cuadro(0.1 + i * 0.05, 0.1, 0.9, 0.9)))
    assert len(mask_raster._cache) <= 3
    assert sum(i.sizeInBytes() for i in mask_raster._cache.values()) <= 3 * 100 * 100 * 4

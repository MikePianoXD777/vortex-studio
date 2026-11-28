"""Lo que salió en la revisión del modo Diseño: cada arreglo con su prueba."""

import json
import logging
import math
import threading

import av
import numpy as np
import pytest
from ayuda_diseno import AZUL, ROJO, caja, comp_vacia, pixeles, texto

from vortex_studio.design import io as design_io
from vortex_studio.design import link, templates
from vortex_studio.design import model as dm
from vortex_studio.design.render import CompRenderer
from vortex_studio.model.design_clip import CompClip
from vortex_studio.model.serialize import (
    project_from_dict,
    project_to_dict,
    save_project,
    sequence_to_dict,
)
from vortex_studio.photo.document import KIND_IMAGE, Layer, Transform
from vortex_studio.photo.render import from_qimage


def cuadro(ventana, t):
    sec = ventana.sequence
    return from_qimage(ventana._renderer().compose(t, sec.width, sec.height))


def comp_roja(ventana, duracion=2.0):
    sec = ventana.sequence
    comp = comp_vacia(sec.width, sec.height, duracion=duracion, fps=sec.fps)
    caja(comp, cx=sec.width * 0.25, cy=sec.height * 0.5, ancho=sec.width * 0.25,
         alto=sec.height * 0.25, color=ROJO)
    return comp


def en_secuencia(ventana, clip) -> bool:
    return any(c is clip for p in ventana.sequence.tracks for c in p.clips)


# --- 1. «Editar» sigue la selección del timeline ------------------------------------

def test_el_panel_edita_el_clip_que_se_selecciona(ventana, media):
    puente = ventana.design
    a = puente.insert_comp(comp_roja(ventana))
    b = puente.insert_comp(comp_roja(ventana), at=5.0)
    assert puente.panel.clip is b
    ventana.timeline.select(a)
    assert puente.panel.clip is a, "el panel no siguió a la selección"
    capa = link.get(a.comp_id).layers[0].id
    puente.panel.fields[(capa, "fill")].changed.emit("#00ff00")
    assert a.overrides == {capa: {"fill": "#00ff00"}} and b.overrides == {}
    ventana._place_video(media["mudo"])
    video = next(c for p in ventana.sequence.tracks for c in p.clips if not isinstance(c, CompClip))
    ventana.timeline.select(video)
    assert puente.panel.clip is None and puente.panel.fields == {}
    ventana.timeline.select(b)
    assert puente.panel.clip is b


def test_la_senal_de_seleccion_esta_conectada_al_puente(ventana):
    """Emitirla basta: no depende de que alguien llame al puente a mano."""
    clip = ventana.design.insert_comp(comp_roja(ventana))
    ventana.timeline.selected = None
    ventana.timeline.selection_changed.emit(None)
    assert ventana.design.panel.clip is None
    ventana.timeline.selected = clip
    ventana.timeline.selection_changed.emit(clip)
    assert ventana.design.panel.clip is clip


# --- 2. Después de deshacer o rehacer, el panel edita el clip que quedó ----------------

def test_tras_deshacer_el_panel_toma_el_clip_nuevo_y_lo_editado_no_se_pierde(ventana):
    puente = ventana.design
    comp = comp_roja(ventana)
    capa = comp.layers[0].id
    viejo = puente.insert_comp(comp)
    puente.set_override(viejo, capa, "fill", "#00ff00")
    ventana.undo()
    actual = puente.panel.clip
    assert actual is not viejo and actual.uid == viejo.uid
    assert en_secuencia(ventana, actual), "el panel se quedó con un clip que ya no está"
    assert actual.overrides == {}
    assert ventana.timeline.selected is actual, "sigue seleccionado"
    # Editar ahora cae en el clip de verdad: se ve y se puede deshacer.
    sec = ventana.sequence
    y, x = sec.height // 2, sec.width // 4
    puente.panel.fields[(capa, "fill")].changed.emit(AZUL)
    assert tuple(cuadro(ventana, 0.5)[y, x][:3]) == (0, 0, 255)
    ventana.undo()
    assert tuple(cuadro(ventana, 0.5)[y, x][:3]) == (255, 0, 0)
    ventana.redo()
    assert en_secuencia(ventana, puente.panel.clip)
    assert puente.panel.clip.overrides == {capa: {"fill": AZUL}}
    assert puente.panel.fields[(capa, "fill")].color() == AZUL, "los campos muestran lo restaurado"


def test_si_deshacer_quita_el_clip_el_panel_lo_suelta(ventana):
    puente = ventana.design
    puente.insert_comp(comp_roja(ventana))
    ventana.undo()
    assert puente.panel.clip is None and puente.panel.fields == {}
    ventana.redo()
    clip = next(c for p in ventana.sequence.tracks for c in p.clips)
    ventana.timeline.select(clip)
    assert puente.panel.clip is clip


# --- 3 y 7. La exportación en paralelo pinta la copia congelada, con caché acotada ------

def colores_del_video(ruta, y_rel=0.5, x_rel=0.25):
    with av.open(str(ruta)) as c:
        return [tuple(int(v) for v in f.to_ndarray(format="rgb24")[int(f.height * y_rel), int(f.width * x_rel)])
                for f in c.decode(video=0)]


def test_editar_durante_un_export_en_paralelo_no_cambia_ningun_segmento(ventana, tmp_path):
    from vortex_studio.media.presets import DEFAULT
    from vortex_studio.ui.render_queue import DONE, RenderJob, RenderQueue

    comp = comp_roja(ventana, duracion=2.0)
    ventana.design.insert_comp(comp)
    cola = RenderQueue()
    trabajo = RenderJob(path=tmp_path / "paralelo.mp4", sequence=sequence_to_dict(ventana.sequence),
                        media={}, start=0.0, end=2.0, preset=DEFAULT, parallel=True)
    cola.add(trabajo)
    # Apenas encolado, la composición cambia a azul: el archivo tiene que salir rojo entero.
    comp.layers[0].layer.fill = AZUL
    link.publish(comp)
    assert cola.wait(150)
    assert trabajo.status == DONE, trabajo.error
    colores = colores_del_video(trabajo.path)
    assert len(colores) == 60
    azules = [i for i, (r, g, b) in enumerate(colores) if b > r]
    assert not azules, f"cuadros pintados con la composición editada: {azules[:8]}…"
    assert all(r > 150 and b < 90 for r, g, b in colores)
    cola.shutdown()


def test_un_hilo_con_pin_ve_la_copia_congelada_y_su_cache_tiene_tope():
    comp = comp_vacia()
    caja(comp, color=ROJO)
    link.publish(comp)
    congelado = link.freeze()
    comp.layers[0].layer.fill = AZUL
    link.publish(comp)
    visto = {}

    def segmento():
        link.pin(congelado, link.SEGMENT_CACHE_BYTES)
        visto["color"] = tuple(pixeles(link.frame(comp.id, 0.0, comp.width))[90, 160][:3])
        r = link.renderer()
        visto["tope"] = r.max_cache_bytes + r.photo.max_cache_bytes + r.max_frame_bytes

    def sin_pin():
        visto["vivo"] = tuple(pixeles(link.frame(comp.id, 0.0, comp.width))[90, 160][:3])
        r = link.renderer()
        visto["tope_normal"] = r.max_cache_bytes + r.max_frame_bytes

    for f in (segmento, sin_pin):
        hilo = threading.Thread(target=f)
        hilo.start()
        hilo.join(30)
    assert visto["color"] == (255, 0, 0)
    assert visto["vivo"] == (0, 0, 255)
    assert visto["tope"] <= 64 * 1024 * 1024
    assert visto["tope_normal"] > 200 * 1024 * 1024, "el preview conserva su caché grande"


def test_el_armador_de_cada_segmento_fija_el_pin(monkeypatch, ventana, tmp_path):
    """Sin depender de carreras: cada hilo de segmento llama a `pin` con lo del trabajo."""
    from vortex_studio.media.presets import DEFAULT
    from vortex_studio.ui.render_queue import DONE, RenderJob, RenderQueue

    ventana.design.insert_comp(comp_roja(ventana, duracion=1.0))
    llamadas = []
    original = link.pin

    def espia(frozen, cache_bytes=None):
        llamadas.append((threading.current_thread().name, frozen, cache_bytes))
        original(frozen, cache_bytes)

    monkeypatch.setattr(link, "pin", espia)
    cola = RenderQueue()
    trabajo = cola.add(RenderJob(path=tmp_path / "p.mp4", sequence=sequence_to_dict(ventana.sequence),
                                 media={}, start=0.0, end=1.0, preset=DEFAULT, parallel=True))
    assert cola.wait(150) and trabajo.status == DONE, trabajo.error
    de_segmento = [l for l in llamadas if l[2] == link.SEGMENT_CACHE_BYTES]
    assert len({l[0] for l in de_segmento}) >= 2, "cada hilo de segmento fija el suyo"
    assert all(l[1] is trabajo.design for l in de_segmento)
    cola.shutdown()


# --- 4. NaN e infinito al cargar -------------------------------------------------------

NAN, INF = float("nan"), float("inf")


def todos_finitos(obj) -> bool:
    return all(math.isfinite(v) for v in vars(obj).values() if isinstance(v, float))


@pytest.mark.parametrize("malo", [NAN, INF, -INF, "texto", None, [1], {"a": 1}])
def test_los_campos_de_la_capa_no_aceptan_basura(malo):
    comp = comp_vacia()
    cl = caja(comp)
    cl.anim_in_time, cl.scale = 0.7, 150.0
    datos = dm.clayer_to_dict(cl)
    for campo in ("inp", "out", "offset", "scale", "anchor_x", "anchor_y", "blur", "reveal",
                  "anim_in_time", "anim_out_time", "hug_pad"):
        datos[campo] = malo
    datos["animator"] = {k: malo for k in ("dx", "dy", "scale", "rotation", "opacity", "blur",
                                           "overlap", "progress")}
    datos["counter"] = {"value": malo, "decimals": malo, "prefix": malo, "enabled": malo}
    datos["layer"]["transform"] = {**datos["layer"].get("transform", {}), "cx": NAN, "width": INF} \
        if isinstance(datos["layer"].get("transform"), dict) else datos["layer"].get("transform")
    nueva = dm.clayer_from_dict(datos)
    assert todos_finitos(nueva) and todos_finitos(nueva.animator) and todos_finitos(nueva.counter)
    assert todos_finitos(nueva.layer.transform)
    assert nueva.out > nueva.inp, "con NaN la guarda de entrada/salida no saltaba"
    assert isinstance(nueva.counter.decimals, int) and isinstance(nueva.counter.prefix, str)
    assert isinstance(nueva.counter.enabled, bool)


def test_json_con_nan_carga_y_se_pinta():
    comp = comp_vacia()
    cl = caja(comp)
    dm.toggle_stopwatch(cl, "position", 0.0)
    crudo = json.dumps(dm.comp_to_dict(comp))
    datos = json.loads(crudo)
    capa = datos["layers"][0]
    capa["inp"], capa["out"], capa["scale"], capa["offset"] = NAN, NAN, INF, -INF
    capa["anim"]["x"] = [[NAN, 10.0], [0.0, INF], [1.0, 50.0]]
    capa["anim_in"], capa["anim_out"], capa["anim_unit"], capa["hug_side"] = "No existe", 7, "x", "arriba"
    datos["fps"], datos["duration"], datos["width"], datos["shutter"] = NAN, INF, NAN, NAN
    datos["motion_blur"] = "sí"
    # Ida y vuelta por texto: así es como llega un NaN de verdad desde un archivo.
    cargada = dm.comp_from_dict(json.loads(json.dumps(datos)))
    c = cargada.layers[0]
    assert (c.inp, c.offset, c.scale) == (0.0, 0.0, 100.0) and c.out > c.inp
    assert c.anim["x"] == [[1.0, 50.0]]
    assert (c.anim_in, c.anim_out, c.anim_unit, c.hug_side) == ("", "", "", "")
    assert (cargada.fps, cargada.duration, cargada.width) == (30.0, 5.0, 1920)
    assert cargada.motion_blur is False
    img = pixeles(CompRenderer(link.STORE).render(cargada, 0.0, 0.25))
    assert np.isfinite(img).all()


def test_la_capa_que_no_es_diccionario_no_truena():
    for raro in (None, 5, "x", [], {"layer": "no", "anim": [1, 2], "animator": 3, "counter": "c"}):
        cl = dm.clayer_from_dict(raro)
        assert cl.out > cl.inp


# --- 5. Tope y compresión de las imágenes guardadas -------------------------------------

def foto(ancho, alto, semilla=1, alfa=False):
    """Algo parecido a una foto: degradados suaves con un poco de grano."""
    rng = np.random.default_rng(semilla)
    y, x = np.mgrid[0:alto, 0:ancho].astype(np.float32)
    px = np.empty((alto, ancho, 4), np.uint8)
    px[..., 0] = 127 + 120 * np.sin(x / 190.0 + y / 310.0)
    px[..., 1] = 127 + 120 * np.cos(y / 140.0)
    px[..., 2] = 127 + 120 * np.sin((x + y) / 260.0)
    px[..., :3] = np.clip(px[..., :3].astype(np.int16) + rng.integers(-6, 7, (alto, ancho, 3)), 0, 255)
    px[..., 3] = 255
    if alfa:
        px[: alto // 2, :, 3] = 0
    return px


def comp_con_imagen(px, ancho=640, alto=360, recorte=None):
    comp = comp_vacia(ancho, alto)
    ident = link.STORE.put(px)
    comp.add(Layer(kind=KIND_IMAGE, asset=ident, name="Foto", crop=recorte,
                   transform=Transform(ancho / 2, alto / 2, ancho, alto)))
    return comp, ident


def test_la_imagen_mas_grande_que_hace_falta_se_guarda_reducida():
    px = foto(3000, 2000)
    comp, ident = comp_con_imagen(px, 640, 360, recorte=(300.0, 200.0, 2400.0, 1350.0))
    antes = pixeles(CompRenderer(link.STORE).render(comp, 0.0)).astype(float)
    paquete = json.loads(json.dumps(design_io.pack([comp])))
    capa = paquete["comps"][0]["layers"][0]["layer"]
    nuevo_id = capa["asset"]
    assert nuevo_id != ident and set(paquete["recursos"]) == {nuevo_id}
    assert comp.layers[0].layer.asset == ident, "la composición abierta no se toca"
    assert link.STORE.get(ident).shape == (2000, 3000, 4), "ni su imagen"
    cargada = design_io.unpack(paquete, publish=False)[0]
    chica = link.STORE.get(nuevo_id)
    assert max(chica.shape[:2]) == 1280, "tope: el doble del lado mayor de la composición"
    factor = 1280 / 3000
    assert cargada.layers[0].layer.crop == pytest.approx((300 * factor, 200 * factor, 2400 * factor, 1350 * factor))
    despues = pixeles(CompRenderer(link.STORE).render(cargada, 0.0)).astype(float)
    assert np.abs(antes - despues).mean() < 4.0, "reducida se ve igual en la composición"


def test_nunca_pasa_de_4096_y_lo_que_cabe_no_se_reduce():
    grande = foto(5000, 1000, 2)
    comp, ident = comp_con_imagen(grande, 3840, 2160)
    paquete = design_io.pack([comp])
    nuevo = paquete["comps"][0]["layers"][0]["layer"]["asset"]
    forma = design_io._decode(paquete["recursos"][nuevo]).shape
    assert forma[1] == 4096 and forma[0] == round(1000 * 4096 / 5000)
    cabe = foto(1200, 800, 3)
    comp2, id2 = comp_con_imagen(cabe, 1920, 1080)
    paquete2 = design_io.pack([comp2])
    assert set(paquete2["recursos"]) == {id2}
    assert paquete2["comps"][0]["layers"][0]["layer"]["asset"] == id2


def test_el_proyecto_con_una_foto_de_3000x2000_pesa_mucho_menos(tmp_path):
    import base64
    import zlib

    from vortex_studio.model.project import Project

    px = foto(3000, 2000, 4)
    comp, ident = comp_con_imagen(px, 1920, 1080)
    como_antes = len(base64.b64encode(zlib.compress(px.tobytes(), 1)))
    p = Project()
    p.comps = [comp]
    ruta = save_project(p, tmp_path / "foto.vortex")
    ahora = ruta.stat().st_size
    print(f"\\n.vortex con foto de 3000×2000: antes {como_antes / 1e6:.1f} MB, ahora {ahora / 1e6:.2f} MB")
    assert ahora < como_antes / 4, (como_antes, ahora)


def test_lo_transparente_y_lo_chico_van_sin_perdida():
    logo = foto(1400, 1000, 5, alfa=True)
    comp, ident = comp_con_imagen(logo, 1920, 1080)
    paquete = json.loads(json.dumps(design_io.pack([comp])))
    assert paquete["recursos"][ident]["fmt"] == "png"
    assert np.array_equal(design_io._decode(paquete["recursos"][ident])[logo[..., 3] > 0],
                          logo[logo[..., 3] > 0])
    icono = foto(200, 100, 6)
    comp2, id2 = comp_con_imagen(icono, 1920, 1080)
    datos = design_io.pack([comp2])["recursos"][id2]
    assert datos["fmt"] == "png" and np.array_equal(design_io._decode(datos), icono)


def test_la_foto_opaca_grande_va_comprimida_y_se_parece():
    px = foto(1600, 1200, 7)
    comp, ident = comp_con_imagen(px, 1920, 1080)
    datos = design_io.pack([comp])["recursos"][ident]
    assert datos["fmt"] in ("webp", "jpg")
    vuelta = design_io._decode(datos)
    assert vuelta.shape == px.shape and vuelta[..., 3].min() == 255
    assert np.abs(vuelta[..., :3].astype(float) - px[..., :3]).mean() < 4.0


def test_volver_a_guardar_no_recodifica_ni_degrada():
    px = foto(1600, 1200, 8)
    comp, ident = comp_con_imagen(px, 1920, 1080)
    primero = json.loads(json.dumps(design_io.pack([comp])))
    link.STORE.collect(link.STORE.ids() - {ident})          # como al abrir en otra sesión
    design_io._packed.clear()
    design_io._shrunk.clear()
    cargada = design_io.unpack(primero, publish=False)[0]
    segundo = design_io.pack([cargada])
    assert segundo["recursos"][ident]["d"] == primero["recursos"][ident]["d"]


def test_las_mascaras_se_guardan_en_gris_y_vuelven_iguales():
    mascara = (np.random.default_rng(9).random((300, 400)) * 255).astype(np.uint8)
    comp = comp_vacia()
    cl = caja(comp)
    cl.layer.mask = link.STORE.put(mascara)
    paquete = json.loads(json.dumps(design_io.pack([comp])))
    datos = paquete["recursos"][cl.layer.mask]
    assert datos["gris"] is True
    assert np.array_equal(design_io._decode(datos), mascara)


def test_el_formato_de_imagen_anterior_sigue_abriendo():
    import base64
    import zlib

    px = foto(40, 30, 10)
    viejo = {"shape": list(px.shape), "z": base64.b64encode(zlib.compress(px.tobytes(), 1)).decode()}
    assert np.array_equal(design_io._decode(viejo), px)
    assert design_io._unpack_asset("id-de-prueba-viejo", viejo)
    assert not design_io._unpack_asset("id-roto", {"d": "no es base64 de imagen"})
    link.STORE.collect(link.STORE.ids() - {"id-de-prueba-viejo"})


# --- 6. Composiciones borradas ------------------------------------------------------------

def test_no_se_borra_una_composicion_que_esta_en_el_timeline(ventana):
    puente = ventana.design
    comp = comp_roja(ventana)
    puente.insert_comp(comp)
    d = puente.open_design(comp.id, show=False)
    avisos = []
    d.session.message.connect(avisos.append)
    d.delete_comp()
    assert comp in ventana.project.comps and link.get(comp.id) is not None
    assert d.status.text().startswith("Esa composición está en la secuencia")


def test_deshacer_trae_de_vuelta_el_clip_con_su_composicion_borrada(ventana):
    puente = ventana.design
    comp = comp_roja(ventana)
    clip = puente.insert_comp(comp)
    d = puente.open_design(comp.id, show=False)
    ventana.timeline.select(clip)
    ventana.delete_selected()
    assert not puente.comp_in_use(comp.id)
    d.delete_comp()
    assert comp not in ventana.project.comps and link.get(comp.id) is None
    ventana.undo()                                  # vuelve el clip…
    assert puente.comp_in_use(comp.id)
    assert comp in ventana.project.comps, "…y con él su composición"
    sec = ventana.sequence
    assert tuple(cuadro(ventana, 0.5)[sec.height // 2, sec.width // 4][:3]) == (255, 0, 0)
    assert comp.id in puente.panel.comp_buttons
    assert d.comp_box.findData(comp.id) >= 0


def test_al_cargar_se_detectan_los_graficos_sin_composicion(ventana, caplog):
    from vortex_studio.model.serialize import _check_comp_clips

    comp = comp_roja(ventana)
    ventana.design.insert_comp(comp)
    datos = json.loads(json.dumps(project_to_dict(ventana.project)))
    datos["diseno"]["comps"] = []
    with caplog.at_level(logging.WARNING):
        proyecto = project_from_dict(datos)
    huerfanos = _check_comp_clips(proyecto)
    assert len(huerfanos) == 1 and huerfanos[0].comp_id == comp.id
    assert huerfanos[0].duration == pytest.approx(2.0), "el clip conserva su lugar en el timeline"
    assert any("composición que no está" in r.message for r in caplog.records)


def test_comp_id_raro_al_cargar_no_truena(ventana):
    ventana.design.insert_comp(comp_roja(ventana))
    datos = json.loads(json.dumps(project_to_dict(ventana.project)))
    pista = next(p for p in datos["sequences"][0]["tracks"] if p["clips"])
    for raro in (None, 5, ["x"], ""):
        pista["clips"][0]["comp_id"] = raro
        clip = next(c for p in project_from_dict(datos).active.tracks for c in p.clips)
        assert isinstance(clip.comp_id, str)


def test_el_aviso_de_composicion_no_encontrada_es_discreto():
    from vortex_studio.ui.renderer import missing_comp_image

    img = from_qimage(missing_comp_image(1280))
    assert img.shape[:2] == (720, 1280)
    pintado = img[..., 3] > 0
    assert 0.002 < pintado.mean() < 0.06, "una etiqueta chica, no una pantalla de error"
    ys, xs = np.nonzero(pintado)
    assert abs(xs.mean() - 640) < 12 and abs(ys.mean() - 360) < 12


def test_un_error_al_pintar_la_composicion_queda_en_el_registro(ventana, monkeypatch, caplog):
    from vortex_studio.ui import renderer

    comp = comp_roja(ventana)
    ventana.design.insert_comp(comp)

    def truena(*a, **k):
        raise RuntimeError("composición dañada de prueba")

    monkeypatch.setattr(link, "frame", truena)
    renderer._fallas_vistas.discard(comp.id)
    with caplog.at_level(logging.ERROR):
        img = cuadro(ventana, 0.5)
        cuadro(ventana, 0.6)
    assert img[..., :3].max() == 0, "el cuadro sale, sin el gráfico"
    errores = [r for r in caplog.records if "No se pudo pintar la composición" in r.getMessage()]
    assert len(errores) == 1, "una vez por composición, no en cada cuadro"
    assert errores[0].exc_info is not None and "dañada de prueba" in str(errores[0].exc_info[1])


# --- 8. Otro proyecto: se olvidan las composiciones del anterior --------------------------

def test_al_cambiar_de_proyecto_se_olvidan_las_composiciones_del_anterior(ventana):
    puente = ventana.design
    comp = comp_roja(ventana)
    puente.insert_comp(comp)
    borrada = comp_roja(ventana)
    d = puente.open_design(show=False)
    d.add_comp(borrada)
    d.delete_comp()
    assert link.get(comp.id) is not None and borrada.id in puente._trash
    ventana._dirty = False
    ventana.new_project()
    publicadas = link.published_ids()
    assert comp.id not in publicadas and borrada.id not in publicadas
    assert puente._trash == {}
    assert {c.id for c in ventana.project.comps} <= publicadas, "las del proyecto nuevo sí están"


def test_abrir_un_proyecto_que_comparte_composicion_no_la_olvida(ventana):
    from vortex_studio.model.serialize import project_from_dict as cargar

    comp = comp_roja(ventana)
    ventana.design.insert_comp(comp)
    datos = json.loads(json.dumps(project_to_dict(ventana.project)))
    ventana.adopt_project(cargar(datos), None)
    assert link.get(comp.id) is not None
    sec = ventana.sequence
    assert tuple(cuadro(ventana, 0.5)[sec.height // 2, sec.width // 4][:3]) == (255, 0, 0)


# --- 9. Lo escrito a medias no se queda sin paso en el historial ---------------------------

def con_texto(ventana):
    comp = comp_roja(ventana)
    t = texto(comp, "Hola", cx=comp.width * 0.6, cy=comp.height * 0.3, ancho=comp.width * 0.6,
              letra=comp.height * 0.12)
    return comp, t, ventana.design.insert_comp(comp)


def test_cambiar_de_seleccion_a_media_escritura_guarda_lo_escrito(ventana):
    puente = ventana.design
    comp, t, clip = con_texto(ventana)
    otro = puente.insert_comp(comp_roja(ventana), at=6.0)
    ventana.timeline.select(clip)
    pasos = ventana.history._index
    puente.set_override(clip, t.id, "text", "Adi", commit=False)
    puente.set_override(clip, t.id, "text", "Adiós", commit=False)
    assert ventana.history._index == pasos
    ventana.timeline.select(otro)                   # sin salir del campo «como se debe»
    assert ventana.history._index == pasos + 1, "lo escrito quedó sin paso que deshacer"
    assert ventana.history.undo_label == "Gráfico: texto"
    assert not puente._pending_live
    ventana.undo()
    restaurado = next(c for p in ventana.sequence.tracks for c in p.clips if c.uid == clip.uid)
    assert restaurado.overrides == {}


def test_deshacer_a_media_escritura_no_pierde_el_rehacer(ventana):
    puente = ventana.design
    comp, t, clip = con_texto(ventana)
    puente.set_override(clip, t.id, "text", "Nuevo", commit=False)
    ventana.undo()
    actual = puente.panel.clip
    assert actual.overrides == {}
    ventana.redo()
    assert puente.panel.clip.overrides == {t.id: {"text": "Nuevo"}}, "lo escrito se puede rehacer"
    assert not puente._pending_live
    # Y salir del campo después no mete un paso de más.
    pasos = ventana.history._index
    assert not puente.set_override(puente.panel.clip, t.id, "text", "Nuevo", commit=True)
    assert ventana.history._index == pasos


def test_escribir_marca_el_proyecto_con_cambios(ventana):
    puente = ventana.design
    comp, t, clip = con_texto(ventana)
    ventana._dirty = False
    puente.set_override(clip, t.id, "text", "X", commit=False)
    assert ventana._dirty


def test_restablecer_a_media_escritura_son_dos_pasos(ventana):
    puente = ventana.design
    comp, t, clip = con_texto(ventana)
    pasos = ventana.history._index
    puente.set_override(clip, t.id, "text", "Algo", commit=False)
    assert puente.reset_overrides(clip)
    assert ventana.history._index == pasos + 2
    assert clip.overrides == {}


# --- 10. Medir texto fuera del hilo de la interfaz -------------------------------------------

def test_medir_y_acomodar_texto_no_usa_widgets_ni_dispositivos():
    """`text_metrics` y `fit_text` van por `QTextLayout` sobre un `QFont` suelto
    (sin `QWidget` ni `QFontMetrics` de un dispositivo): eso es lo que se puede
    usar desde el hilo de render."""
    import inspect

    from vortex_studio.design import layout
    from vortex_studio.photo import text as photo_text

    for fuente in (inspect.getsource(layout), inspect.getsource(photo_text)):
        assert "QFontMetrics(" not in fuente and "QWidget" not in fuente
        assert "fontMetrics()" not in fuente


def test_resolver_cambios_de_texto_desde_varios_hilos_da_lo_mismo_que_en_el_principal():
    plantilla = next(c for c in templates.builtin() if any(l.hug for l in c.layers))
    comp = templates.instantiate(plantilla)
    link.publish(comp)
    abrazado = comp.layer(next(l for l in comp.layers if l.hug).hug)
    cambios = [{abrazado.id: {"text": "Un nombre " + "largo " * n, "font_size": 40.0 + n}}
               for n in range(1, 9)]

    def medidas(overrides):
        resuelta = link.resolved(comp.id, overrides)
        return [(round(l.layer.transform.width, 3), round(l.layer.transform.height, 3),
                 round(l.layer.transform.cx, 3)) for l in resuelta.layers]

    esperado = []
    for o in cambios:
        esperado.append(medidas(o))
    link.forget(comp.id)            # sin lo ya resuelto: los hilos lo calculan de verdad
    link.publish(comp)
    resultados, errores = {}, []

    def trabajar(i):
        try:
            for _ in range(5):
                resultados[i] = medidas(cambios[i])
                with link._lock:
                    link._resolved.clear()
        except BaseException as error:
            errores.append(error)

    hilos = [threading.Thread(target=trabajar, args=(i,)) for i in range(len(cambios))]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(60)
    assert not errores, errores
    assert [resultados[i] for i in range(len(cambios))] == esperado
    assert len({tuple(m) for m in esperado}) > 1, "los cambios sí mueven las cajas"


def test_pintar_texto_por_letra_desde_otro_hilo_da_el_mismo_cuadro():
    from vortex_studio.design import presets

    comp = comp_vacia()
    cl = texto(comp, "Hilo aparte", letra=36)
    presets.apply_in(cl, "Subir", "char", time=1.0)
    link.publish(comp)
    en_principal = pixeles(link.frame(comp.id, 0.5, comp.width)).copy()
    salida = {}
    hilo = threading.Thread(target=lambda: salida.update(
        img=pixeles(link.frame(comp.id, 0.5, comp.width)).copy()))
    hilo.start()
    hilo.join(30)
    assert np.array_equal(salida["img"], en_principal)

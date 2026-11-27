"""La biblioteca de transiciones «como en Premiere» y el panel Efectos."""

import json
import subprocess
import time

import numpy as np
import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent

from vortex_studio.model import Clip, Project
from vortex_studio.model import transitions as tr
from vortex_studio.model.project import CROSS, DIP_BLACK
from vortex_studio.model.serialize import load_project, save_project
from vortex_studio.ui import transition_fx as fx
from vortex_studio.ui.timeline import HEADER_WIDTH, RULER_HEIGHT, TRACK_GAP, TRACK_HEIGHT

TODAS = [(k, d) for k in tr.FX_KINDS for d in (tr.directions_of(k) or ("",))]
ROJO = np.array([220, 30, 30])
AZUL = np.array([30, 40, 220])


def _id(par):
    return f"{par[0]}-{par[1]}" if par[1] else par[0]


@pytest.fixture(scope="module")
def colores(tmp_path_factory):
    """Un clip rojo y uno azul, lisos, para saber qué se ve en cada píxel."""
    from tests.conftest import FFMPEG

    base = tmp_path_factory.mktemp("colores")
    salida = {}
    for nombre, color in (("rojo", "0xDC1E1E"), ("azul", "0x1E28DC")):
        ruta = base / f"{nombre}.mp4"
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"color=c={color}:size=320x180:rate=30:duration=3",
                        "-c:v", "libx264", "-pix_fmt", "yuv444p", "-crf", "0", str(ruta)],
                       check=True)
        salida[nombre] = ruta
    return salida


def media_de(img) -> np.ndarray:
    return fx._array(img).reshape(-1, 3).mean(axis=0)


def par(ventana, colores, kind, direction="", segundos=1.0):
    """Rojo seguido de azul, con la transición puesta en el corte."""
    ventana.set_format(320, 180)
    ventana._place_video(colores["rojo"])
    ventana._place_video(colores["azul"])
    salida, entra = ventana.sequence.video_tracks()[-1].clips
    ventana.timeline.select(entra)
    ventana.set_dissolve(segundos, kind, direction or None)
    return salida, entra


def cuadro_exportado(ventana, t):
    return next(ventana._frames(t, t + 1 / 30, 30))


# --- el dibujo, solo -----------------------------------------------------------

@pytest.mark.parametrize("par_", TODAS, ids=_id)
def test_en_los_extremos_es_el_clip_de_salida_y_el_de_entrada(par_):
    kind, direction = par_
    rng = np.random.default_rng(3)
    a = rng.integers(0, 255, (72, 128, 3), dtype=np.uint8)
    b = rng.integers(0, 255, (72, 128, 3), dtype=np.uint8)
    assert np.array_equal(fx.render(kind, direction, a, b, 0.0), a)
    assert np.array_equal(fx.render(kind, direction, a, b, 1.0), b)


@pytest.mark.parametrize("par_", TODAS, ids=_id)
def test_a_la_mitad_es_algo_entre_los_dos(par_):
    kind, direction = par_
    a = np.empty((90, 160, 3), np.uint8)
    a[:] = ROJO
    b = np.empty((90, 160, 3), np.uint8)
    b[:] = AZUL
    m = fx.render(kind, direction, a, b, 0.5).reshape(-1, 3).astype(float).mean(axis=0)
    assert m.mean() > 40, "no debe ser negro"
    assert np.abs(m - ROJO).mean() > 12, "no debe ser igual al que sale"
    assert np.abs(m - AZUL).mean() > 12, "no debe ser igual al que entra"


@pytest.mark.parametrize("par_", [p for p in TODAS if p[1]], ids=_id)
def test_las_direcciones_se_distinguen(par_):
    """Las cuatro direcciones de un empuje no son la misma imagen."""
    kind, direction = par_
    rng = np.random.default_rng(5)
    a = rng.integers(0, 255, (72, 128, 3), dtype=np.uint8)
    b = rng.integers(0, 255, (72, 128, 3), dtype=np.uint8)
    imagenes = {d: fx.render(kind, d, a, b, 0.4).tobytes() for d in tr.directions_of(kind)}
    assert len(set(imagenes.values())) == len(imagenes)


def test_el_avance_es_continuo():
    """Más avance = más del clip que entra, sin saltos ni vueltas atrás."""
    a = np.zeros((90, 160, 3), np.uint8)
    b = np.full((90, 160, 3), 255, np.uint8)
    for kind in (tr.WIPE, tr.IRIS, tr.CLOCK, tr.PUSH, tr.SLIDE):
        previo = -1.0
        for p in np.linspace(0, 1, 11):
            nivel = fx.render(kind, "", a, b, p).mean()
            assert nivel >= previo - 1e-6, kind
            previo = nivel


def test_son_rapidas_en_1080p():
    """Presupuesto: ninguna pasa de 80 ms por cuadro (suele ser 1 a 40)."""
    a = np.full((1080, 1920, 3), (200, 40, 40), np.uint8)
    b = np.full((1080, 1920, 3), (30, 60, 220), np.uint8)
    peor = {}
    for kind, direction in TODAS:
        fx.render(kind, direction, a, b, 0.45)
        t0 = time.perf_counter()
        for _ in range(3):
            fx.render(kind, direction, a, b, 0.45)
        peor[(kind, direction)] = (time.perf_counter() - t0) / 3 * 1000
    lentas = {k: round(v, 1) for k, v in peor.items() if v > 80}
    assert not lentas, lentas


# --- por todo el compositor: preview y exportación -----------------------------

@pytest.mark.parametrize("par_", TODAS, ids=_id)
def test_en_pantalla_y_exportado_a_la_mitad(ventana, colores, par_):
    kind, direction = par_
    salida, entra = par(ventana, colores, kind, direction)
    assert entra.transition == kind
    assert entra.transition_dir == (direction or "")
    corte = entra.start

    ventana._seek(corte)
    en_pantalla = ventana.preview.current_image()
    exportado = cuadro_exportado(ventana, corte)
    for img in (en_pantalla, exportado):
        m = media_de(img)
        assert m.mean() > 40
        assert np.abs(m - ROJO).mean() > 12 and np.abs(m - AZUL).mean() > 12
    # Lo que se ve es lo que sale.
    diferencia = np.abs(fx._array(en_pantalla).astype(int) - fx._array(exportado).astype(int))
    assert diferencia.mean() < 2.5


@pytest.mark.parametrize("kind", [tr.PUSH, tr.IRIS, tr.FILM, tr.SPIN])
def test_al_empezar_y_al_terminar_el_cruce(ventana, colores, kind):
    salida, entra = par(ventana, colores, kind)
    empieza = cuadro_exportado(ventana, entra.start - 0.5)           # avance 0
    assert np.abs(media_de(empieza) - ROJO).mean() < 4
    casi_fin = cuadro_exportado(ventana, entra.start + 0.5 - 1 / 30)  # avance ~0.97
    assert np.abs(media_de(casi_fin) - AZUL).mean() < 14


def test_el_fundido_a_negro_sigue_igual(ventana, colores):
    salida, entra = par(ventana, colores, DIP_BLACK)
    assert media_de(cuadro_exportado(ventana, entra.start)).mean() < 8


def test_la_cruzada_a_la_mitad_no_se_oscurece(ventana, colores):
    salida, entra = par(ventana, colores, CROSS)
    ventana._seek(entra.start)
    for img in (ventana.preview.current_image(), cuadro_exportado(ventana, entra.start)):
        m = media_de(img)
        assert np.abs(m - (ROJO + AZUL) / 2).mean() < 6      # ~(125, 35, 125)


def test_pila_con_marca_de_transicion():
    from vortex_studio.model import Sequence

    seq = Sequence.default()
    pista = seq.video_tracks()[-1]
    a = pista.add(Clip("/tmp/a.mp4", 0.0, 4.0))
    b = pista.add(Clip("/tmp/b.mp4", 4.0, 4.0, dissolve=2.0, transition=tr.PUSH,
                       transition_dir=tr.UP))
    pila = seq.video_stack_at(4.0)
    assert [c for c, _ in pila][:2] == [a, b]
    marca = pila[2][0]
    assert isinstance(marca, tr.TransitionOp)
    assert (marca.kind, marca.direction) == (tr.PUSH, tr.UP)
    assert marca.progress == pytest.approx(0.5)


# --- guardado ------------------------------------------------------------------

def test_ida_y_vuelta_del_guardado(tmp_path):
    proyecto = Project()
    pista = proyecto.active.video_tracks()[-1]
    pista.add(Clip("/tmp/a.mp4", 0.0, 2.0))
    pista.add(Clip("/tmp/b.mp4", 2.0, 2.0, dissolve=1.0, transition=tr.WIPE,
                   transition_dir=tr.DOWN))
    ruta = save_project(proyecto, tmp_path / "p")
    c = load_project(ruta).active.video_tracks()[-1].clips[1]
    assert (c.transition, c.transition_dir, c.dissolve) == (tr.WIPE, tr.DOWN, 1.0)


def test_un_proyecto_viejo_sin_direccion_abre_igual(tmp_path):
    proyecto = Project()
    pista = proyecto.active.video_tracks()[-1]
    pista.add(Clip("/tmp/a.mp4", 0.0, 2.0))
    pista.add(Clip("/tmp/b.mp4", 2.0, 2.0, dissolve=1.0, transition=CROSS))
    ruta = save_project(proyecto, tmp_path / "p")

    def quita(nodo):
        if isinstance(nodo, dict):
            nodo.pop("transition_dir", None)
            for v in nodo.values():
                quita(v)
        elif isinstance(nodo, list):
            for v in nodo:
                quita(v)

    datos = json.loads(ruta.read_text(encoding="utf-8"))
    quita(datos)
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    c = load_project(ruta).active.video_tracks()[-1].clips[1]
    assert c.transition == CROSS and c.transition_dir == ""


def test_una_direccion_que_no_va_se_corrige():
    assert tr.valid_direction(tr.IRIS, "arriba") == tr.CIRCLE
    assert tr.valid_direction(tr.CROSS, "arriba") == ""
    assert tr.valid_direction(tr.PUSH, "") == tr.LEFT


# --- audio ----------------------------------------------------------------------

def test_el_audio_enlazado_sigue_a_las_nuevas(ventana, media):
    ventana._place_video(media["sonoro"])
    ventana._seek(3.0)
    ventana.timeline.select(ventana.sequence.video_tracks()[-1].clips[0])
    ventana.cut_at_playhead()
    _, segundo = ventana.sequence.video_tracks()[-1].clips
    ventana.timeline.select(segundo)
    ventana.set_dissolve(1.0, tr.PUSH)
    audio = sorted(ventana._audio_clips(), key=lambda c: c.start)
    assert audio[0]._xfade and audio[1]._xfade       # el audio se cruza, no corta seco


def test_ganancia_constante_es_una_rampa_recta():
    from vortex_studio.media.audio import transition_envelope

    t = np.linspace(0, 1, 5)
    entra = Clip("/x", 0, 1)
    entra._xfade = [(0.0, 1.0, True, True)]
    sale = Clip("/x", 0, 1)
    sale._xfade = [(0.0, 1.0, False, True)]
    assert np.allclose(transition_envelope(entra, t), t)
    assert np.allclose(transition_envelope(sale, t), 1 - t)
    potencia = Clip("/x", 0, 1)
    potencia._xfade = [(0.0, 1.0, True)]
    assert transition_envelope(potencia, t)[2] == pytest.approx(np.sin(np.pi / 4))


def test_fundido_de_audio_puro_entre_dos_clips_de_audio(ventana, media):
    ventana._place_video(media["tono"])        # un audio suelto, partido en dos
    pista = ventana.sequence.audio_tracks()[0]
    ventana._seek(1.5)
    ventana.timeline.select(pista.clips[0])
    ventana.cut_at_playhead()
    ventana.timeline.select(pista.clips[1])
    assert ventana.apply_transition(tr.AUDIO_CONSTANT_GAIN, audio=True)
    assert pista.clips[1].dissolve > 0
    audio = sorted(ventana._audio_clips(), key=lambda c: c.start)
    assert audio[0]._xfade and audio[0]._xfade[0][3] is True
    ventana.undo()
    assert ventana.sequence.audio_tracks()[0].clips[1].dissolve == 0.0


# --- transición por defecto ------------------------------------------------------

def test_por_defecto_se_guarda_y_se_aplica(ventana, colores):
    from vortex_studio.ui.settings import load_settings

    salida, entra = par(ventana, colores, CROSS)
    ventana.set_dissolve(0.0)
    ventana.set_default_transition(tr.WIPE, tr.RIGHT, False)
    assert load_settings()["transicion_video"] == {"tipo": tr.WIPE, "direccion": tr.RIGHT}

    ventana._seek(entra.start + 0.2)
    ventana.timeline.select(entra)
    assert ventana.apply_default_transition("video")
    assert (entra.transition, entra.transition_dir) == (tr.WIPE, tr.RIGHT)
    assert entra.dissolve == pytest.approx(1.0)
    assert "wipe" not in ventana.history.undo_label      # etiqueta en español
    ventana.undo()
    assert ventana.sequence.video_tracks()[-1].clips[1].dissolve == 0.0


def test_por_defecto_sin_seleccion_va_al_corte_mas_cercano(ventana, colores):
    salida, entra = par(ventana, colores, CROSS)
    ventana.set_dissolve(0.0)
    ventana.timeline.select(None)
    ventana.set_default_transition(tr.IRIS, tr.DIAMOND, False)
    ventana._seek(entra.start - 0.1)
    assert ventana.apply_default_transition("video")
    assert (entra.transition, entra.transition_dir) == (tr.IRIS, tr.DIAMOND)


def test_por_defecto_ambas_y_audio(ventana, media):
    ventana._place_video(media["sonoro"])
    ventana._seek(3.0)
    ventana.timeline.select(ventana.sequence.video_tracks()[-1].clips[0])
    ventana.cut_at_playhead()
    ventana.timeline.select(None)
    ventana.set_default_transition(tr.AUDIO_CONSTANT_GAIN, "", True)
    ventana.set_default_transition(tr.SLIDE, tr.UP, False)
    assert ventana.apply_default_transition("ambas")
    video = ventana.sequence.video_tracks()[-1].clips[1]
    audio = ventana.sequence.audio_tracks()[0].clips[1]
    assert video.transition == tr.SLIDE and audio.transition == tr.AUDIO_CONSTANT_GAIN
    with pytest.raises(ValueError):
        ventana.apply_default_transition("nada")


def test_sin_cortes_avisa_y_no_cambia_nada(ventana, media):
    ventana._place_video(media["mudo"])
    assert not ventana.apply_default_transition("video")
    assert not ventana.history.can_undo or "ransici" not in ventana.history.undo_label


# --- el panel Efectos y soltar ---------------------------------------------------

def nodos(dock):
    def rec(item, nivel=0):
        yield nivel, item
        for i in range(item.childCount()):
            yield from rec(item.child(i), nivel + 1)
    for i in range(dock.tree.topLevelItemCount()):
        yield from rec(dock.tree.topLevelItem(i))


def test_el_arbol_tiene_las_carpetas(ventana):
    dock = ventana.effects_dock
    carpetas = [it.text(0) for nivel, it in nodos(dock) if it.childCount()]
    for esperado in ("Transiciones de video", "Disolver", "Empujar y deslizar", "Barrido",
                     "Iris", "Zoom", "Movimiento", "Transiciones de audio",
                     "Fundido cruzado", "Efectos de video"):
        assert esperado in carpetas
    hojas = [it.data(0, Qt.UserRole) for _, it in nodos(dock) if not it.childCount()]
    for kind in tr.TRANSITIONS + tr.AUDIO_KINDS:
        assert kind in hojas
    plugins = [it for _, it in nodos(dock) if it.data(0, Qt.UserRole + 2)]
    assert plugins, "los plugins de siempre aparecen en «Efectos de video»"
    assert not dock.tree.topLevelItem(0).child(0).child(0).icon(0).isNull()


def test_el_buscador_filtra(ventana):
    dock = ventana.effects_dock
    dock.search.setText("giro")
    visibles = [it.text(0) for _, it in nodos(dock)
                if not it.childCount() and not it.isHidden()]
    assert visibles == ["Giro"]
    dock.search.setText("helice")
    assert not [1 for _, it in nodos(dock) if not it.childCount() and not it.isHidden()]
    dock.search.setText("")
    assert all(not it.isHidden() for _, it in nodos(dock))


def hoja(dock, kind, audio=False):
    return next(it for _, it in nodos(dock)
                if not it.childCount() and it.data(0, Qt.UserRole) == kind
                and bool(it.data(0, Qt.UserRole + 1)) == audio)


def test_doble_clic_aplica_al_corte_seleccionado(ventana, colores):
    salida, entra = par(ventana, colores, CROSS)
    ventana.set_dissolve(0.0)
    ventana.timeline.select(entra)
    ventana.effects_dock._double_clicked(hoja(ventana.effects_dock, tr.SPIN))
    assert entra.transition == tr.SPIN and entra.dissolve > 0


def test_clic_derecho_por_defecto_marca_la_estrella(ventana):
    dock = ventana.effects_dock
    dock.default_requested.emit(tr.ZOOM, "", False)
    assert hoja(dock, tr.ZOOM).text(0).endswith("★")
    assert not hoja(dock, tr.CROSS).text(0).endswith("★")


def test_el_arrastre_lleva_el_tipo_y_la_direccion(ventana):
    dock = ventana.effects_dock
    datos = dock.tree.mimeData([hoja(dock, tr.PUSH)])
    assert tr.decode_drag(bytes(datos.data(tr.TRANSITION_MIME))) == (tr.PUSH, tr.LEFT, False)
    datos = dock.tree.mimeData([hoja(dock, tr.AUDIO_CONSTANT_POWER, True)])
    assert tr.decode_drag(bytes(datos.data(tr.TRANSITION_MIME)))[2] is True
    assert tr.decode_drag(b"basura") is None


def soltar(ventana, kind, direction, audio, t, pista):
    datos = QMimeData()
    datos.setData(tr.TRANSITION_MIME, tr.encode_drag(kind, direction, audio))
    tl = ventana.timeline
    y = RULER_HEIGHT + TRACK_GAP + pista * (TRACK_HEIGHT + TRACK_GAP) + TRACK_HEIGHT / 2
    pos = QPointF(tl.x_for(t), y)
    tl.dragEnterEvent(type("E", (), {"mimeData": lambda s: datos,
                                     "acceptProposedAction": lambda s: None,
                                     "ignore": lambda s: None})())
    evento = QDropEvent(pos, Qt.CopyAction, datos, Qt.LeftButton, Qt.NoModifier)
    tl.dropEvent(evento)
    return evento


def test_soltar_sobre_un_corte(ventana, colores):
    salida, entra = par(ventana, colores, CROSS)
    ventana.set_dissolve(0.0)
    indice = ventana.sequence.tracks.index(ventana.sequence.video_tracks()[-1])
    evento = soltar(ventana, tr.WIPE, tr.DOWN, False, entra.start + 0.05, indice)
    assert evento.isAccepted()
    assert (entra.transition, entra.transition_dir) == (tr.WIPE, tr.DOWN)
    assert entra.dissolve > 0
    ventana.undo()
    assert ventana.sequence.video_tracks()[-1].clips[1].dissolve == 0.0


def test_soltar_sobre_el_extremo_de_un_clip(ventana, colores):
    """Sobre el final del clip que sale también cuenta: es el mismo corte."""
    salida, entra = par(ventana, colores, CROSS)
    ventana.set_dissolve(0.0)
    indice = ventana.sequence.tracks.index(ventana.sequence.video_tracks()[-1])
    soltar(ventana, tr.PUSH, tr.RIGHT, False, salida.end - 0.3, indice)
    assert entra.transition == tr.PUSH


def test_soltar_lejos_de_un_corte_no_hace_nada(ventana, colores):
    salida, entra = par(ventana, colores, CROSS)
    ventana.set_dissolve(0.0)
    indice = ventana.sequence.tracks.index(ventana.sequence.video_tracks()[-1])
    soltar(ventana, tr.PUSH, "", False, entra.start + 10, indice)
    assert entra.dissolve == 0.0


def test_una_de_audio_no_va_en_una_pista_de_video(ventana, colores):
    salida, entra = par(ventana, colores, CROSS)
    ventana.set_dissolve(0.0)
    indice = ventana.sequence.tracks.index(ventana.sequence.video_tracks()[-1])
    soltar(ventana, tr.AUDIO_CONSTANT_GAIN, "", True, entra.start, indice)
    assert entra.dissolve == 0.0


# --- panel de propiedades ----------------------------------------------------------

def test_el_selector_del_clip_tiene_las_nuevas_y_la_direccion(ventana, colores):
    salida, entra = par(ventana, colores, CROSS)
    panel = ventana.clip_panel
    items = [panel._transition.itemText(i) for i in range(panel._transition.count())]
    assert items == list(tr.TRANSITIONS)
    assert panel._direction.isHidden()
    panel._transition.setCurrentText(tr.PUSH)
    assert entra.transition == tr.PUSH and entra.transition_dir == tr.LEFT
    assert not panel._direction.isHidden() and panel._direction.count() == 4
    panel._direction.setCurrentText("Abajo")
    assert entra.transition_dir == tr.DOWN
    ventana.undo()
    assert ventana.sequence.video_tracks()[-1].clips[1].transition_dir == tr.LEFT
    panel._transition.setCurrentText(tr.IRIS)
    assert [panel._direction.itemText(i) for i in range(2)] == ["Círculo", "Rombo"]


# --- correcciones de la revisión ---------------------------------------------------

def test_el_piso_de_duracion_no_se_sale_del_clip(ventana, colores):
    salida, entra = par(ventana, colores, CROSS)
    ventana.set_dissolve(0.0)
    entra.duration = 0.07
    assert ventana._put_transition(entra, tr.WIPE, "", 1.0, False)
    assert entra.dissolve == pytest.approx(0.07)        # el tope manda sobre el piso de 0.05


def test_un_clip_de_menos_de_dos_cuadros_no_lleva_transicion(ventana, colores):
    salida, entra = par(ventana, colores, CROSS)
    ventana.set_dissolve(0.0)
    entra.duration = 0.04
    assert not ventana._put_transition(entra, tr.WIPE, "", 1.0, False)
    assert entra.dissolve == 0.0
    assert "2 cuadros" in ventana.statusBar().currentMessage()


@pytest.mark.parametrize("malo", [["x"], {"a": 1}, 5, None, "No existe"])
def test_un_tipo_dañado_no_truena(malo):
    from vortex_studio.model import Sequence

    seq = Sequence.default()
    pista = seq.video_tracks()[-1]
    pista.add(Clip("/tmp/a.mp4", 0.0, 4.0))
    pista.add(Clip("/tmp/b.mp4", 4.0, 4.0, dissolve=2.0, transition=malo))
    seq.video_stack_at(4.0)         # no debe tronar con un tipo que no es de la lista
    seq.audio_clips()


def test_el_guardado_corrige_tipo_y_direccion_dañados(tmp_path):
    proyecto = Project()
    pista = proyecto.active.video_tracks()[-1]
    pista.add(Clip("/tmp/a.mp4", 0.0, 2.0))
    pista.add(Clip("/tmp/b.mp4", 2.0, 2.0, dissolve=1.0, transition=tr.PUSH))
    ruta = save_project(proyecto, tmp_path / "p")
    datos = json.loads(ruta.read_text(encoding="utf-8"))

    def daña(nodo):
        if isinstance(nodo, dict):
            if nodo.get("transition") == tr.PUSH:
                nodo["transition"] = ["x"]
                nodo["transition_dir"] = 7
            for v in nodo.values():
                daña(v)
        elif isinstance(nodo, list):
            for v in nodo:
                daña(v)

    daña(datos)
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    c = load_project(ruta).active.video_tracks()[-1].clips[1]
    assert c.transition == CROSS and c.transition_dir == ""


def test_un_recorte_no_deja_la_transicion_mas_larga_que_el_clip():
    from vortex_studio.model import Sequence

    seq = Sequence.default()
    pista = seq.video_tracks()[-1]
    pista.add(Clip("/tmp/a.mp4", 0.0, 4.0))
    pista.add(Clip("/tmp/b.mp4", 4.0, 0.5, dissolve=2.0, transition=CROSS))
    assert seq.dissolve_at(4.3) is None          # tope: 0.5 s en total, ±0.25 del corte
    assert seq.dissolve_at(4.2) is not None
    assert seq.dissolve_at(3.7) is None


@pytest.mark.parametrize("par_", TODAS, ids=_id)
def test_un_cuadro_vacio_pasa_tal_cual(par_):
    import warnings

    kind, direction = par_
    a = np.zeros((0, 0, 3), np.uint8)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert fx.render(kind, direction, a, a, 0.5) is a
        from PySide6.QtGui import QImage
        assert fx.blend_images(kind, direction, QImage(), QImage(), 0.5).isNull()


@pytest.fixture(scope="module")
def contador(tmp_path_factory):
    """Un video cuyo rojo sube con el número de cuadro: 10 cuadros por segundo, 4 por cuadro."""
    from tests.conftest import FFMPEG

    ruta = tmp_path_factory.mktemp("contador") / "contador.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=c=black:size=160x90:rate=10:duration=6,format=gbrp,"
                    "geq=r='min(255,N*4)':g='0':b='0'",
                    "-c:v", "libx264", "-pix_fmt", "yuv444p", "-crf", "0", str(ruta)],
                   check=True)
    return ruta


def rojo_de(frame) -> float:
    arr = np.frombuffer(frame.data, np.uint8).reshape(frame.height, frame.stride)
    return float(arr[:, :frame.width * 3].reshape(frame.height, frame.width, 3)[..., 0].mean())


def tres_clips(ventana, contador):
    ventana.set_format(160, 90)
    ventana._place_video(contador)
    pista = ventana.sequence.video_tracks()[-1]
    for t in (2.0, 4.0):
        ventana._seek(t)
        ventana.timeline.select(next(c for c in pista.clips if c.contains(t)))
        ventana.cut_at_playhead()
    pista = ventana.sequence.video_tracks()[-1]
    salida, entra = pista.clips[0], pista.clips[1]
    ventana.timeline.select(entra)
    ventana.set_dissolve(1.0, CROSS)
    return salida, entra


def test_durante_el_cruce_se_lee_el_material_mas_alla_del_borde(ventana, contador):
    """Las colas (handles): el entrante muestra lo que había antes de su punto de entrada."""
    salida, entra = tres_clips(ventana, contador)
    assert entra.in_point == pytest.approx(2.0)
    r = ventana._renderer()
    # Entrante, medio segundo antes de empezar: segundo 1.5 del archivo (cuadro 15 → rojo 60).
    antes = rojo_de(r.frame_of(entra, entra.start - 0.5))
    assert antes == pytest.approx(60, abs=6)
    # Saliente, medio segundo después de acabar: segundo 2.5 (cuadro 25 → rojo 100).
    despues = rojo_de(r.frame_of(salida, salida.end + 0.5))
    assert despues == pytest.approx(100, abs=6)
    # Dentro de su tramo todo sigue igual.
    assert rojo_de(r.frame_of(entra, entra.start + 0.5)) == pytest.approx(100, abs=6)


def test_sin_material_atras_se_congela(ventana, contador):
    """Un clip que empieza en el segundo 0 del archivo no tiene cola: se queda en el primer cuadro."""
    ventana.set_format(160, 90)
    ventana._place_video(contador)
    ventana._place_video(contador)
    pista = ventana.sequence.video_tracks()[-1]
    primero, segundo = pista.clips
    segundo_in = segundo.in_point
    assert segundo_in == 0.0
    r = ventana._renderer()
    assert rojo_de(r.frame_of(segundo, segundo.start - 0.5)) < 8


def test_preview_y_exportacion_leen_las_mismas_colas(ventana, contador):
    salida, entra = tres_clips(ventana, contador)
    t = entra.start - 0.4
    ventana._seek(t)
    en_pantalla = ventana.preview.current_image()
    exportado = cuadro_exportado(ventana, t)
    d = np.abs(fx._array(en_pantalla).astype(int) - fx._array(exportado).astype(int))
    assert d.mean() < 2.5

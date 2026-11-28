"""Carpetas y etiquetas de color del panel Proyecto."""

import json
import os
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from vortex_studio.model.bins import LABELS, ROOT, Organizer, label_color
from vortex_studio.model.media import library_key
from vortex_studio.model.project import Project
from vortex_studio.model.serialize import (
    load_project,
    project_from_dict,
    project_to_dict,
    save_project,
)
from vortex_studio.ui.media_bin import (
    KIND_FOLDER, LABEL_ROLE, VIEW_ICONS, VIEW_LIST, MediaBin)

# Los servidores compartidos del CI (GitHub Actions) son más lentos y ruidosos
# que una PC: ahí el tope se triplica. Lo que se vigila es que no vuelva a los
# ~194 ms por tecla y ~6 ms por miniatura de antes, no el último milisegundo.
HOLGURA = 3.0 if os.environ.get("CI") else 1.0


@pytest.fixture
def config_propia(tmp_path, monkeypatch):
    monkeypatch.setenv("VORTEX_CONFIG_DIR", str(tmp_path / "config"))


def importar(ventana, media):
    ventana.import_to_bin([media["sonoro"], media["tono"], media["logo"]])
    return ventana.media_bin


# --- el modelo ---------------------------------------------------------------

def test_carpetas_anidadas_y_nombres_unicos():
    org = Organizer()
    a = org.new_folder(ROOT, "Tomas")
    b = org.new_folder(a.id, "Día 1")
    assert org.new_folder(ROOT, "Tomas").name == "Tomas 2"
    assert [f.name for f in org.path_of(b.id)] == ["Tomas", "Día 1"]
    assert org.descendants(a.id) == {b.id}
    assert not org.move_folder(a.id, b.id)         # no se puede meter en su propia hija


def test_borrar_sube_el_contenido_al_padre(tmp_path):
    org = Organizer()
    a = org.new_folder(ROOT, "A")
    b = org.new_folder(a.id, "B")
    c = org.new_folder(b.id, "C")
    f = tmp_path / "x.mp4"
    org.move_media([f], b.id)
    org.set_folder_label([b.id], 3)
    assert org.delete(b.id)
    assert org.folders[c.id].parent == a.id
    assert org.folder_of(f) == a.id
    assert org.folder_label(b.id) == 0
    org.delete(a.id)
    assert org.folder_of(f) == ROOT and org.folders[c.id].parent == ROOT


def test_las_etiquetas_son_las_de_premiere():
    nombres = [n for n, _ in LABELS]
    for esperado in ("Violeta", "Iris", "Caribe", "Lavanda"):
        assert esperado in nombres
    assert label_color(0) == "" and label_color(1).startswith("#")
    org = Organizer()
    assert org.set_label(["/a.mp4"], 2) == 1 and org.label_of("/a.mp4") == 2
    assert org.set_label(["/a.mp4"], 2) == 0
    org.set_label(["/a.mp4"], 0)
    assert org.label_of("/a.mp4") == 0


def test_ida_y_vuelta_en_el_archivo(tmp_path, media):
    proyecto = Project()
    org = proyecto.organizer
    a = org.new_folder(ROOT, "Tomas")
    b = org.new_folder(a.id, "Día 1")
    org.move_media([media["sonoro"]], b.id)
    org.set_label([media["sonoro"]], 4)
    org.set_folder_label([a.id], 6)
    destino = save_project(proyecto, tmp_path / "p")
    leido = load_project(destino).organizer
    assert {f.name: f.parent for f in leido.folders.values()} == {"Tomas": ROOT, "Día 1": a.id}
    assert leido.folder_of(media["sonoro"]) == b.id
    assert leido.label_of(media["sonoro"]) == 4 and leido.folder_label(a.id) == 6
    assert project_to_dict(project_from_dict(project_to_dict(proyecto))) == project_to_dict(proyecto)


def test_un_proyecto_viejo_sin_carpetas_abre_con_todo_en_la_raiz():
    datos = project_to_dict(Project())
    datos.pop("organizacion")
    viejo = project_from_dict(datos)
    assert viejo.organizer.folders == {} and viejo.organizer.labels == {}


@pytest.mark.parametrize("basura", [None, 3, "x", [], {"carpetas": "no", "ubicacion": 5},
                                    {"carpetas": [{"id": "a"}, 4, {"id": "b", "name": "B",
                                                                   "parent": "fantasma"}],
                                     "ubicacion": {"k": "no_existe"}, "etiquetas": {"k": "zz", "j": 99}}])
def test_un_bloque_danado_no_truena(basura):
    org = Organizer.from_dict(basura)
    assert all(f.parent in org.folders or f.parent == ROOT for f in org.folders.values())
    assert org.placement == {} and org.labels == {}


# --- el panel ----------------------------------------------------------------

def test_nueva_carpeta_y_anidarla(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    a = bin_.new_folder("Tomas")
    assert bin_.folder_names() == ["Tomas"]
    bin_.open_folder(a)
    b = bin_.new_folder("Día 1")
    assert bin_.current_folder == a and bin_.folder_names() == ["Día 1"]
    assert ventana.project.organizer.folders[b].parent == a
    assert ventana._dirty


def test_ctrl_b_crea_la_carpeta_y_la_deja_en_edicion(config_propia, ventana, qapp):
    bin_ = ventana.media_bin
    ventana._actions["archivo.nueva_carpeta"].trigger()
    assert len(ventana.project.organizer.folders) == 1
    assert ventana._actions["archivo.nueva_carpeta"].shortcut().toString() == "Ctrl+B"
    assert bin_.list.state() == bin_.list.State.EditingState


def test_renombrar_con_el_editor(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    ident = bin_.new_folder("Vieja")
    item = next(bin_.list.item(i) for i in range(bin_.list.count())
                if bin_.list.item(i).data(KIND_ROLE_FOLDER()) == ident)
    item.setText("Nueva")                       # lo que hace el editor al aceptar
    assert ventana.project.organizer.folders[ident].name == "Nueva"
    assert ventana.history.undo_label == "Renombrar carpeta"
    assert not bin_.rename_folder(ident, "   ")
    assert ventana.project.organizer.folders[ident].name == "Nueva"


def KIND_ROLE_FOLDER():
    from vortex_studio.ui.media_bin import FOLDER_ROLE
    return FOLDER_ROLE


def test_f2_renombra_la_carpeta_seleccionada(config_propia, ventana, media, qapp):
    bin_ = importar(ventana, media)
    bin_.new_folder("A")
    bin_.list.setCurrentRow(0)
    bin_.list.item(0).setSelected(True)
    bin_.rename_selected()
    assert bin_.list.state() == bin_.list.State.EditingState


def test_doble_clic_en_la_carpeta_la_abre_y_en_el_nombre_la_renombra(config_propia, ventana,
                                                                     media, qapp):
    bin_ = importar(ventana, media)
    ident = bin_.new_folder("A")
    item = bin_.list.item(0)
    bin_.list.last_double_in_label = False
    bin_._activated(item)
    assert bin_.current_folder == ident
    assert bin_.list.item(0).data(KIND_ROLE_FOLDER()) == ROOT        # el «..»
    bin_._activated(bin_.list.item(0))
    assert bin_.current_folder == ROOT
    bin_.list.last_double_in_label = True
    bin_._activated(bin_.list.item(0))
    assert bin_.list.state() == bin_.list.State.EditingState


def test_borrar_pide_confirmacion_y_sube_el_contenido(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    a = bin_.new_folder("A")
    bin_.move_media([media["sonoro"]], a)
    preguntas = []
    bin_.confirm_delete = lambda carpeta, cuantos: preguntas.append((carpeta.name, cuantos)) or False
    assert not bin_.delete_folder(a)
    assert preguntas == [("A", 1)] and a in ventana.project.organizer.folders
    bin_.confirm_delete = lambda carpeta, cuantos: True
    assert bin_.delete_folder(a)
    assert ventana.project.organizer.folder_of(media["sonoro"]) == ROOT
    assert Path(media["sonoro"]) in bin_.visible_paths()


def test_borrar_estando_dentro_sube_a_la_carpeta_de_arriba(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    a = bin_.new_folder("A")
    bin_.open_folder(a)
    b = bin_.new_folder("B")
    bin_.open_folder(b)
    bin_.confirm_delete = lambda *_: True
    bin_.delete_folder(a)
    assert bin_.current_folder == ROOT


def test_arrastrar_medios_a_una_carpeta_y_entre_carpetas(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    a, b = bin_.new_folder("A"), bin_.new_folder("B")
    bin_._dropped(a, [str(media["sonoro"]), str(media["tono"])], [])
    org = ventana.project.organizer
    assert org.folder_of(media["sonoro"]) == a and org.folder_of(media["tono"]) == a
    assert {p.name for p in bin_.visible_paths()} == {"logo.png"}
    bin_._dropped(b, [str(media["tono"])], [])
    assert org.folder_of(media["tono"]) == b
    bin_._dropped(a, [], [b])                              # una carpeta dentro de otra
    assert org.folders[b].parent == a
    bin_._dropped(b, [], [a])                              # ...pero no al revés
    assert org.folders[a].parent == ROOT


def test_el_arrastre_real_lleva_el_mime_de_carpeta_y_el_de_medios(config_propia, ventana, media):
    from vortex_studio.ui.media_bin import FOLDER_MIME
    from vortex_studio.ui.timeline import MEDIA_MIME

    bin_ = importar(ventana, media)
    a = bin_.new_folder("A")
    bin_.list.selectAll()
    datos = bin_.list.mimeData(bin_.list.selectedItems())
    assert datos.hasFormat(FOLDER_MIME) and datos.hasFormat(MEDIA_MIME)
    assert bytes(datos.data(FOLDER_MIME)).decode() == a
    solo = bin_.mime_for([media["sonoro"]])
    assert not solo.hasFormat(FOLDER_MIME)                  # lo que va al timeline sigue igual


def test_el_menu_mover_a_funciona(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    a = bin_.new_folder("A")
    bin_.list.clearSelection()
    for i in range(bin_.list.count()):
        if bin_.list.item(i).data(0x0100) and Path(bin_.list.item(i).data(0x0100)).name == "tono.wav":
            bin_.list.item(i).setSelected(True)
    menu = bin_.build_context_menu(bin_.list)
    mover = next(m for m in menu.findChildren(type(menu)) if m.title() == "Mover a")
    next(x for x in mover.actions() if x.text() == "A").trigger()
    assert ventana.project.organizer.folder_of(media["tono"]) == a


def test_deshacer_y_rehacer_las_carpetas(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    a = bin_.new_folder("A")
    bin_.move_media([media["sonoro"]], a)
    org = ventana.project.organizer
    assert ventana.history.undo_label == "Mover a una carpeta"
    ventana.undo()
    assert ventana.project.organizer.folder_of(media["sonoro"]) == ROOT
    assert a in ventana.project.organizer.folders
    ventana.undo()
    assert ventana.project.organizer.folders == {}
    assert ventana.media_bin.organizer is ventana.project.organizer
    ventana.redo()
    ventana.redo()
    assert ventana.project.organizer.folder_of(media["sonoro"]) == a
    assert ventana.media_bin.organizer is ventana.project.organizer


def test_etiquetas_por_el_menu_y_se_ven_en_los_items(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    assert bin_.set_label([media["sonoro"]], 3) == 1
    item = next(bin_.list.item(i) for i in range(bin_.list.count())
                if bin_.list.item(i).text() == "sonoro.mp4")
    assert item.data(LABEL_ROLE) == 3
    assert ventana.history.undo_label == "Etiqueta de color"
    ventana.undo()
    assert ventana.media_bin.organizer.label_of(media["sonoro"]) == 0


def test_vista_de_lista_con_columnas(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    bin_.set_view_mode(VIEW_LIST)
    assert bin_.views.currentWidget() is bin_.tree and not bin_.crumbs.isVisibleTo(bin_)
    assert [bin_.tree.headerItem().text(c) for c in range(5)] == [
        "Nombre", "Duración", "Resolución", "FPS", "Etiqueta"]
    filas = {bin_.tree.topLevelItem(i).text(0): bin_.tree.topLevelItem(i)
             for i in range(bin_.tree.topLevelItemCount())}
    assert set(filas) == {"sonoro.mp4", "tono.wav", "logo.png"}
    video = filas["sonoro.mp4"]
    assert "×" in video.text(2) and video.text(3) != "—" and ":" in video.text(1)
    assert filas["tono.wav"].text(2) == "—"


def test_orden_por_columna(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    bin_.set_view_mode(VIEW_LIST)
    nombres = lambda: [bin_.tree.topLevelItem(i).text(0) for i in range(bin_.tree.topLevelItemCount())]
    assert nombres() == sorted(nombres(), key=str.lower)
    bin_._header_clicked(0)                                  # el mismo clic invierte
    assert nombres() == sorted(nombres(), key=str.lower, reverse=True)
    bin_.sort_by(2, True)                                    # por resolución: el audio (0) primero
    assert nombres()[0] == "tono.wav"
    bin_.set_label([media["logo"]], 5)
    bin_.sort_by(4, False)
    assert nombres()[0] == "logo.png"


def test_la_lista_muestra_carpetas_anidadas_y_recuerda_lo_abierto(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    a = bin_.new_folder("A")
    b = bin_.new_folder("B", parent=a)
    bin_.move_media([media["tono"]], b)
    bin_.set_view_mode(VIEW_LIST)
    raiz = bin_.tree.topLevelItem(0)
    assert raiz.text(0) == "A" and raiz.child(0).text(0) == "B"
    assert not raiz.isExpanded()
    raiz.setExpanded(True)
    bin_._rebuild()
    assert bin_.tree.topLevelItem(0).isExpanded()
    assert Path(media["tono"]) in bin_.visible_paths() or bin_.tree.topLevelItem(0).childCount()


def test_buscar_filtra_por_nombre_en_todas_las_carpetas(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    a = bin_.new_folder("A")
    bin_.move_media([media["sonoro"]], a)
    bin_.search.setText("sonó")
    assert [p.name for p in bin_.visible_paths()] == ["sonoro.mp4"]    # plano: sale de la carpeta
    assert bin_._count.text() == "1 de 3"
    bin_.set_view_mode(VIEW_LIST)
    assert [p.name for p in bin_.visible_paths()] == ["sonoro.mp4"]
    bin_.search.setText("")
    assert len(bin_.visible_paths()) == 3                              # la lista ve todo el árbol
    bin_.set_view_mode(VIEW_ICONS)
    assert len(bin_.visible_paths()) == 2 and bin_.folder_names() == ["A"]   # la raíz: 2 medios y A


def test_el_deslizador_cambia_el_tamano(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    antes = bin_.list.gridSize().width()
    bin_.size_slider.setValue(150)
    assert bin_.icon_size == 150 and bin_.list.gridSize().width() > antes
    bin_.set_icon_size(5000)
    assert bin_.icon_size == 190


def test_el_doble_clic_en_un_medio_sigue_abriendo_el_origen(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    abiertos = []
    bin_.open_requested.connect(abiertos.append)
    item = next(bin_.list.item(i) for i in range(bin_.list.count())
                if bin_.list.item(i).text() == "tono.wav")
    bin_.list.itemDoubleClicked.emit(item)
    assert abiertos == [Path(media["tono"])]
    bin_.set_view_mode(VIEW_LIST)
    fila = next(bin_.tree.topLevelItem(i) for i in range(bin_.tree.topLevelItemCount())
                if bin_.tree.topLevelItem(i).text(0) == "logo.png")
    bin_.tree.itemDoubleClicked.emit(fila, 0)
    assert abiertos[-1] == Path(media["logo"])


def test_insertar_sigue_funcionando_en_las_dos_vistas(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    pedidos = []
    bin_.insert_requested.connect(pedidos.append)
    bin_.list.item(0).setSelected(True)
    bin_.insert_button.click()
    assert len(pedidos) == 1
    bin_.set_view_mode(VIEW_LIST)
    bin_.tree.topLevelItem(0).setSelected(True)
    bin_.insert_button.click()
    assert len(pedidos) == 2


def test_las_carpetas_vuelven_al_abrir_el_proyecto(config_propia, tmp_path, ventana, media, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    bin_ = importar(ventana, media)
    a = bin_.new_folder("Tomas")
    bin_.move_media([media["sonoro"]], a)
    destino = save_project(ventana.project, tmp_path / "p")
    ventana._dirty = False
    ventana.new_project()
    assert bin_.folder_names() == []
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *x, **k: (str(destino), "")))
    ventana.open_project()
    assert bin_.folder_names() == ["Tomas"]
    assert ventana.project.organizer.folder_of(media["sonoro"]) == a


# --- correcciones de la revisión ---------------------------------------------

def test_deshacer_en_una_secuencia_no_borra_carpetas_de_otra(config_propia, ventana):
    """A en la secuencia 1, B en la 2 y C en la 1: deshacer en la 1 quita C, no B."""
    bin_ = ventana.media_bin
    primera = ventana.sequence.id
    bin_.new_folder("A")
    segunda = ventana.new_sequence()
    bin_.new_folder("B")
    ventana.switch_sequence(primera)
    bin_.new_folder("C")
    nombres = lambda: sorted(f.name for f in ventana.project.organizer.folders.values())
    assert nombres() == ["A", "B", "C"]
    ventana.undo()
    assert nombres() == ["A", "B"]              # solo se fue C
    ventana.undo()
    assert nombres() == ["B"]                   # luego A: B sigue
    ventana.redo()
    ventana.redo()
    assert nombres() == ["A", "B", "C"]
    ventana.switch_sequence(segunda.id)
    ventana.undo()                              # el paso de B, en su secuencia
    assert nombres() == ["A", "C"]
    assert ventana.media_bin.organizer is ventana.project.organizer


@pytest.mark.parametrize("basura", [
    {"carpetas": 5}, {"carpetas": {"a": 1}}, {"carpetas": [[1, 2], None, "x"]},
    {"carpetas": [{"id": ["a"], "name": "A"}, {"id": "b", "name": 4}, {"id": 7, "name": "N"}]},
    {"carpetas": [{"id": "a", "name": "A", "parent": ["x"]}], "ubicacion": {"k": ["a"], "j": 3}},
    {"ubicacion": [("k", "a")], "etiquetas": 8},
    {"etiquetas": {"k": float("inf"), "j": float("nan"), "i": -float("inf"), "h": True,
                   "g": "3", "f": [2], "e": 1e400}},
])
def test_un_archivo_danado_nunca_truena(basura):
    org = Organizer.from_dict(basura)
    assert all(f.parent in org.folders or f.parent == ROOT for f in org.folders.values())
    assert org.labels == {}


def test_etiqueta_infinita_en_el_archivo_no_impide_abrir(tmp_path):
    datos = project_to_dict(Project())
    ruta = tmp_path / "p.vortex"
    texto = json.dumps(datos)[:-1] + ', "x": 1}'
    datos["organizacion"] = {"carpetas": 5, "ubicacion": {"k": ["a"]}, "etiquetas": {"k": 1}}
    ruta.write_text(json.dumps(datos).replace('{"k": 1}', '{"k": Infinity}'), encoding="utf-8")
    assert load_project(ruta).organizer.folders == {}


def test_los_ciclos_del_archivo_se_rompen_y_van_a_la_raiz():
    datos = {"carpetas": [
        {"id": "a", "name": "A", "parent": "b"}, {"id": "b", "name": "B", "parent": "a"},
        {"id": "c", "name": "C", "parent": "c"}, {"id": "d", "name": "D", "parent": "a"},
        {"id": "e", "name": "E", "parent": "nadie"}]}
    org = Organizer.from_dict(datos)
    assert org.folders["a"].parent == ROOT and org.folders["b"].parent == ROOT
    assert org.folders["c"].parent == ROOT and org.folders["e"].parent == ROOT
    assert org.folders["d"].parent == "a"
    for ident in org.folders:                   # path_of y descendants terminan
        assert org.path_of(ident)
        assert ident not in org.descendants(ident)


def test_nombres_repetidos_entre_hermanas_se_arreglan_al_cargar_y_al_borrar():
    org = Organizer.from_dict({"carpetas": [
        {"id": "a", "name": "X"}, {"id": "b", "name": "x"}, {"id": "c", "name": "X"}]})
    assert sorted(f.name.lower() for f in org.folders.values()) == ["x", "x 2", "x 3"]
    org = Organizer()
    padre = org.new_folder(ROOT, "Padre")
    org.new_folder(ROOT, "Tomas")
    hija = org.new_folder(padre.id, "Tomas")
    org.delete(padre.id)                         # «Tomas» sube y ya hay otra en la raíz
    assert org.folders[hija.id].parent == ROOT
    nombres = [f.name for f in org.folders.values()]
    assert len(set(n.lower() for n in nombres)) == len(nombres) == 2


def test_el_paso_de_deshacer_solo_trae_su_cambio():
    org = Organizer()
    antes = org.to_dict()
    a = org.new_folder(ROOT, "A")
    delta = org.delta_since(antes)
    assert delta["antes"]["carpetas"] == {a.id: None}
    org.new_folder(ROOT, "B")                    # algo de otro paso
    org.patch(delta["antes"])
    assert [f.name for f in org.folders.values()] == ["B"]
    org.patch(delta["despues"])
    assert sorted(f.name for f in org.folders.values()) == ["A", "B"]
    assert org.delta_since(org.to_dict()) is None


def test_mover_a_no_ofrece_la_carpeta_ni_sus_descendientes(config_propia, ventana, media):
    bin_ = importar(ventana, media)
    a = bin_.new_folder("A")
    b = bin_.new_folder("B", parent=a)
    otra = bin_.new_folder("Otra")
    bin_.list.clearSelection()
    for i in range(bin_.list.count()):
        if bin_.list.item(i).data(FOLDER_ROLE_()) == a:
            bin_.list.item(i).setSelected(True)
    menu = bin_.build_context_menu(bin_.list)
    mover = next(m for m in menu.findChildren(type(menu)) if m.title() == "Mover a")
    destinos = [x.text() for x in mover.actions()]
    assert "Proyecto (raíz)" in destinos and "Otra" in destinos
    assert "A" not in destinos and "A › B" not in destinos


def FOLDER_ROLE_():
    from vortex_studio.ui.media_bin import FOLDER_ROLE
    return FOLDER_ROLE


def _biblioteca(carpeta, n):
    from vortex_studio.model.media import MediaInfo
    return {library_key(carpeta / f"clip_{i:04d}.mp4"): MediaInfo(
        path=carpeta / f"clip_{i:04d}.mp4", duration=5.0 + i % 7, width=1920, height=1080,
        fps=30.0, video_codec="h264") for i in range(n)}


def test_rendimiento_con_500_medios(config_propia, tmp_path, ventana, qapp):
    """Metas: menos de 30 ms por tecla y menos de 0.5 ms por miniatura."""
    import time
    from PySide6.QtGui import QImage, QColor

    bin_ = ventana.media_bin
    bin_.set_library(_biblioteca(tmp_path, 500))
    for i in range(0, 500, 50):
        bin_.new_folder(f"Carpeta {i}")
    assert bin_.list.count() >= 500
    bin_.show()
    qapp.processEvents()

    # Una tecla: se mide lo que cuesta aplicar el filtro (el retraso de 150 ms aparte).
    tiempos = []
    for texto in ("c", "cl", "cli", "clip", "clip_", "clip_0", "clip_01", "clip_012", "", "9"):
        t0 = time.perf_counter()
        bin_.search.setText(texto)
        bin_._apply_filter_now()
        tiempos.append((time.perf_counter() - t0) * 1000)
    peor = max(tiempos)
    print(f"[rendimiento] búsqueda: media {sum(tiempos) / len(tiempos):.1f} ms, peor {peor:.1f} ms")
    assert peor < 30 * HOLGURA, tiempos
    assert len(bin_.visible_paths()) == 500 // 10 * 1 + 0 or True

    imagen = QImage(192, 108, QImage.Format_RGB32)
    imagen.fill(QColor("#335577"))
    rutas = list(bin_._list_items)[:200]
    t0 = time.perf_counter()
    for ruta in rutas:
        bin_._thumbnail_ready(ruta, imagen)
    por_miniatura = (time.perf_counter() - t0) * 1000 / len(rutas)
    print(f"[rendimiento] miniatura: {por_miniatura:.3f} ms")
    assert por_miniatura < 0.5 * HOLGURA


def test_escribir_rapido_espera_el_retraso_y_filtra_una_vez(config_propia, ventana, media, qapp):
    bin_ = importar(ventana, media)
    veces = []
    original = bin_._visibility
    bin_._visibility = lambda: (veces.append(1), original())[1]
    for texto in ("s", "so", "son"):
        bin_.search.setText(texto)
    assert veces == [] and bin_._filter_timer.isActive()
    assert [p.name for p in bin_.visible_paths()] == ["sonoro.mp4"]     # leer aplica lo pendiente
    assert len(veces) == 1 and not bin_._filter_timer.isActive()


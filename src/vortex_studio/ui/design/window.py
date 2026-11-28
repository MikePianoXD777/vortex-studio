"""La ventana del modo Diseño: gráficos animados, como After Effects pero con
la cara de Vortex Photo.

Arriba, la composición que se edita (un proyecto puede tener varias); a la
izquierda los paneles de Photo para poner cosas más «Plantillas» y «Animar»;
al centro el lienzo de Photo con su barra contextual; abajo el transporte y la
línea de tiempo de capas. La composición vive en el proyecto de video: cada
cambio se publica (`design/link.py`) y los clips del timeline que la usan se
actualizan solos.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from vortex_studio.design import io as design_io
from vortex_studio.design import layout, link
from vortex_studio.design.history import CompHistory
from vortex_studio.design.model import Composition
from vortex_studio.photo import io as photo_io
from vortex_studio.photo.document import KIND_IMAGE, KIND_SHAPE, KIND_TEXT
from vortex_studio.ui import theme
from vortex_studio.ui.design.panels import AnimatePanel, CompDialog, CurveDialog, TemplatesPanel
from vortex_studio.ui.design.session import DesignSession
from vortex_studio.ui.design.timeline import CompTimeline
from vortex_studio.ui.photo.canvas import CanvasView
from vortex_studio.ui.photo.context_bar import ContextBar
from vortex_studio.ui.photo.controls import IconBtn, separator
from vortex_studio.ui.photo.edit_panel import EditPanel
from vortex_studio.ui.photo.panels import DrawPanel, ElementsPanel, TextPanel, UploadPanel
from vortex_studio.ui.photo.window import SideButton

SIDEBAR = (("diseno", "plantillas", "Plantillas"), ("subir", "subir", "Subir"),
           ("texto", "texto", "Texto"), ("elementos", "elementos", "Elementos"),
           ("dibujar", "dibujar", "Dibujar"), ("controles", "animar", "Animar"))
QUALITY = (("Automática", 0.0), ("Completa", 1.0), ("Mitad", 0.5), ("Un cuarto", 0.25))


def clock(t: float, fps: float) -> str:
    """m:ss:cc, con los cuadros al final como en un editor."""
    cuadros = int(round(t * fps))
    por_seg = max(1, int(round(fps)))
    return f"{cuadros // por_seg // 60}:{cuadros // por_seg % 60:02d}:{cuadros % por_seg:02d}"


class _Holder:
    """Un «proyecto» mínimo para cuando Diseño se abre sin el editor de video."""

    def __init__(self) -> None:
        self.comps: list[Composition] = []


class DesignWindow(QMainWindow):
    add_requested = Signal(object)       # «Agregar a la secuencia»: la composición
    comp_changed = Signal(str)           # el id de la composición que cambió
    comps_changed = Signal()             # se creó, borró o renombró alguna
    comp_deleted = Signal(object)        # la composición que se acaba de borrar
    save_requested = Signal()

    def __init__(self, project=None, parent=None) -> None:
        super().__init__(parent)
        self.setStyleSheet(theme.WINDOW_STYLE)
        self.setWindowTitle("Diseño — Vortex Studio")
        self.resize(1440, 860)
        self.setMinimumSize(1040, 640)
        self.project = project if project is not None else _Holder()
        self.histories: dict[str, CompHistory] = {}
        self._edit_open = False
        # ¿Hay clips de esta composición en el timeline? Lo pone el editor de video.
        self.in_use = lambda comp_id: False
        self.session = DesignSession(self)
        s = self.session
        s.extra_keep = lambda: {a for c in self.project.comps for a in c.assets()}

        # --- piezas ---
        self.canvas = CanvasView(s)
        self.context = ContextBar(s)
        self.templates_panel = TemplatesPanel(
            "Plantillas", "Un clic y se abre como composición nueva, lista para cambiarle el texto.")
        self.upload_panel = UploadPanel(s)
        self.text_panel = TextPanel(s)
        self.elements_panel = ElementsPanel(s)
        self.draw_panel = DrawPanel(s)
        self.animate_panel = AnimatePanel(s)
        self.edit_panel = EditPanel(s)
        self.timeline = CompTimeline(s)
        self.panels = {"plantillas": self.templates_panel, "subir": self.upload_panel,
                       "texto": self.text_panel, "elementos": self.elements_panel,
                       "dibujar": self.draw_panel, "animar": self.animate_panel}
        self.left_stack = QStackedWidget()
        for p in self.panels.values():
            self.left_stack.addWidget(p)
        self.left_frame = QFrame()
        self.left_frame.setObjectName("panelizq")
        self.left_frame.setFixedWidth(292)
        self.left_frame.setStyleSheet(
            f"#panelizq {{ background:{theme.TARJETA}; border-right:1px solid {theme.BORDE}; }}")
        lf = QVBoxLayout(self.left_frame)
        lf.setContentsMargins(0, 0, 0, 0)
        lf.addWidget(self.left_stack)

        self.right_frame = QFrame()
        self.right_frame.setObjectName("panelder")
        self.right_frame.setFixedWidth(318)
        self.right_frame.setStyleSheet(
            f"#panelder {{ background:{theme.TARJETA}; border-left:1px solid {theme.BORDE}; }}")
        rf = QVBoxLayout(self.right_frame)
        rf.setContentsMargins(0, 0, 0, 0)
        rf.addWidget(self.edit_panel)
        self.right_frame.hide()

        self.sidebar = QFrame()
        self.sidebar.setObjectName("barraizq")
        self.sidebar.setFixedWidth(76)
        self.sidebar.setStyleSheet(
            f"#barraizq {{ background:{theme.FONDO}; border-right:1px solid {theme.BORDE}; }}")
        sl = QVBoxLayout(self.sidebar)
        sl.setContentsMargins(4, 8, 4, 8)
        sl.setSpacing(4)
        self.side_buttons: dict[str, SideButton] = {}
        for icono, clave, texto in SIDEBAR:
            b = SideButton(icono, texto)
            b.clicked.connect(lambda _=False, k=clave: self.toggle_panel(k))
            sl.addWidget(b, 0, Qt.AlignHCenter)
            self.side_buttons[clave] = b
        sl.addStretch(1)

        arriba = QWidget()
        al = QVBoxLayout(arriba)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(0)
        al.addWidget(self.context)
        al.addWidget(self.canvas, 1)
        fila = QWidget()
        fl = QHBoxLayout(fila)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(0)
        fl.addWidget(self.left_frame)
        fl.addWidget(arriba, 1)
        fl.addWidget(self.right_frame)

        abajo = QWidget()
        bl = QVBoxLayout(abajo)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        bl.addWidget(self._build_transport())
        bl.addWidget(self.timeline, 1)

        self.splitter = QSplitter(Qt.Vertical)
        self.splitter.setHandleWidth(1)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(fila)
        self.splitter.addWidget(abajo)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([540, 266])

        cuerpo = QWidget()
        cl = QHBoxLayout(cuerpo)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.sidebar)
        cl.addWidget(self.splitter, 1)

        raiz = QWidget()
        rl = QVBoxLayout(raiz)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self._build_top())
        rl.addWidget(cuerpo, 1)
        self.setCentralWidget(raiz)

        self._build_actions()
        self._connect()
        self.show_panel("plantillas")
        if self.project.comps:
            self.open_comp(self.project.comps[0])
        else:
            self.new_comp(ask=False)

    # --- armado ----------------------------------------------------------------

    def _build_top(self) -> QWidget:
        top = QFrame()
        top.setObjectName("barra")
        top.setFixedHeight(54)
        top.setStyleSheet(f"#barra {{ background:{theme.FONDO}; border-bottom:1px solid {theme.BORDE}; }}")
        lay = QHBoxLayout(top)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(6)
        marca = QLabel("Diseño")
        marca.setStyleSheet(f"color:{theme.TEXTO}; font-size:14px; font-weight:700; padding-right:8px;")
        lay.addWidget(marca)
        self.comp_box = QComboBox()
        self.comp_box.setFixedHeight(34)
        self.comp_box.setMinimumWidth(230)
        self.comp_box.setToolTip("La composición que se edita")
        self.comp_box.activated.connect(self._comp_picked)
        lay.addWidget(self.comp_box)
        self.btn_new = IconBtn("mas", "Composición nueva (Ctrl+N)", 34)
        self.btn_new.clicked.connect(lambda: self.new_comp())
        lay.addWidget(self.btn_new)
        self.btn_more = IconBtn("menu", "Más de esta composición", 34)
        self.more_menu = QMenu(self)
        self.btn_more.setMenu(self.more_menu)
        self.btn_more.setPopupMode(QToolButton.InstantPopup)
        lay.addWidget(self.btn_more)
        self.btn_settings = IconBtn("reglas", "Tamaño, cuadros por segundo y duración (Ctrl+K)", 34,
                                    text="Composición")
        self.btn_settings.clicked.connect(self.show_settings)
        lay.addWidget(self.btn_settings)
        self.btn_undo = IconBtn("deshacer", "Deshacer (Ctrl+Z)", 34)
        self.btn_redo = IconBtn("rehacer", "Rehacer (Ctrl+Shift+Z)", 34)
        self.btn_undo.clicked.connect(self.undo)
        self.btn_redo.clicked.connect(self.redo)
        lay.addWidget(self.btn_undo)
        lay.addWidget(self.btn_redo)
        lay.addStretch(1)
        self.btn_template = QPushButton("Exportar como plantilla")
        self.btn_template.setFixedHeight(34)
        self.btn_template.setCursor(Qt.PointingHandCursor)
        self.btn_template.setToolTip("La guarda en «Mis plantillas» para usarla en cualquier proyecto")
        self.btn_template.clicked.connect(lambda: self.export_template())
        lay.addWidget(self.btn_template)
        self.btn_add = QPushButton("Agregar a la secuencia")
        self.btn_add.setObjectName("primario")
        self.btn_add.setFixedHeight(34)
        self.btn_add.setCursor(Qt.PointingHandCursor)
        self.btn_add.setToolTip("La pone como clip en el editor de video, donde está el cursor")
        self.btn_add.clicked.connect(lambda: self.add_requested.emit(self.session.comp))
        lay.addWidget(self.btn_add)
        return top

    def _build_transport(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("transporte")
        bar.setFixedHeight(40)
        bar.setStyleSheet(f"#transporte {{ background:{theme.FONDO}; border-top:1px solid {theme.BORDE}; "
                          f"border-bottom:1px solid {theme.BORDE}; }}")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(4)
        self.btn_start = IconBtn("", "Ir al inicio (Inicio)", 28, text="⏮")
        self.btn_prev = IconBtn("", "Cuadro anterior (Re Pág)", 28, text="◀")
        self.btn_play = IconBtn("", "Reproducir (Espacio)", 30, text="▶")
        self.btn_next = IconBtn("", "Cuadro siguiente (Av Pág)", 28, text="▶▏")
        self.btn_loop = IconBtn("", "Repetir al llegar al final", 28, checkable=True, text="⟳")
        self.btn_loop.setChecked(True)
        self.btn_start.clicked.connect(lambda: self.go_to(0.0))
        self.btn_prev.clicked.connect(lambda: self.session.step(-1))
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_next.clicked.connect(lambda: self.session.step(1))
        self.btn_loop.toggled.connect(lambda on: setattr(self.session, "loop", on))
        for b in (self.btn_start, self.btn_prev, self.btn_play, self.btn_next, self.btn_loop):
            lay.addWidget(b)
        self.time_label = QLabel("0:00:00")
        self.time_label.setStyleSheet(f"color:{theme.TEXTO}; font-family:{theme.MONO}; font-size:13px; "
                                      "padding-left:10px;")
        self.total_label = QLabel("")
        self.total_label.setStyleSheet(f"color:{theme.MUY_TENUE}; font-family:{theme.MONO}; font-size:11px;")
        lay.addWidget(self.time_label)
        lay.addWidget(self.total_label)
        lay.addSpacing(12)
        self.status = QLabel("")
        self.status.setStyleSheet(f"color:{theme.MUY_TENUE}; font-size:11px;")
        lay.addWidget(self.status, 1)
        self.speed_label = QLabel("")
        self.speed_label.setToolTip("Lo que tarda en dibujarse cada cuadro al reproducir")
        self.speed_label.setStyleSheet(f"color:{theme.MUY_TENUE}; font-family:{theme.MONO}; font-size:10px;")
        lay.addWidget(self.speed_label)
        self.quality = QComboBox()
        self.quality.setFixedHeight(26)
        self.quality.setToolTip("Calidad de la vista al reproducir. Al exportar siempre va completa.")
        for nombre, valor in QUALITY:
            self.quality.addItem(nombre, valor)
        lay.addWidget(self.quality)
        lay.addWidget(separator())
        self.btn_zoom_out = IconBtn("menos", "Alejar el lienzo (Ctrl+−)", 26)
        self.zoom_label = QPushButton("50 %")
        self.zoom_label.setFlat(True)
        self.zoom_label.setFixedWidth(58)
        self.zoom_label.setToolTip("Zoom del lienzo. Clic para ajustar a la ventana (Ctrl+0)")
        self.zoom_label.setStyleSheet(f"border:none; background:transparent; color:{theme.TENUE};")
        self.btn_zoom_in = IconBtn("mas", "Acercar el lienzo (Ctrl++)", 26)
        self.btn_fit = IconBtn("ajustar", "Ajustar el lienzo a la ventana (Ctrl+0)", 26)
        self.btn_zoom_out.clicked.connect(self.canvas.zoom_out)
        self.btn_zoom_in.clicked.connect(self.canvas.zoom_in)
        self.btn_fit.clicked.connect(self.canvas.fit)
        self.zoom_label.clicked.connect(self.canvas.fit)
        for w in (self.btn_zoom_out, self.zoom_label, self.btn_zoom_in, self.btn_fit):
            lay.addWidget(w)
        return bar

    def _action(self, name: str, text: str, keys, fn) -> QAction:
        a = QAction(text, self)
        a.setShortcuts([QKeySequence(k) for k in keys])
        a.triggered.connect(lambda _=False: fn())
        self.addAction(a)
        self.actions_by_name[name] = a
        return a

    def _build_actions(self) -> None:
        self.actions_by_name: dict[str, QAction] = {}
        A, s = self._action, self.session
        A("undo", "Deshacer", ["Ctrl+Z"], self.undo)
        A("redo", "Rehacer", ["Ctrl+Shift+Z", "Ctrl+Y"], self.redo)
        A("copy", "Copiar", ["Ctrl+C"], s.copy_selected)
        A("cut", "Cortar", ["Ctrl+X"], s.cut_selected)
        A("paste", "Pegar", ["Ctrl+V"], s.paste)
        A("duplicate", "Duplicar", ["Ctrl+D"], s.duplicate_selected)
        A("select_all", "Seleccionar todo", ["Ctrl+A"], s.select_all)
        A("save", "Guardar el proyecto", ["Ctrl+S"], self.save_requested.emit)
        A("new", "Composición nueva", ["Ctrl+N"], self.new_comp)
        A("settings", "Ajustes de la composición", ["Ctrl+K"], self.show_settings)
        A("fit", "Ajustar a la ventana", ["Ctrl+0"], self.canvas.fit)
        A("zoom100", "Zoom 100 %", ["Ctrl+1"], self.canvas.zoom_100)
        A("zoom_in", "Acercar", ["Ctrl++", "Ctrl+="], self.canvas.zoom_in)
        A("zoom_out", "Alejar", ["Ctrl+-"], self.canvas.zoom_out)
        A("tool_move", "Mover", ["V"], lambda: s.set_tool("move"))
        A("text", "Texto", ["T"], self.add_text_and_edit)
        A("escape", "Salir del modo", ["Esc"], self.escape)
        A("close", "Cerrar Diseño", ["Ctrl+W"], self.close)
        # El tiempo.
        A("play", "Reproducir o pausar", ["Space"], self.toggle_play)
        A("frame_prev", "Cuadro anterior", ["PgUp", "Ctrl+Left"], lambda: s.step(-1))
        A("frame_next", "Cuadro siguiente", ["PgDown", "Ctrl+Right"], lambda: s.step(1))
        A("start", "Ir al inicio", ["Home"], lambda: self.go_to(0.0))
        A("end", "Ir al final", ["End"], lambda: self.go_to(s.last_time()))
        A("key_prev", "Keyframe anterior", ["J"], lambda: self.jump_key(-1))
        A("key_next", "Keyframe siguiente", ["K"], lambda: self.jump_key(1))
        A("trim_in", "La capa empieza aquí", ["["], lambda: self.trim_selected(True))
        A("trim_out", "La capa termina aquí", ["]"], lambda: self.trim_selected(False))
        A("reveal", "Desplegar las propiedades", ["U"], self.toggle_expand)
        A("add", "Agregar a la secuencia", ["Ctrl+Return"],
          lambda: self.add_requested.emit(self.session.comp))

        m = self.more_menu
        m.addAction("Renombrar…").triggered.connect(self.rename_comp)
        m.addAction("Duplicar la composición").triggered.connect(self.duplicate_comp)
        m.addAction(self.actions_by_name["settings"])
        m.addSeparator()
        m.addAction("Exportar como plantilla…").triggered.connect(lambda: self.export_template())
        m.addAction("Exportar un cuadro como PNG…").triggered.connect(self.export_frame)
        m.addSeparator()
        m.addAction("Eliminar la composición").triggered.connect(self.delete_comp)

    def _connect(self) -> None:
        s, c, ctx = self.session, self.canvas, self.context
        s.committed.connect(lambda _l: self._refresh())
        s.selection_changed.connect(self._selection_changed)
        s.document_replaced.connect(self._refresh)
        s.message.connect(self.say)
        s.time_changed.connect(self._time_changed)
        s.playing_changed.connect(self._playing_changed)
        s.comp_changed.connect(lambda: self.comp_changed.emit(s.comp.id))
        s.on_frame = self._show_frame
        s.play_scale = self._play_scale
        c.zoom_changed.connect(lambda z: self.zoom_label.setText(f"{round(z * 100)} %"))
        c.files_dropped.connect(self.add_files)
        c.image_dropped.connect(self._image_dropped)
        ctx.open_edit_photo.connect(lambda: self.open_edit(
            "filtros" if (s.single() and s.single().kind == KIND_IMAGE) else "ajustes"))
        ctx.open_effects.connect(lambda: self.open_edit("efectos"))
        ctx.crop_requested.connect(lambda: self.say("El recorte de fotos se hace en el modo Fotos."))
        self.edit_panel.closed.connect(self.close_edit)
        self.upload_panel.pick_requested.connect(self.pick_images)
        self.templates_panel.chosen.connect(self.add_comp)
        self.timeline.curve_requested.connect(self.open_curve)
        s.tool_changed.connect(lambda t: self.show_panel("dibujar") if t in ("brush", "erase") else None)

    # --- composiciones -----------------------------------------------------------

    def _unique_name(self, base: str) -> str:
        usados = {c.name for c in self.project.comps}
        if base not in usados:
            return base
        raiz = base.rstrip("0123456789 ").strip() or base
        n = 2
        while f"{raiz} {n}" in usados:
            n += 1
        return f"{raiz} {n}"

    def open_comp(self, comp: Composition) -> None:
        """Pone esa composición en el lienzo, con su propio historial."""
        self.canvas.end_text_edit()
        if comp not in self.project.comps:
            self.project.comps.append(comp)
        if layout.needs_layout(comp):
            layout.apply_hug(comp)
        historia = self.histories.get(comp.id)
        self.session.set_comp(comp, historia)
        self.histories[comp.id] = self.session.history
        self.close_edit()
        self._fill_comps()
        self._refresh()
        QTimer.singleShot(0, self.canvas.fit)
        QTimer.singleShot(0, self.timeline.fit)

    def add_comp(self, comp: Composition) -> Composition:
        """Una composición nueva en el proyecto (de una plantilla, o vacía)."""
        comp.name = self._unique_name(comp.name)
        self.project.comps.append(comp)
        self.open_comp(comp)
        self.comps_changed.emit()
        self.comp_changed.emit(comp.id)
        return comp

    def new_comp(self, ask: bool = True) -> Composition | None:
        comp = Composition(name=self._unique_name("Composición 1"))
        actual = getattr(self.session, "comp", None)
        if actual is not None and self.project.comps:
            comp.width, comp.height, comp.fps = actual.width, actual.height, actual.fps
        if ask:
            dialogo = CompDialog(comp, self, "Composición nueva")
            if not dialogo.exec():
                return None
            dialogo.apply_to(comp)
        return self.add_comp(comp)

    def duplicate_comp(self) -> Composition:
        copia = self.session.comp.copy(new_identity=True)
        copia.name = self.session.comp.name + " copia"
        return self.add_comp(copia)

    def rename_comp(self, name: str | None = None) -> None:
        comp = self.session.comp
        if not isinstance(name, str):
            name, ok = QInputDialog.getText(self, "Renombrar", "Nombre de la composición:", text=comp.name)
            if not ok:
                return
        name = name.strip()
        if name and name != comp.name:
            self.session.change("Renombrar composición", lambda: setattr(comp, "name", name))
            self._fill_comps()
            self.comps_changed.emit()

    def delete_comp(self) -> None:
        comp = self.session.comp
        if self.in_use(comp.id):
            # Borrarla dejaría clips apuntando a nada. Se quitan primero en el editor
            # (eso sí se puede deshacer) y luego se borra aquí.
            self.say("Esa composición está en la secuencia: quita primero sus clips.")
            return
        self.project.comps.remove(comp)
        self.histories.pop(comp.id, None)
        link.forget(comp.id)
        self.comp_deleted.emit(comp)        # el editor la guarda por si se deshace
        if self.project.comps:
            self.open_comp(self.project.comps[-1])
        else:
            self.new_comp(ask=False)
        self.comps_changed.emit()

    def show_settings(self) -> None:
        comp = self.session.comp
        dialogo = CompDialog(comp, self)
        if dialogo.exec():
            self.apply_settings(dialogo.values())

    def apply_settings(self, valores: dict) -> None:
        comp = self.session.comp
        antes = (comp.width, comp.height)

        def poner():
            for campo, valor in valores.items():
                setattr(comp, campo, valor)
            # Las capas que llegaban al final de la composición siguen llegando.
            for cl in comp.layers:
                cl.out = min(cl.out, comp.duration) if cl.out < self._dur_antes - 1e-6 else comp.duration
                cl.inp = min(cl.inp, max(0.0, cl.out - comp.frame))
        self._dur_antes = comp.duration
        self.session.change("Ajustes de la composición", poner)
        self.session.set_time(min(self.session.time, self.session.last_time()))
        self._fill_comps()
        self.comps_changed.emit()
        if antes != (comp.width, comp.height):
            self.session.document_replaced.emit()
        self.timeline.fit()

    def _fill_comps(self) -> None:
        self.comp_box.blockSignals(True)
        self.comp_box.clear()
        for comp in self.project.comps:
            self.comp_box.addItem(comp.name, comp.id)
        self.comp_box.setCurrentIndex(max(0, self.comp_box.findData(self.session.comp.id)))
        self.comp_box.blockSignals(False)

    def _comp_picked(self, indice: int) -> None:
        ident = self.comp_box.itemData(indice)
        comp = next((c for c in self.project.comps if c.id == ident), None)
        if comp is not None and comp is not self.session.comp:
            self.open_comp(comp)

    def set_project(self, project) -> None:
        """El editor abrió otro proyecto: sus composiciones son las de aquí."""
        self.project = project
        self.histories.clear()
        if project.comps:
            self.open_comp(project.comps[0])
        else:
            self.new_comp(ask=False)

    # --- plantillas y exportar -----------------------------------------------------

    def export_template(self, name: str | None = None):
        comp = self.session.comp
        if not isinstance(name, str):
            name, ok = QInputDialog.getText(self, "Exportar como plantilla",
                                            "Nombre de la plantilla:", text=comp.name)
            if not ok or not name.strip():
                return None
        self.canvas.end_text_edit()
        ruta = design_io.save_template(comp, name.strip())
        if self.templates_panel._built:
            self.templates_panel.rebuild()
        self.comps_changed.emit()
        self.say(f"Plantilla guardada: aparece en «Mis plantillas» ({ruta.name})")
        return ruta

    def export_frame(self) -> None:
        ruta, _ = QFileDialog.getSaveFileName(self, "Exportar un cuadro", self.session.comp.name + ".png",
                                              "Imagen PNG (*.png)")
        if ruta:
            with self.session.render_lock:
                img = self.session.comp_renderer.render(self.session.comp, self.session.time, 1.0)
            img.save(ruta if ruta.lower().endswith(".png") else ruta + ".png")
            self.say("Cuadro exportado")

    # --- paneles ---------------------------------------------------------------------

    def show_panel(self, clave: str) -> None:
        self.left_stack.setCurrentWidget(self.panels[clave])
        self.left_frame.show()
        for k, b in self.side_buttons.items():
            b.setChecked(k == clave)

    def toggle_panel(self, clave: str) -> None:
        if self.left_frame.isVisible() and self.left_stack.currentWidget() is self.panels[clave]:
            self.left_frame.hide()
            self.side_buttons[clave].setChecked(False)
        else:
            self.show_panel(clave)

    def open_edit(self, tab: str = "filtros") -> None:
        c = self.session.single()
        if c is None:
            return
        self._edit_open = True
        self.edit_panel.refresh()
        self.edit_panel.show_tab(tab if tab != "filtros" or c.kind == KIND_IMAGE else "ajustes")
        if c.kind in (KIND_TEXT, KIND_SHAPE):
            self.edit_panel.show_tab("efectos")
        self.right_frame.show()

    def close_edit(self) -> None:
        self._edit_open = False
        self.right_frame.hide()

    def open_curve(self, layer_id: str, prop_id: str) -> None:
        from vortex_studio.design import model as dm

        cl = self.session.comp.layer(layer_id)
        if cl is None or dm.PROPS[prop_id].kind == "color":
            self.say("Los colores se animan con keyframes, sin curva.")
            return
        self.curve_dialog = CurveDialog(self.session, cl, dm.PROPS[prop_id], self)
        self.curve_dialog.show()

    # --- estado -------------------------------------------------------------------------

    def _selection_changed(self) -> None:
        c = self.session.single()
        if self._edit_open and c is None:
            self.close_edit()
        elif self._edit_open:
            self.edit_panel.refresh()
        self._refresh()

    def _refresh(self) -> None:
        s = self.session
        h = s.history
        self.btn_undo.setEnabled(h.can_undo)
        self.btn_redo.setEnabled(h.can_redo)
        self.btn_undo.setToolTip(f"Deshacer: {h.undo_label}  (Ctrl+Z)" if h.can_undo else "Deshacer (Ctrl+Z)")
        self.btn_redo.setToolTip(f"Rehacer: {h.redo_label}  (Ctrl+Shift+Z)" if h.can_redo else "Rehacer")
        indice = self.comp_box.findData(s.comp.id)
        if indice >= 0 and self.comp_box.itemText(indice) != s.comp.name:
            self.comp_box.setItemText(indice, s.comp.name)
        self.setWindowTitle(f"{s.comp.name} — Diseño — Vortex Studio")
        self._time_changed(s.time)
        self._refresh_status()

    def say(self, text: str, keep: bool = False) -> None:
        self.status.setText(text)
        if not keep:
            QTimer.singleShot(4000, self._refresh_status)

    def _refresh_status(self) -> None:
        elegidas = self.session.selected_clayers()
        if len(elegidas) == 1:
            cl = elegidas[0]
            self.status.setText(f"{cl.name}   ·   de {cl.inp:.2f} s a {cl.out:.2f} s")
        elif elegidas:
            self.status.setText(f"{len(elegidas)} capas elegidas")
        else:
            self.status.setText("")

    def _time_changed(self, t: float) -> None:
        comp = self.session.comp
        self.time_label.setText(clock(t, comp.fps))
        self.total_label.setText(f"/ {clock(comp.duration, comp.fps)}")
        if self.session.playing and self.session.last_frame_ms:
            self.speed_label.setText(f"{self.session.last_frame_ms:4.1f} ms")

    def _playing_changed(self, on: bool) -> None:
        self.btn_play.setToolTip("Pausar (Espacio)" if on else "Reproducir (Espacio)")
        self.btn_play._text = "⏸" if on else "▶"
        self.btn_play.update()
        if not on:
            self.speed_label.setText("")

    # --- reproducir -------------------------------------------------------------------------

    def _play_scale(self) -> float:
        """A qué escala se dibuja al reproducir: la que se ve, sin pasarse de la elegida."""
        elegida = float(self.quality.currentData() or 0.0)
        vista = min(1.0, self.canvas.zoom * self.canvas.devicePixelRatioF())
        if elegida <= 0.0:
            # Automática: lo que cabe en pantalla, y en composiciones grandes, la mitad.
            comp = self.session.comp
            tope = 1.0 if comp.width * comp.height <= 1920 * 1080 else 0.5
            return max(0.1, min(vista, tope))
        return max(0.1, min(vista, elegida))

    def _show_frame(self, img, escala: float) -> None:
        self.canvas.show_frame(img, escala)

    def toggle_play(self) -> None:
        if self.canvas.is_editing():
            self.canvas.end_text_edit()
        self.session.toggle_play()

    def go_to(self, t: float) -> None:
        self.session.pause()
        self.session.set_time(t)

    def jump_key(self, direccion: int) -> None:
        s = self.session
        capas = s.selected_clayers() or list(s.comp.layers)
        from vortex_studio.design import model as dm

        candidatos = []
        for cl in capas:
            for t in dm.key_times(cl):
                g = round(t + cl.offset, 4)
                if (g > s.time + 1e-3) if direccion > 0 else (g < s.time - 1e-3):
                    candidatos.append(g)
        if candidatos:
            self.go_to(min(candidatos) if direccion > 0 else max(candidatos))

    def trim_selected(self, start: bool) -> None:
        s = self.session
        for cl in s.selected_clayers():
            if start:
                self.timeline.trim_layer(cl, inp=s.time)
            else:
                self.timeline.trim_layer(cl, out=s.time + s.comp.frame)

    def toggle_expand(self) -> None:
        elegidas = self.session.selected_clayers() or list(self.session.comp.layers)
        abrir = any(c.id not in self.timeline.expanded for c in elegidas)
        for c in elegidas:
            self.timeline.expand(c.id, abrir)

    # --- edición ------------------------------------------------------------------------------

    def undo(self) -> None:
        self.canvas.end_text_edit()
        self.session.undo()

    def redo(self) -> None:
        self.canvas.end_text_edit()
        self.session.redo()

    def add_text_and_edit(self) -> None:
        if self.canvas.is_editing():
            return
        capa = self.session.add_text(2)
        self.canvas.flush()
        self.canvas.begin_text_edit(capa.id)

    def escape(self) -> None:
        c, s = self.canvas, self.session
        if c.is_editing():
            c.end_text_edit()
        elif s.playing:
            s.pause()
        elif s.tool != "move":
            s.set_tool("move")
        elif self._edit_open:
            self.close_edit()
        else:
            self.close()        # nada más que salir: Esc cierra la ventana

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            if not self.timeline.delete_selected_keys():
                self.session.delete_selected()
            return
        super().keyPressEvent(e)

    def pick_images(self) -> None:
        rutas, _ = QFileDialog.getOpenFileNames(self, "Subir imágenes", "", photo_io.OPEN_FILTER)
        if rutas:
            self.add_files(rutas)

    def add_files(self, paths, x: float | None = None, y: float | None = None) -> None:
        for i, p in enumerate(str(p) for p in paths):
            at = (x + 24 * i, y + 24 * i) if x is not None and y is not None else None
            self.session.add_image(p, at=at)

    def _image_dropped(self, image, x: float, y: float) -> None:
        from vortex_studio.photo.render import from_qimage

        self.session.add_image(from_qimage(image), at=(x, y))

    def showEvent(self, e) -> None:
        super().showEvent(e)
        QTimer.singleShot(0, self.canvas.setFocus)

    def closeEvent(self, e) -> None:
        # No hay nada que guardar aquí: la composición vive en el proyecto de video.
        self.canvas.end_text_edit()
        self.session.pause()
        e.accept()

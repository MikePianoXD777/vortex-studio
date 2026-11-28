"""La ventana principal: amarra preview, timeline, transporte y paneles."""

from __future__ import annotations

import copy
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QElapsedTimer, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QImage, QKeySequence
from PySide6.QtWidgets import (
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QPushButton,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from vortex_studio.media import HAS_PYAV, probe_media
from vortex_studio.model.media import AUDIO, IMAGE, lookup
from vortex_studio.media.frameserver import READ_AHEAD, FrameJob, FrameServer
from vortex_studio.media.pool import SourcePool

from vortex_studio.media.mixer import AudioMixer
from vortex_studio.media.encoder import Cancelled, export_audio, export_video
from vortex_studio.media.presets import AUDIO as AUDIO_PRESET
from vortex_studio.media.presets import DEFAULT as DEFAULT_PRESET
from vortex_studio.media.presets import encode_args, output_size, supports_parallel
from vortex_studio.ui.export_dialog import ExportDialog
from vortex_studio.model import (
    ANCHORS,
    AUDIO_MODES,
    BLENDS,
    FIT_MODES,
    PROPS,
    SHAPES,
    Clip,
    Delete,
    Fill,
    ImageOverlay,
    Link,
    Paste,
    PasteAttributes,
    Project,
    Sequence,
    SetSpeed,
    Split,
    Title,
    Unlink,
    timecode,
)
from vortex_studio.model.commands import copy_items, new_link, overwrite
from vortex_studio.model.project import DIP_BLACK, DIP_WHITE, CROSS, SAMPLINGS, Marker
from vortex_studio.model import interchange, multicam, timeremap, versions
from vortex_studio.model.transform import FILL
from vortex_studio.model.autosave import (
    AUTOSAVE_SECONDS,
    discard,
    list_recoverable,
    load_recovery,
    write_autosave,
)
from vortex_studio.model.history import History
from vortex_studio.model.serialize import EXTENSION, load_project, save_project
from vortex_studio.ui.audio_player import AudioPlayer
from vortex_studio.ui.pistas_ui import TracksMixin
from vortex_studio.ui.premiere_edit import PremiereEditMixin
from vortex_studio.ui.mask_pen_glue import MaskPenMixin
from vortex_studio.ui.source_monitor import SourceMonitor
from vortex_studio.ui.compositor import Layer, clear_mask_cache, compose
from vortex_studio.ui.dialogs import MarkerDialog, PasteAttributesDialog
from vortex_studio.ui.imagenes import load_image
from vortex_studio.ui.panels import PropertiesPanel
from vortex_studio.ui import theme
from vortex_studio.ui.timeline_tools import TimelineTools
from vortex_studio.ui.meters import AudioMeter
from vortex_studio.ui.topbar import TopBar
from vortex_studio.ui.widgets import Card, style_dock
from vortex_studio.model.overlays import AdjustmentLayer, align_for_anchor
from vortex_studio.model.project import NestedClip
from vortex_studio.model.transitions import TransitionOp, valid_direction
from vortex_studio.model.nesting import children_of, would_cycle
from vortex_studio.model import render_zones
from vortex_studio.ui import render_cache
from vortex_studio.ui.renderer import (
    SequenceRenderer,
    adjustment_layer,
    fill_layer,
    transition_layer,
    inside,
    layer_for,
    local_in,
    material_time,
    overlays_at,
    titles_at,
)
from vortex_studio.ui.keyframe_editor import KeyframeEditor
from vortex_studio.ui.scopes import ScopesDock
from vortex_studio.ui.text_panel import TextDock
from vortex_studio.ui.essential_panel import EssentialSoundDock
from vortex_studio.ui.effect_controls import EffectControlsDock
from vortex_studio.ui.mixer_panel import MixerPanel
from vortex_studio.ui.transitions_ui import TransitionsMixin
from vortex_studio.model import subtitles
from vortex_studio.model.project import Track
from vortex_studio.model import animate
from vortex_studio.ui.preview import PreviewWidget
from vortex_studio.ui.shortcuts import DEFAULTS, ShortcutsDialog, load_shortcuts
from vortex_studio.model.commands import RippleDelete, Slip, split_item
from vortex_studio.model.serialize import item_from_dict, sequence_to_dict
from vortex_studio.media.proxy import existing_proxy, needs_proxy
from vortex_studio.model.media import VIDEO
from vortex_studio.model.bins import Organizer
from vortex_studio.ui.media_bin import MediaBin
from vortex_studio.ui.workspaces import Workspaces
from vortex_studio.ui.proxies import ProxyManager
from vortex_studio.ui.render_queue import (
    CANCELLED,
    DONE,
    FAILED,
    RenderJob,
    RenderQueue,
    RenderQueuePanel,
)
from vortex_studio.ui.resolucion import ResolutionBar, load_scales, save_scales, valid_scale
from vortex_studio.ui.settings import load_settings, save_settings
from vortex_studio.ui.timeline import (
    HEADER_WIDTH,
    TOOL_HAND,
    TOOL_RAZOR,
    TOOL_RIPPLE,
    TOOL_ROLL,
    TOOL_SELECT,
    TOOL_SLIDE,
    TOOL_SLIP,
    TOOL_STRETCH,
    TOOL_TRACK_FWD,
    TOOL_ZOOM,
    TimelineScrollBar,
    TimelineWidget,
)
from vortex_studio.ui.transport import SPEEDS, TransportBar

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mpg", ".mpeg"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
AUDIO_EXT = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus"}

MEDIA_FILTER = (
    "Medios (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.png *.jpg *.jpeg *.webp *.bmp "
    "*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus);;"
    "Video (*.mp4 *.mov *.mkv *.avi *.webm *.m4v);;"
    "Audio (*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus);;"
    "Imágenes (*.png *.jpg *.jpeg *.webp *.bmp *.gif);;"
    "Todos los archivos (*)"
)
PROJECT_FILTER = f"Proyecto de Vortex Studio (*{EXTENSION});;Todos los archivos (*)"
EXPORT_FILTER = "PNG (*.png);;JPEG (*.jpg)"
VIDEO_OUT_FILTER = "Video MP4 (*.mp4)"
AUDIO_OUT_FILTER = "Audio M4A (*.m4a)"

HEAVY_MODIFIERS = Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier

NAV_KEYS = {Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down,
            Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown}

# Widgets donde el usuario escribe: ahí los atajos de tecla suelta se apagan.
TYPING_WIDGETS = (QPlainTextEdit, QLineEdit, QAbstractSpinBox, QComboBox, QKeySequenceEdit)

# Atajos que un cuadro de texto necesita para sí: copiar y pegar el texto de
# un subtítulo no puede pegar un clip en el timeline.
TEXT_KEYS = {"editar.copiar", "editar.cortar_copia", "editar.pegar", "editar.pegar_atributos"}

TRACK_FLAG_LABELS = {
    ("enabled", True): "Mostrar {}", ("enabled", False): "Ocultar {}",
    ("locked", True): "Bloquear {}", ("locked", False): "Desbloquear {}",
    ("muted", True): "Silenciar {}", ("muted", False): "Quitar silencio a {}",
    ("solo", True): "Solo en {}", ("solo", False): "Quitar solo a {}",
    ("target", True): "{} como pista de destino", ("target", False): "{} deja de ser destino",
}


def _is_nav_key(sequence: QKeySequence) -> bool:
    """¿El atajo usa flechas, Inicio, Fin o Re Pág / Av Pág?"""
    return not sequence.isEmpty() and sequence[0].key() in NAV_KEYS


def _is_plain_key(sequence: QKeySequence) -> bool:
    """¿El atajo le estorba a quien está escribiendo?

    Una tecla suelta, sin Ctrl ni Alt, sí: teclear una "c" activaría la
    navaja. Y las de navegación también, **aunque lleven Ctrl**: `Ctrl+←`
    salta una palabra dentro de un cuadro de texto, y como atajo del editor
    se la robaría a quien está corrigiendo un subtítulo.
    """
    if sequence.isEmpty():
        return False
    if _is_nav_key(sequence):
        return True
    return not bool(sequence[0].keyboardModifiers() & HEAVY_MODIFIERS)


class _FrameSignal(QObject):
    """Lleva el aviso del hilo de decodificación al hilo de la interfaz.

    El servidor de cuadros no sabe de Qt: avisa llamando a una función desde
    su hilo. Emitir una señal desde ahí la encola hacia el hilo de la
    ventana, que es el único que puede tocar los widgets.
    """

    ready = Signal()


DEFAULT_TITLE_SECONDS = 3.0
DEFAULT_IMAGE_SECONDS = 4.0


NOMBRES_HERRAMIENTA = {
    TOOL_SELECT: "Selección",
    TOOL_TRACK_FWD: "Selección de pista hacia adelante",
    TOOL_RIPPLE: "Edición de rizo",
    TOOL_ROLL: "Edición rodante",
    TOOL_STRETCH: "Ajuste de velocidad",
    TOOL_RAZOR: "Cuchilla",
    TOOL_SLIP: "Desplazar (slip)",
    TOOL_SLIDE: "Deslizar (slide)",
    TOOL_HAND: "Mano",
    TOOL_ZOOM: "Zoom",
}


class MainWindow(TracksMixin, PremiereEditMixin, TransitionsMixin, MaskPenMixin, QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.project = Project()
        self.sequence = self.project.active
        self._org_last = None          # las carpetas en el último paso; ver `_org_delta`
        self.history = self._new_history()
        self.history.reset(self.sequence)
        self._histories: dict[str, History] = {}    # uno por secuencia
        # Las secuencias que nacen de una edición —Anidar, Multicámara— y las
        # que se apartaron porque se deshizo esa edición. Ver `_restore`.
        self._made_sequences: set[str] = set()
        self._set_aside: dict[str, Sequence] = {}

        # Un decodificador por clip. Compartirlo por archivo hacía que una
        # transición entre dos mitades del mismo video saltara adelante y
        # atrás en cada cuadro, y la reproducción se caía a segundos por
        # cuadro.
        self._sources = SourcePool()        # solo para exportar, en orden

        # El preview decodifica en su propio hilo. Ver `media/frameserver.py`.
        self._frame_signal = _FrameSignal()
        self._frame_signal.ready.connect(self._frames_ready)
        self.frames = FrameServer(on_ready=self._frame_signal.ready.emit,
                                  nested=self._nested_frame_job)
        # Cada edición sube este número: es lo que invalida los cuadros de
        # las secuencias anidadas cuando cambia la hija.
        self._edit_serial = 0
        self._snapshot_memo = None
        self._nested_workers: dict = {}     # solo lo toca el hilo del decodificador
        self.cache_worker = render_cache.RenderCacheWorker(self)
        self.use_render_cache = True
        self._zones: list = []
        self._zones_serial = -1
        self._ready_scheduled = False
        self._images: dict[Path, QImage] = {}
        self._clipboard: list[dict] = []
        self._title: Title | None = None
        self._path: Path | None = None
        self.lock_holder = None             # quién más tiene abierto el proyecto
        self.last_merge_conflicts: list[str] = []
        self._unsaved = False
        self._unsaved_changes = 0           # sube con cada cambio, ver `_dirty`
        self._dirty = False
        # «Salir al terminar»: cerrar solo cuando acabe la cola, y en qué punto
        # de los cambios se contestó ya «¿Guardar?». Ver `closeEvent`.
        self._quit_after_render = False
        self._quit_answered_at = -1

        # Atajos de una sola tecla (Espacio, C, L, Supr…). Hay que apagarlos
        # mientras se escribe: si no, teclear un subtítulo activa la navaja,
        # el bucle y borra el clip seleccionado, y las letras ni siquiera
        # llegan al cuadro de texto porque el atajo se las come antes.
        self._plain_actions: list[QAction] = []
        self._nav_actions: list[QAction] = []
        self._actions: dict[str, QAction] = {}      # clave del mapa -> acción
        self.shortcuts, self.shortcut_problems = load_shortcuts()

        self._playing = False
        self._speed = 1.0
        self._direction = 1     # J/K/L: 1 hacia adelante, -1 hacia atrás
        self._loop = False
        self._fullscreen = False

        self.resize(1440, 820)

        # El sonido manda cuando está activo: no se puede acelerar ni saltar
        # sin que se oiga, así que la imagen lo sigue a él. Se crea antes que
        # los widgets porque `_connect` ya lo necesita.
        self.audio = AudioPlayer(self)
        self._audio_on = False

        self.preview = PreviewWidget()
        self.preview.set_canvas(self.sequence.width, self.sequence.height)
        self.preview.set_grab_hook(self._settle_preview)
        self.preview.set_empty_check(self._proyecto_vacio)
        self.timeline = TimelineWidget(self.sequence)
        self.transport = TransportBar()
        # Un solo panel con pestañas. Los nombres de siempre apuntan a cada
        # página, así que el resto del código no se entera del cambio.
        self.panel = PropertiesPanel()
        self.color_panel = self.panel.color
        self.text_panel = self.panel.text
        self.image_panel = self.panel.image
        self.clip_panel = self.panel.clip
        self.transform_panel = self.panel.transform
        self.mask_panel = self.panel.mask
        self.effects_panel = self.panel.effects
        self.image_panel.cover_scale = self._cover_scale
        self.audio_panel = self.panel.audio

        # Lo importado, a la izquierda como en Premiere; la cola de render
        # se asoma sola cuando hay algo exportándose.
        self.media_bin = MediaBin()
        self.render_queue = RenderQueue(self)
        self.queue_panel = RenderQueuePanel(self.render_queue)
        self.keyframe_editor = KeyframeEditor()
        self.scopes = ScopesDock()
        self.text_panel_dock = TextDock(self)      # Transcripción y Subtítulos
        # Audio como en Premiere: mezclador de pistas y Audio esencial.
        self.mixer_panel = MixerPanel()
        self.essential_panel = EssentialSoundDock()
        self.effect_controls = EffectControlsDock()     # Controles de efectos (Premiere)
        self._init_transitions()

        # Proxies: interruptor global, recordado entre sesiones.
        self.proxies = ProxyManager(self)
        from vortex_studio.media.stabilize import STABILIZER, load_or_analyze
        from vortex_studio.ui.analysis import BackgroundAnalyzer
        self.stabilizer = BackgroundAnalyzer(load_or_analyze, STABILIZER.has_analysis, self)
        self._proxy_paths: dict[Path, Path] = {}
        self.use_proxies = bool(load_settings().get("proxies", False))

        # Resolución de reproducción y de pausa (divisores; ver `ui/resolucion.py`).
        self._res_play, self._res_pause = load_scales()
        self._res_override: int | None = None   # exportar un cuadro fuerza la completa
        self._build_layout()
        self.media_bin.set_organizer(self.project.organizer)
        # Espacios de trabajo: la barra va en el centro de la barra de arriba.
        self.workspaces = Workspaces(self)
        self.top_bar.add_strip(self.workspaces.bar)     # segunda fila, centrada, como en Premiere
        self._build_menu()
        self._connect()
        self._init_mask_pen()
        # El modo Diseño (gráficos animados): su menú, el panel «Gráficos esenciales»
        # y el enlace con la ventana de Diseño. Todo vive en `ui/design/host.py`.
        from vortex_studio.ui.design.host import DesignBridge

        self.design = DesignBridge(self)
        # Los espacios de trabajo encuentran los paneles por su nombre en la ventana.
        self.graphics_panel = self.design.panel
        self._update_title()
        self._update_status()
        self._announce_shortcut_problems()

        # Reproducción guiada por reloj real, no por conteo de ticks.
        # `_origin` es el punto de la secuencia donde se dio play y `_elapsed`
        # cuánto ha pasado desde entonces: la posición se calcula, no se
        # acumula. Así, si un cuadro tarda de más, se salta en vez de irse
        # quedando atrás — que es lo que desfasa a un reproductor.
        # Los paneles disparan un cambio por cada tecla y por cada pixel que
        # se mueve un deslizador. Agruparlos en una sola entrada del historial
        # es lo que hace que Ctrl+Z deshaga "escribir el subtítulo" y no la
        # última letra.
        self._pending: str | None = None
        self._commit_timer = QTimer(self)
        self._commit_timer.setSingleShot(True)
        self._commit_timer.setInterval(700)
        self._commit_timer.timeout.connect(self._flush)

        # Autoguardado. Ver `model/autosave.py`: la copia va a la carpeta de
        # datos del sistema, nunca encima del proyecto del usuario.
        self._session = uuid.uuid4().hex[:8]
        self._autosave_path: Path | None = None
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(AUTOSAVE_SECONDS * 1000)
        self._autosave_timer.timeout.connect(self.autosave)
        self._autosave_timer.start()

        self._elapsed = QElapsedTimer()
        self._origin = 0.0
        self._clock = QTimer(self)
        self._clock.setTimerType(Qt.PreciseTimer)
        self._clock.timeout.connect(self._tick)

        if not HAS_PYAV:
            self.preview.set_message(
                "PyAV no está instalado — la app corre, pero sin imagen.\n"
                "pip install -r requirements.txt"
            )

    # --- armado -----------------------------------------------------------

    def menuBar(self):
        """La barra de menús vive dentro de la barra superior.

        `QMainWindow.menuBar()` crearía una barra nueva encima de la nuestra
        en cuanto alguien la pidiera; así todos reciben la de la barra superior.
        """
        return self.top_bar.menu

    def _build_layout(self) -> None:
        # Diseño de la beta: fondo casi negro y cada zona en su tarjeta.
        self.setStyleSheet(theme.WINDOW_STYLE)
        self.setContentsMargins(8, 0, 8, 0)
        self.top_bar = TopBar()
        self.top_bar.export_button.clicked.connect(self.export_video)
        self.setMenuWidget(self.top_bar)
        self.statusBar().setSizeGripEnabled(False)

        monitor = Card(padding=(14, 14, 14, 6))
        self._top = monitor
        self._top_layout = monitor.body
        self._top_layout.addWidget(self.preview, 1)
        self._top_layout.addWidget(self.transport)

        self.timeline_tools = TimelineTools()
        self.timeline_tools.tool_chosen.connect(self.set_tool)
        self.timeline_tools.split_requested.connect(self.cut_at_playhead)
        self.timeline_tools.snap_toggled.connect(self._set_snapping)
        self.timeline_tools.link_toggled.connect(self._set_linked_selection)
        self.timeline_tools.zoom_in.connect(self.timeline.zoom_in)
        self.timeline_tools.zoom_out.connect(self.timeline.zoom_out)
        self.timeline_tools.zoom_fit.connect(self._fit_zoom)
        self.timeline_scroll = TimelineScrollBar(self.timeline)
        barra = QHBoxLayout()
        barra.setContentsMargins(HEADER_WIDTH, 2, 0, 0)
        barra.addWidget(self.timeline_scroll)
        self.meter = AudioMeter()
        fila = QHBoxLayout()
        fila.setContentsMargins(0, 0, 0, 0)
        fila.setSpacing(8)
        fila.addWidget(self.timeline, 1)
        fila.addWidget(self.meter)
        barra.addSpacing(self.meter.width() + 8)
        linea = Card(padding=(12, 10, 12, 8))
        linea.body.addWidget(self.timeline_tools)
        linea.body.addLayout(fila, 1)
        linea.body.addLayout(barra)
        self._timeline_card = linea

        # El monitor de origen va a la izquierda del de programa, como en
        # Premiere. Arranca escondido: aparece al abrir algo en él.
        self.source_monitor = SourceMonitor(self._media_info, AudioPlayer(self))
        self.source_monitor.insert_requested.connect(self.insert_from_source)
        self.source_monitor.overwrite_requested.connect(self.overwrite_from_source)
        self.source_monitor.hide()
        self._monitors = QSplitter(Qt.Horizontal)
        self._monitors.setHandleWidth(8)
        self._monitors.addWidget(self.source_monitor)
        self._monitors.addWidget(monitor)
        self._monitors.setStretchFactor(0, 1)
        self._monitors.setStretchFactor(1, 1)
        self._monitors.setChildrenCollapsible(False)

        splitter = QSplitter(Qt.Vertical)
        splitter.setHandleWidth(8)
        splitter.addWidget(self._monitors)
        splitter.addWidget(linea)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setChildrenCollapsible(False)
        self.setCentralWidget(splitter)

        for dock in (self.queue_panel, self.keyframe_editor, self.scopes, self.text_panel_dock,
                     self.effect_controls):
            style_dock(dock, show_title=True)

        self.addDockWidget(Qt.RightDockWidgetArea, self.panel)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.media_bin)
        self.addDockWidget(Qt.RightDockWidgetArea, self.queue_panel)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.keyframe_editor)
        self.keyframe_editor.hide()
        self.addDockWidget(Qt.RightDockWidgetArea, self.scopes)
        self.scopes.hide()
        self.addDockWidget(Qt.RightDockWidgetArea, self.text_panel_dock)
        self.text_panel_dock.hide()
        self.addDockWidget(Qt.BottomDockWidgetArea, self.mixer_panel)
        self.mixer_panel.hide()
        self.addDockWidget(Qt.RightDockWidgetArea, self.essential_panel)
        self.essential_panel.hide()
        self.addDockWidget(Qt.BottomDockWidgetArea, self.effect_controls)
        self.effect_controls.hide()
        self.mixer_panel.visibilityChanged.connect(
            lambda visible: visible and self.mixer_panel.set_sequence(self.sequence))
        self.scopes.visibilityChanged.connect(
            lambda visible: visible and self.scopes.submit(self.scope_image()))
        self.queue_panel.hide()
        self._dock_transitions()
        self.resizeDocks([self.panel, self.media_bin], [330, 250], Qt.Horizontal)

    def _set_snapping(self, on: bool) -> None:
        self.timeline.snapping = on
        self.statusBar().showMessage("Imán encendido." if on else
                                     "Imán apagado: los clips no se pegan.", 3000)

    def _set_linked_selection(self, on: bool) -> None:
        self.timeline.linked_selection = on
        self.timeline.update()
        self.statusBar().showMessage(
            "Enlace encendido: video y audio se seleccionan juntos." if on else
            "Enlace apagado: cada lado se selecciona solo.", 3000)

    def _build_menu(self) -> None:
        # Cada atajo se pide por su clave, no por su tecla: la tecla sale del
        # mapa de atajos (`ui/shortcuts.py`), que el usuario puede cambiar.
        archivo = self.menuBar().addMenu("&Archivo")
        self._action(archivo, "&Nuevo proyecto", "archivo.nuevo", self.new_project)
        self._action(archivo, "&Abrir proyecto…", "archivo.abrir", self.open_project)
        archivo.addSeparator()
        self._action(archivo, "&Guardar", "archivo.guardar", self.save)
        self._action(archivo, "Guardar &como…", "archivo.guardar_como", self.save_as)
        archivo.addSeparator()
        self._action(archivo, "&Importar…", "archivo.importar", self.import_media)
        self._action(archivo, "Nueva &carpeta en Proyecto", "archivo.nueva_carpeta",
                     lambda: self._new_bin_folder())
        self._action(archivo, "Importar al &panel de medios…", None,
                     lambda: self.import_to_bin())
        self._action(archivo, "Exportar &video…", "archivo.exportar_video", self.export_video)
        self._action(archivo, "Exportar &cuadro…", "archivo.exportar_cuadro", self.export_frame)
        self._action(archivo, "Exportar por &marcadores…", None, self.export_by_markers)
        archivo.addSeparator()
        self._action(archivo, "Importar &subtítulos (SRT, VTT)…", None,
                     lambda: self.import_subtitles())
        self._action(archivo, "Exportar s&ubtítulos…", None, lambda: self.export_subtitles())
        self._action(archivo, "Exportar &edición (EDL, XML, AAF)…", None,
                     lambda: self.export_edit())
        archivo.addSeparator()
        self._action(archivo, "Guardar &versión…", None, lambda: self.save_version())
        self._versions_menu = archivo.addMenu("Versiones &guardadas")
        self._versions_menu.aboutToShow.connect(self._fill_versions_menu)
        self._action(archivo, "&Fusionar con otra copia…", None, lambda: self.merge_with())
        archivo.addSeparator()
        self._action(archivo, "&Salir", "archivo.salir", self.close)

        editar = self.menuBar().addMenu("&Editar")
        self._undo_action = self._action(editar, "&Deshacer", "editar.deshacer", self.undo)
        self._redo_action = self._action(editar, "&Rehacer", "editar.rehacer", self.redo)
        editar.addSeparator()
        self._action(editar, "Agregar &edición (cortar en el playhead)", "editar.cortar",
                     self.cut_at_playhead)
        self._action(editar, "Agregar edición a &todas las pistas", "editar.dividir",
                     self.cut_all_tracks)
        self._action(editar, "&Duplicar", "editar.duplicar", self.duplicate_selected)
        self._action(editar, "&Eliminar", "editar.eliminar", self.delete_selected)
        self._action(editar, "Eliminar y &cerrar hueco", "editar.eliminar_hueco",
                     self.ripple_delete)
        editar.addSeparator()
        self._action(editar, "C&opiar", "editar.copiar", self.copy_selected)
        self._action(editar, "Cortar al &portapapeles", "editar.cortar_copia",
                     self.cut_to_clipboard)
        self._action(editar, "&Pegar", "editar.pegar", self.paste)
        self._action(editar, "Pegar a&tributos…", "editar.pegar_atributos",
                     self.paste_attributes)
        editar.addSeparator()
        self._action(editar, "En&lazar o desenlazar", "editar.enlazar", self.toggle_link)
        self._action(editar, "Seleccionar t&odo", "editar.seleccionar_todo", self.select_all)
        self._action(editar, "Anular la selección", "editar.deseleccionar", self.deselect_all)
        editar.addSeparator()
        # Las ediciones de Premiere que mueven lo demás. Ver `model/trims.py`.
        premiere = editar.addMenu("Edición &Premiere")
        self._action(premiere, "Recortar con rizo el corte anterior hasta el playhead",
                     "editar.recortar_previo", lambda: self.ripple_to_playhead("previo"))
        self._action(premiere, "Recortar con rizo el corte siguiente hasta el playhead",
                     "editar.recortar_siguiente", lambda: self.ripple_to_playhead("siguiente"))
        self._action(premiere, "Extender la edición hasta el playhead", "editar.extender",
                     self.extend_edit)
        premiere.addSeparator()
        self._action(premiere, "Insertar desde el monitor de origen", "editar.insertar",
                     self.insert_from_source)
        self._action(premiere, "Sobrescribir desde el monitor de origen", "editar.sobrescribir",
                     self.overwrite_from_source)
        self._action(premiere, "Pegar e insertar", "editar.pegar_insertar", self.paste_insert)
        premiere.addSeparator()
        self._action(premiere, "Elevar (deja el hueco)", "editar.elevar", self.lift)
        self._action(premiere, "Extraer (cierra el hueco)", "editar.extraer", self.extract)
        premiere.addSeparator()
        self._action(premiere, "Coincidir fotograma", "editar.coincidir", self.match_frame)
        self._action(premiere, "Coincidir fotograma inverso", "editar.coincidir_inverso",
                     self.reverse_match_frame)
        premiere.addSeparator()
        self._action(premiere, "Mover el clip un cuadro a la izquierda", "editar.empujar_atras",
                     lambda: self.nudge(-1))
        self._action(premiere, "Mover el clip un cuadro a la derecha", "editar.empujar_adelante",
                     lambda: self.nudge(1))
        editar.addSeparator()

        herramientas = QActionGroup(self)
        self._tool_actions = {}
        for label, clave, tool in (
                ("Selección", "herramienta.seleccion", TOOL_SELECT),
                ("Selección de pista hacia adelante", "herramienta.adelante", TOOL_TRACK_FWD),
                ("Edición de rizo (ripple)", "herramienta.ripple", TOOL_RIPPLE),
                ("Edición rodante (rolling)", "herramienta.rolling", TOOL_ROLL),
                ("Ajuste de velocidad", "herramienta.velocidad", TOOL_STRETCH),
                ("Cuchilla", "herramienta.navaja", TOOL_RAZOR),
                ("Desplazar (slip)", "herramienta.slip", TOOL_SLIP),
                ("Deslizar (slide)", "herramienta.slide", TOOL_SLIDE),
                ("Mano", "herramienta.mano", TOOL_HAND),
                ("Zoom", "herramienta.zoom", TOOL_ZOOM)):
            action = self._action(editar, f"Herramienta: {label}", clave,
                                  lambda _=False, t=tool: self.set_tool(t))
            action.setCheckable(True)
            action.setChecked(tool == TOOL_SELECT)
            herramientas.addAction(action)
            self._tool_actions[tool] = action
        editar.addSeparator()
        self._action(editar, "Deslizar contenido un cuadro &atrás", "editar.slip_atras",
                     lambda: self.slip_selected(-1))
        self._action(editar, "Deslizar contenido un cuadro a&delante", "editar.slip_adelante",
                     lambda: self.slip_selected(1))
        editar.addSeparator()
        self._action(editar, "Atajos de &teclado…", "editar.atajos", self.open_shortcuts)

        # Nada de atajos con Ctrl+Alt: en Windows, con teclado latinoamericano,
        # AltGr manda Ctrl+Alt, así que escribir @ o \ los dispararía. El mapa
        # de atajos lo valida; ver `ui/shortcuts.py`.
        clip_menu = self.menuBar().addMenu("&Clip")
        self._action(clip_menu, "&Fundir entrada y salida", "clip.fundir",
                     lambda: self.set_fade(entrada=1.0, salida=1.0))
        self._action(clip_menu, "Fundido de &entrada (1 s)", None,
                     lambda: self.set_fade(entrada=1.0))
        self._action(clip_menu, "Fundido de &salida (1 s)", None,
                     lambda: self.set_fade(salida=1.0))
        self._action(clip_menu, "&Quitar fundidos", None,
                     lambda: self.set_fade(entrada=0.0, salida=0.0))
        clip_menu.addSeparator()
        for etiqueta, valor in (("Cámara lenta 0.25×", 0.25), ("Cámara lenta 0.5×", 0.5),
                                ("Velocidad normal", 1.0),
                                ("Cámara rápida 2×", 2.0), ("Cámara rápida 4×", 4.0)):
            self._action(clip_menu, etiqueta, None,
                         lambda _=False, v=valor: self.set_clip_speed(v))
        sonido = clip_menu.addMenu("&Audio a otra velocidad")
        for modo in AUDIO_MODES:
            self._action(sonido, modo, None, lambda _=False, m=modo: self.set_audio_mode(m))
        intermedios = clip_menu.addMenu("Cuadros &intermedios en cámara lenta")
        for modo in SAMPLINGS:
            self._action(intermedios, modo, None,
                         lambda _=False, m=modo: self.set_interpolation(m))
        remapeo = clip_menu.addMenu("&Remapeo de tiempo")
        for etiqueta, valor in (("Desde aquí a 0.25×", 0.25), ("Desde aquí a 0.5×", 0.5),
                                ("Desde aquí a velocidad normal", 1.0),
                                ("Desde aquí a 2×", 2.0), ("Desde aquí a 4×", 4.0),
                                ("Reversa desde aquí", -1.0), ("Congelar desde aquí", 0.0)):
            self._action(remapeo, etiqueta, None,
                         lambda _=False, v=valor: self.remap_speed_from_playhead(v))
        remapeo.addSeparator()
        self._action(remapeo, "Quitar remapeo", None, self.remove_time_remap)
        clip_menu.addSeparator()
        analisis = clip_menu.addMenu("&Detectar y seguir")
        self._action(analisis, "Que la &máscara siga al objeto", None,
                     lambda: self.track_with_mask("mascara"))
        self._action(analisis, "Que el &texto siga al objeto (de la máscara)", None,
                     lambda: self.track_with_mask("texto"))
        analisis.addSeparator()
        self._action(analisis, "&Quitar silencios del clip", None, lambda: self.remove_silences())
        self._action(analisis, "&Voz a texto (panel Texto)…", None,
                     lambda: (self.text_panel_dock.show(), self.text_panel_dock.transcribe()))
        analisis.addSeparator()
        self._action(analisis, "Dividir en cada &escena", None,
                     lambda: self.detect_scenes(split=True))
        self._action(analisis, "Poner un marcador en cada escena", None,
                     lambda: self.detect_scenes(split=False))
        clip_menu.addSeparator()
        self._action(clip_menu, "&Transición de video por defecto", "clip.transicion",
                     lambda: self.default_transition("video"))
        self._action(clip_menu, "Transición de audio por defecto", "clip.transicion_audio",
                     lambda: self.default_transition("audio"))
        self._action(clip_menu, "Transiciones por defecto (video y audio)", "clip.transiciones",
                     lambda: self.default_transition("ambas"))
        self._action(clip_menu, "Transición cruzada (1 s)", None,
                     lambda: self.set_dissolve(1.0, CROSS))
        self._action(clip_menu, "Fundido a &negro (1 s)", "clip.fundido_negro",
                     lambda: self.set_dissolve(1.0, DIP_BLACK))
        self._action(clip_menu, "Fundido a &blanco (1 s)", None,
                     lambda: self.set_dissolve(1.0, DIP_WHITE))
        self._action(clip_menu, "Quitar &transición", None, lambda: self.set_dissolve(0.0))
        clip_menu.addSeparator()
        self._action(clip_menu, "&Congelar cuadro", "clip.congelar", self.freeze_frame)
        self._action(clip_menu, "&Velocidad/duración…", "clip.velocidad",
                     self.speed_duration_dialog)
        self._action(clip_menu, "&Ganancia de audio…", "clip.ganancia", self.audio_gain)
        clip_menu.addSeparator()
        self._action(clip_menu, "Poner &keyframe de todo", "clip.keyframe",
                     self.key_all_transform)
        self._action(clip_menu, "Quitar a&nimación", None, self.clear_transform_keys)
        self._action(clip_menu, "&Editor de keyframes", "clip.keyframes",
                     lambda: self.open_keyframe_editor())

        capa = self.menuBar().addMenu("Ca&pa")
        fusion = capa.addMenu("Modo de &fusión")
        for nombre in BLENDS:
            self._action(fusion, nombre, None,
                         lambda _=False, n=nombre: self.set_blend(n))
        mascara = capa.addMenu("&Máscara")
        for nombre in SHAPES:
            etiqueta = "Quitar máscara" if nombre == "Ninguna" else nombre
            self._action(mascara, etiqueta, None,
                         lambda _=False, n=nombre: self.set_mask_shape(n))
        mascara.addSeparator()
        self._pen_action = self._action(mascara, "&Pluma (máscara libre)", "herramienta.pluma",
                                        lambda: self.set_pen_tool())
        self._pen_action.setCheckable(True)
        self._action(mascara, "&Invertir la máscara", None, self.invert_mask)
        encuadre = capa.addMenu("&Encuadre")
        for modo in FIT_MODES:
            self._action(encuadre, modo, None, lambda _=False, m=modo: self.set_fit(m))
        capa.addSeparator()
        self._action(capa, "&Cuadro dentro de cuadro", "capa.pip", self.picture_in_picture)
        self._action(capa, "&Llenar el cuadro", None, self.fill_frame)

        insertar = self.menuBar().addMenu("&Insertar")
        self._action(insertar, "&Texto", "insertar.texto", self.add_title)
        self._action(insertar, "&Subtítulo aquí", "insertar.subtitulo",
                     lambda: self.add_title(anchor="Subtítulo"))
        self._action(insertar, "&Imagen…", "insertar.imagen", self.import_image)
        self._action(insertar, "Capa de &ajuste", None, lambda: self.add_adjustment_layer())

        reproducir = self.menuBar().addMenu("&Reproducción")
        self._action(reproducir, "Reproducir / detener", "reproducir.play", self.toggle_play)
        reproducir.addSeparator()
        # J/K/L de Premiere. Ver `PremiereEditMixin.shuttle`.
        self._action(reproducir, "Hacia atrás (J, otra vez: más rápido)", "reproducir.lento",
                     lambda: self.shuttle(-1))
        self._action(reproducir, "Detener (K)", "reproducir.normal", self.shuttle_stop)
        self._action(reproducir, "Hacia adelante (L, otra vez: más rápido)", "reproducir.rapido",
                     lambda: self.shuttle(1))
        self._action(reproducir, "Hacia atrás en cámara lenta", "reproducir.lento_atras",
                     lambda: self.shuttle_slow(-1))
        self._action(reproducir, "Hacia adelante en cámara lenta", "reproducir.lento_adelante",
                     lambda: self.shuttle_slow(1))
        self._action(reproducir, "De la entrada a la salida", "reproducir.entrada_salida",
                     self.play_in_to_out)
        reproducir.addSeparator()
        self._loop_action = self._action(reproducir, "Repetir", "reproducir.repetir",
                                         self.toggle_loop)
        self._loop_action.setCheckable(True)
        reproducir.addSeparator()

        # Las flechas, Inicio y Fin eran teclas escritas dentro de
        # `keyPressEvent`, fuera de cualquier mapa. Como acciones se pueden
        # cambiar, aparecen en el menú, y se apagan solas al escribir.
        navegar = reproducir.addMenu("&Navegar")
        for texto, clave, slot in (
            ("Cuadro anterior", "navegar.cuadro_atras", lambda: self.step_frames(-1)),
            ("Cuadro siguiente", "navegar.cuadro_adelante", lambda: self.step_frames(1)),
            ("Cinco cuadros atrás", "navegar.cinco_atras", lambda: self.step_frames(-5)),
            ("Cinco cuadros adelante", "navegar.cinco_adelante", lambda: self.step_frames(5)),
            ("Un segundo atrás", "navegar.segundo_atras", lambda: self._skip(-1.0)),
            ("Un segundo adelante", "navegar.segundo_adelante", lambda: self._skip(1.0)),
            ("Diez segundos atrás", "navegar.diez_atras", lambda: self._skip(-10.0)),
            ("Diez segundos adelante", "navegar.diez_adelante", lambda: self._skip(10.0)),
            ("Ir al corte anterior", "navegar.corte_anterior", lambda: self.go_to_edit(-1)),
            ("Ir al corte siguiente", "navegar.corte_siguiente", lambda: self.go_to_edit(1)),
            ("Ir al corte anterior (todas las pistas)", "navegar.corte_anterior_todas",
             lambda: self.go_to_edit(-1, all_tracks=True)),
            ("Ir al corte siguiente (todas las pistas)", "navegar.corte_siguiente_todas",
             lambda: self.go_to_edit(1, all_tracks=True)),
            ("Ir al inicio", "navegar.inicio", lambda: self._scrubbed(0.0)),
            ("Ir al final", "navegar.final", lambda: self._scrubbed(self.sequence.duration)),
        ):
            self._action(navegar, texto, clave, slot)

        marcar = self.menuBar().addMenu("&Marcar")
        self._action(marcar, "Marcar &entrada", "marcar.entrada", self.mark_in)
        self._action(marcar, "Marcar &salida", "marcar.salida", self.mark_out)
        self._action(marcar, "Marcar el c&lip", "marcar.clip", self.mark_clip)
        self._action(marcar, "Marcar la selec&ción", "marcar.seleccion", self.mark_selection)
        self._action(marcar, "Quitar la entrada", "marcar.quitar_entrada", self.clear_in)
        self._action(marcar, "Quitar la salida", "marcar.quitar_salida", self.clear_out)
        self._action(marcar, "&Quitar marcas", "marcar.quitar", self.clear_marks)
        marcar.addSeparator()
        self._action(marcar, "Poner &marcador", "marcar.marcador", self.add_marker)
        self._action(marcar, "&Editar marcador…", "marcar.marcador_nombre",
                     self.add_named_marker)
        self._action(marcar, "Marcador en el &clip", "marcar.marcador_clip",
                     self.add_marker_to_clip)
        self._action(marcar, "Marcador &siguiente", "marcar.siguiente", self.next_marker)
        self._action(marcar, "Marcador &anterior", "marcar.anterior", self.previous_marker)
        self._action(marcar, "&Borrar marcadores", "marcar.borrar", self.clear_markers)
        marcar.addSeparator()
        self._action(marcar, "Ir a la entrada", "marcar.ir_entrada",
                     lambda: self._scrubbed(self.timeline.mark_in or 0.0))
        self._action(marcar, "Ir a la salida", "marcar.ir_salida",
                     lambda: self._scrubbed(self.timeline.mark_out or self.sequence.duration))

        formato = self.menuBar().addMenu("&Secuencia")
        for etiqueta, ancho, alto in (
            ("Horizontal 16:9  ·  1920 × 1080", 1920, 1080),
            ("Vertical 9:16  ·  1080 × 1920", 1080, 1920),
            ("Cuadrado 1:1  ·  1080 × 1080", 1080, 1080),
            ("Vertical 4:5  ·  1080 × 1350", 1080, 1350),
            ("Cine 21:9  ·  2560 × 1080", 2560, 1080),
        ):
            self._action(formato, etiqueta, None,
                         lambda _=False, a=ancho, b=alto: self.set_format(a, b))
        formato.addSeparator()
        self._action(formato, "Ajustar al primer clip", None, self.format_from_clip)
        self._action(formato, "Rellenar el cuadro con todos los clips", None,
                     lambda: self.reframe_all(FILL))
        formato.addSeparator()
        self._action(formato, "&Renderizar zona (entre marcas o todo)", "reproducir.renderizar",
                     lambda: self.render_zones())
        self._action(formato, "&Borrar la caché de render", None, self.clear_render_cache)
        formato.addSeparator()
        self._action(formato, "&Nueva secuencia", None, lambda: self.new_sequence())
        self._action(formato, "&Anidar la selección", "editar.anidar", lambda: self.nest_selection())
        self._switch_menu = formato.addMenu("&Cambiar a")
        self._switch_menu.aboutToShow.connect(self._fill_switch_menu)
        self._insert_menu = formato.addMenu("&Insertar secuencia")
        self._insert_menu.aboutToShow.connect(self._fill_insert_menu)
        formato.addSeparator()
        self._action(formato, "Crear &multicámara (sincronizar por audio)…", None,
                     lambda: self.create_multicam(method="audio"))
        self._action(formato, "Crear multicámara (por código de &tiempo)…", None,
                     lambda: self.create_multicam(method="timecode"))
        camaras = formato.addMenu("Cortar a &cámara")
        for indice in range(4):
            self._action(camaras, f"Cámara {indice + 1}", f"multicam.camara_{indice + 1}",
                         lambda _=False, i=indice: self.switch_angle(i))

        ventana = self.menuBar().addMenu("Ven&tana")
        self.workspaces.build_menu(ventana)

        ver = self.menuBar().addMenu("&Ver")
        self._action(ver, "Pantalla &completa", "ver.pantalla_completa", self.toggle_fullscreen)
        self._snap_action = self._action(ver, "A&justar (imán)", "ver.iman", self.toggle_snapping)
        self._action(ver, "&Ajustar timeline", "ver.ajustar", self._fit_zoom)
        self._action(ver, "A&cercar el timeline", "ver.acercar", self.timeline.zoom_in)
        self._action(ver, "A&lejar el timeline", "ver.alejar", self.timeline.zoom_out)
        self._build_track_menu_items(ver)
        ver.addSeparator()
        self._proxy_action = self._action(ver, "Usar &proxies (540p)", None,
                                          lambda on: self.set_use_proxies(on))
        self._proxy_action.setCheckable(True)
        self._proxy_action.setChecked(self.use_proxies)
        self._action(ver, "&Crear proxies de los videos", None, lambda: self.create_proxies())
        ver.addSeparator()
        self._action(ver, "Monitor de &origen", None, self.toggle_source_monitor)
        ver.addAction(self.panel.toggleViewAction())
        ver.addAction(self.media_bin.toggleViewAction())
        ver.addAction(self.effects_dock.toggleViewAction())
        ver.addAction(self.queue_panel.toggleViewAction())
        ver.addAction(self.keyframe_editor.toggleViewAction())
        ver.addAction(self.scopes.toggleViewAction())
        ver.addAction(self.text_panel_dock.toggleViewAction())
        ver.addAction(self.mixer_panel.toggleViewAction())
        ver.addAction(self.essential_panel.toggleViewAction())
        ver.addAction(self.effect_controls.toggleViewAction())

        self._classify_actions()
        self._update_history_actions()
        QApplication.instance().focusChanged.connect(self._focus_changed)

    def toggle_source_monitor(self, mostrar=None) -> None:
        """Ver → Monitor de origen: el panel a la izquierda del programa.

        Desde el menú llega `checked` (False, la acción no es marcable): eso
        no es «ocultar», es «cambiar». Solo `open_in_source` pide mostrar.
        """
        if mostrar is not True:
            mostrar = not self.source_monitor.isVisible()
        self.source_monitor.setVisible(mostrar)
        if not mostrar:
            self.source_monitor.pause()
            self.source_monitor.set_active(False)
        else:
            ancho = max(self._monitors.width(), 2)
            self._monitors.setSizes([ancho // 2, ancho - ancho // 2])

    def _action(self, menu, text: str, shortcut, slot) -> QAction:
        """Crea una acción del menú. `shortcut` es la clave del mapa de atajos.

        Una tecla escrita directo aquí truena a propósito: si se pudiera, el
        atajo nuevo no aparecería en el editor de atajos ni se podría
        cambiar, que es justo lo que se quitó.
        """
        action = QAction(text, self)
        if shortcut:
            if shortcut not in DEFAULTS:
                raise KeyError(f"«{shortcut}» no está en el mapa de atajos (ui/shortcuts.py)")
            action.setData(shortcut)
            action.setShortcut(QKeySequence(self.shortcuts.get(shortcut, ""),
                                            QKeySequence.PortableText))
            self._actions[shortcut] = action
        action.triggered.connect(slot)
        # Los atajos deben responder aunque el foco esté en el timeline.
        action.setShortcutContext(Qt.ApplicationShortcut)
        menu.addAction(action)
        return action

    def _classify_actions(self) -> None:
        """Qué atajos se apagan al escribir, y cuáles solo en un deslizador."""
        self._plain_actions = [a for a in self._actions.values() if _is_plain_key(a.shortcut())]
        self._nav_actions = [a for a in self._plain_actions if _is_nav_key(a.shortcut())]
        exportar = self._actions.get("archivo.exportar_video")
        if exportar is not None:
            tecla = exportar.shortcut().toString(QKeySequence.NativeText)
            self.top_bar.export_button.setToolTip(
                "Exportar medios" + (f"  ·  {tecla}" if tecla else ""))

    def _focus_changed(self, old, new) -> None:
        """Apaga los atajos que le robarían la tecla al widget con el foco.

        Escribiendo, se apagan todos los de tecla suelta y los de navegación.
        En un deslizador solo los de navegación: las flechas mueven el
        deslizador, pero `Espacio` tiene que seguir reproduciendo.
        """
        # El panel activo, como en Premiere: el clic en el monitor de origen
        # lo vuelve dueño de I, O, J, K, L; el clic en otro lado se lo quita.
        monitor = getattr(self, "source_monitor", None)
        if monitor is not None and new is not None:
            dentro = new is monitor or monitor.isAncestorOf(new)
            if dentro or not isinstance(new, TYPING_WIDGETS):
                monitor.set_active(dentro)
        typing = isinstance(new, TYPING_WIDGETS)
        slider = isinstance(new, QAbstractSlider)
        for action in self._plain_actions:
            action.setEnabled(not typing and not (slider and action in self._nav_actions))
        for clave in TEXT_KEYS:
            if clave in self._actions:
                self._actions[clave].setEnabled(not typing)

    def apply_shortcuts(self, mapping: dict[str, str]) -> None:
        """Cambia las teclas en vivo, sin reiniciar la ventana."""
        self.shortcuts = dict(mapping)
        for clave, action in self._actions.items():
            action.setShortcut(QKeySequence(mapping.get(clave, ""), QKeySequence.PortableText))
        self._classify_actions()
        self._focus_changed(None, QApplication.focusWidget())

    def open_shortcuts(self) -> None:
        dialogo = ShortcutsDialog(self, self.shortcuts)
        if dialogo.exec() == QDialog.Accepted:
            self.apply_shortcuts(dialogo.mapping)
            self.statusBar().showMessage("Atajos guardados.", 4000)

    def _announce_shortcut_problems(self) -> None:
        if self.shortcut_problems:
            primero = self.shortcut_problems[0]
            resto = len(self.shortcut_problems) - 1
            self.statusBar().showMessage(
                f"Atajos: {primero}" + (f"  (y {resto} más)" if resto else ""), 15000)

    def _connect(self) -> None:
        self.timeline.playhead_moved.connect(self._scrubbed)
        self.timeline.selection_changed.connect(self._selected)
        self.timeline.edit_finished.connect(self._commit)
        self.timeline.cut_requested.connect(self._cut)
        self.timeline.live_edit.connect(self._refresh)
        self.timeline.track_toggled.connect(self._track_toggled)
        self.timeline.marker_activated.connect(self.edit_marker)
        self.timeline.media_dropped.connect(self.place_media)
        self.timeline.transition_dropped.connect(self.drop_transition)
        self.timeline.clip_activated.connect(
            lambda item: self.open_nested(item) if isinstance(item, NestedClip)
            else self.design.edit_clip(item))       # un gráfico se abre en Diseño
        self.timeline.source_duration = self._source_duration

        self._connect_tracks()
        self.transport.play_pause.connect(self.toggle_play)
        self.transport.step.connect(self._step)
        self.transport.skip.connect(self._skip)
        self.transport.go_start.connect(lambda: self._scrubbed(0.0))
        self.transport.go_end.connect(lambda: self._scrubbed(self.sequence.duration))
        self.transport.loop_toggled.connect(self.set_loop)
        self.transport.speed_changed.connect(self.set_speed)
        self.res_bar = ResolutionBar(self._res_play, self._res_pause)
        self.res_bar.changed.connect(self.set_preview_resolution)
        self.transport.add_right_widget(self.res_bar)
        self.transport.volume_changed.connect(self.audio.set_volume)
        # El deslizador arranca en 80 antes de que haya a quién avisarle: sin
        # esto sonaba al 100 hasta moverlo.
        self.audio.set_volume(self.transport.volume())

        self.preview.fullscreen_toggled.connect(self.toggle_fullscreen)
        self.media_bin.import_requested.connect(lambda: self.import_to_bin())
        self.media_bin.insert_requested.connect(
            lambda path: self.place_media(path, at=self.timeline.playhead))
        self.media_bin.open_requested.connect(self.open_in_source)
        self.media_bin.organize_changed.connect(lambda etiqueta: self._commit(etiqueta))
        self.media_bin.title_requested.connect(lambda posicion: self.add_title(posicion))
        self.media_bin.subtitles_requested.connect(lambda: self.import_subtitles())
        self.render_queue.finished.connect(self._render_finished)
        self.keyframe_editor.changed.connect(self._keyframes_edited)
        self.keyframe_editor.committed.connect(self._keyframes_committed)
        self.effect_controls.changed.connect(self._keyframes_edited)
        self.effect_controls.committed.connect(self._keyframes_committed)
        self.effect_controls.seek_requested.connect(self._scrubbed)
        self.timeline.live_edit.connect(self._sync_effect_controls)
        self.timeline.edit_finished.connect(lambda _etiqueta: self._sync_effect_controls())
        self.proxies.ready.connect(self._proxy_ready)
        self.stabilizer.ready.connect(self._stabilize_ready)
        self.cache_worker.zone_ready.connect(lambda _firma: self._refresh_render_bar())
        self.cache_worker.finished.connect(self._cache_finished)
        self.cache_worker.failed.connect(
            lambda error: self.statusBar().showMessage(f"No se pudo renderizar: {error}", 8000))
        self.stabilizer.progress.connect(
            lambda path, avance: self.effects_panel.set_stabilize_status(
                f"Analizando {Path(path).name}: {avance * 100:.0f} %"))
        self.stabilizer.failed.connect(
            lambda path, error: self.effects_panel.set_stabilize_status(
                f"No se pudo analizar: {error}"))
        self.proxies.progress.connect(self._proxy_progress)
        self.proxies.failed.connect(
            lambda path, error: self.statusBar().showMessage(
                f"No se pudo crear el proxy de {Path(path).name}: {error}", 8000))
        self.color_panel.changed.connect(self._color_changed)
        self.color_panel.pick_requested.connect(self._start_color_pick)
        self.color_panel.auto_requested.connect(self._auto_color)
        self.preview.picked.connect(self._color_picked)
        self.image_panel.changed.connect(self._image_changed)
        self.clip_panel.changed.connect(lambda: self._schedule("Ajustar clip"))
        self.clip_panel.committed.connect(self._clip_committed)
        self.transform_panel.changed.connect(lambda: self._schedule("Transformar"))
        self.transform_panel.committed.connect(self._commit)
        self.mask_panel.changed.connect(lambda: self._schedule("Máscara"))
        self.effects_panel.changed.connect(lambda: self._schedule("Efectos"))
        self.effects_panel.committed.connect(self._effects_committed)
        self.audio_panel.changed.connect(lambda: self._schedule("Efectos de audio"))
        self.audio_panel.committed.connect(self._effects_committed)
        self.mixer_panel.live.connect(self._mixer_live)
        self.mixer_panel.committed.connect(self._commit)
        self.mixer_panel.flag_toggled.connect(self.set_track_flag)
        self.essential_panel.changed.connect(lambda: self._schedule("Audio esencial"))
        self.essential_panel.committed.connect(self._essential_committed)
        self.audio_panel.normalize_requested.connect(lambda meta: self.normalize_loudness(meta))
        self.mask_panel.committed.connect(self._commit)
        self.text_panel.changed.connect(self._text_changed)
        self.text_panel.add_requested.connect(self.add_title)
        self.text_panel.delete_requested.connect(self.delete_title)

    # --- proyecto ---------------------------------------------------------

    def new_project(self) -> None:
        if not self._confirm_discard():
            return
        versions.release(self._path, self._session)
        self.lock_holder = None
        self._clear_autosave()
        self._stop_background()
        self._close_sources()
        self.project = Project()
        self._made_sequences.clear()
        self._set_aside.clear()
        # Abrir otro proyecto es cambiar de idea: con «Salir al terminar» aún
        # puesto, la exportación de antes cerraba el que se acababa de abrir.
        self._quit_after_render = False
        self._path = None
        self._adopt(self.project.active, reset_history=True)
        self._dirty = False
        self._update_title()

    def open_project(self) -> None:
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Abrir proyecto", "", PROJECT_FILTER)
        if not path:
            return

        try:
            project = load_project(path)
        except Exception as error:
            QMessageBox.critical(self, "No se pudo abrir", f"{Path(path).name}\n\n{error}")
            return
        self.adopt_project(project, Path(path))

    def adopt_project(self, project: Project, path: Path | None) -> None:
        """Pone en la ventana un proyecto ya cargado."""
        nueva = Path(path) if path is not None else None
        if nueva != self._path:
            versions.release(self._path, self._session)
        self._clear_autosave()
        self._stop_background()
        self._close_sources()
        self.project = project
        self._made_sequences.clear()
        self._set_aside.clear()
        self._quit_after_render = False     # como en `new_project`
        self._path = nueva
        self._adopt(project.active, reset_history=True)
        self._dirty = False
        self._update_title()
        self._announce_missing_media()
        self._take_lock()

    def _stop_background(self) -> None:
        """Corta lo que se esté cociendo del proyecto que se va.

        La caché de render y los proxies seguían trabajando con el material
        del proyecto anterior: puro CPU gastado en algo que ya nadie mira.
        """
        for trabajo, metodo in ((self.cache_worker, "cancel"),
                                (self.proxies, "cancel_all")):
            hacer = getattr(trabajo, metodo, None)
            if hacer is not None:
                try:
                    hacer()
                except Exception:
                    pass
        self.frames.reset()

    def _take_lock(self) -> None:
        """Deja el candado del proyecto, o avisa si alguien más lo tiene abierto."""
        self.lock_holder = None
        if self._path is None:
            return
        self.lock_holder = versions.acquire(self._path, self._session)
        if self.lock_holder is not None:
            self.statusBar().showMessage(
                f"Ojo: {self.lock_holder.description} también tiene abierto este proyecto. "
                f"Si los dos guardan, uno pisa al otro: usa Guardar versión y luego "
                f"Fusionar con otra copia.", 20000)

    # --- versiones y fusión ---------------------------------------------------------

    def save_version(self, label: str | None = None):
        """Guarda una copia con nombre junto al proyecto, y el proyecto mismo."""
        if self._path is None:
            self.statusBar().showMessage("Guarda el proyecto primero: las versiones van junto a él.",
                                         5000)
            return None
        if label is None:
            label, ok = QInputDialog.getText(self, "Guardar versión", "Nombre de la versión:")
            if not ok:
                return None
        self._flush()
        version = versions.save_version(self.project, self._path, label.strip())
        self.save()
        self.statusBar().showMessage(f"Versión «{version.label}» guardada.", 5000)
        return version

    def _fill_versions_menu(self) -> None:
        self._versions_menu.clear()
        lista = versions.list_versions(self._path) if self._path is not None else []
        if not lista:
            vacia = self._versions_menu.addAction("No hay versiones guardadas")
            vacia.setEnabled(False)
            return
        for version in lista:
            cuando = time.strftime("%d/%m %H:%M", time.localtime(version.saved_at))
            accion = self._versions_menu.addAction(f"{version.label}  ·  {cuando}  ·  {version.author}")
            accion.triggered.connect(lambda _=False, v=version: self.restore_version(v))

    def restore_version(self, version) -> bool:
        """Vuelve a una versión guardada. Queda sin guardar hasta que el usuario guarde."""
        if self._path is None:
            return False
        # Reemplaza el proyecto entero y borra el historial: si hay cambios sin
        # guardar, primero se pregunta, como en Nuevo y Abrir.
        if not self._confirm_discard():
            return False
        try:
            proyecto = versions.load_version(version, self._path)
        except Exception as error:
            self.statusBar().showMessage(f"No se pudo abrir la versión: {error}", 6000)
            return False
        self.adopt_project(proyecto, self._path)
        self._dirty = True
        self._update_title()
        self.statusBar().showMessage(f"De vuelta en la versión «{version.label}». Guarda para "
                                     f"quedarte con ella.", 8000)
        return True

    def merge_with(self, path=None) -> list[str] | None:
        """Junta con otra copia del proyecto que salió de la misma versión guardada.

        Devuelve los conflictos (vacío si no hubo), o None si no se pudo.
        """
        from vortex_studio.model.merge import merge_projects
        from vortex_studio.model.serialize import project_to_dict

        if self._path is None:
            self.statusBar().showMessage("Guarda el proyecto primero.", 5000)
            return None
        if not self._confirm_discard():     # reemplaza el proyecto entero
            return None
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "La otra copia del proyecto", "",
                                                  PROJECT_FILTER)
            if not path:
                return None
        otra_ruta = Path(path)
        try:
            otra = load_project(otra_ruta)
        except Exception as error:
            self.statusBar().showMessage(f"No se pudo abrir {otra_ruta.name}: {error}", 6000)
            return None
        base_id = otra.version_base or self.project.version_base
        version = (versions.find_version(self._path, base_id)
                   or versions.find_version(otra_ruta, base_id))
        if version is None:
            self.statusBar().showMessage(
                "No hay una versión guardada de la que salieron las dos copias: "
                "sin ella no se sabe qué cambió cada quien.", 8000)
            return None
        dueño = self._path if version.path.parent == versions.versions_dir(self._path) else otra_ruta
        self._flush()
        carpeta = self._path.parent
        base = project_to_dict(versions.load_version(version, dueño), carpeta)
        fusion, conflictos = merge_projects(base, project_to_dict(self.project, carpeta),
                                            project_to_dict(otra, carpeta))
        from vortex_studio.model.serialize import project_from_dict

        proyecto = project_from_dict(fusion, carpeta)
        self.adopt_project(proyecto, self._path)
        self._dirty = True
        self._update_title()
        self.last_merge_conflicts = conflictos
        aviso = f"Fusionado con {otra_ruta.name}."
        if conflictos:
            aviso += (f" {len(conflictos)} conflicto{'s' if len(conflictos) != 1 else ''}, "
                      f"se quedó lo tuyo: {conflictos[0]}")
        self.statusBar().showMessage(aviso, 15000)
        return conflictos

    def export_edit(self, path=None):
        """La edición para otro programa: EDL, XML de Final Cut 7 o AAF, por la extensión."""
        if self.sequence.duration <= 0:
            self.statusBar().showMessage("La secuencia está vacía: nada que exportar.", 4000)
            return None
        if path is None:
            nombre = self._path.stem if self._path else self.sequence.name
            path, _ = QFileDialog.getSaveFileName(
                self, "Exportar edición", f"{nombre}.xml",
                "XML para Premiere, Resolve y Final Cut (*.xml);;EDL CMX 3600 (*.edl);;"
                "AAF para Avid (*.aaf)")
            if not path:
                return None
        try:
            ruta = interchange.write_file(path, self.sequence, self.project.media)
        except (RuntimeError, ValueError, OSError) as error:
            self.statusBar().showMessage(f"No se pudo exportar la edición: {error}", 8000)
            return None
        self.statusBar().showMessage(f"Edición exportada: {ruta.name}. El color, los textos y "
                                     f"los efectos no viajan.", 8000)
        return ruta

    def missing_media(self) -> list[Path]:
        """Los archivos que usa el proyecto y ya no están donde se dejaron."""
        faltan: dict[str, Path] = {}
        for secuencia in self.project.sequences:
            for track in secuencia.tracks:
                for item in track.clips:
                    fuente = getattr(item, "source", None)
                    if fuente is None or str(fuente) in ("", ".") or isinstance(item, NestedClip):
                        continue
                    if not Path(fuente).exists():
                        faltan.setdefault(str(fuente), Path(fuente))
        return list(faltan.values())

    def _announce_missing_media(self) -> None:
        """Avisa qué archivos faltan, los marca en el timeline y ofrece buscarlos.

        Los clips de un archivo que falta se ven vacíos y se oyen mudos. Antes
        solo lo decía la barra de estado durante 15 segundos, y se perdía. El
        aviso no detiene nada: el proyecto abre igual.
        """
        faltan = self.missing_media()
        self.timeline.missing = {str(p) for p in faltan}
        self.timeline.update()
        if not faltan:
            return
        plural = "s" if len(faltan) != 1 else ""
        nombres = ", ".join(p.name for p in faltan[:3]) + ("…" if len(faltan) > 3 else "")
        self.statusBar().showMessage(
            f"Faltan {len(faltan)} archivo{plural} del proyecto (se ven en negro): {nombres}",
            15000)

        lista = "\n".join(f"• {p}" for p in faltan[:8]) + ("\n…" if len(faltan) > 8 else "")
        aviso = QMessageBox(
            QMessageBox.Warning, "Faltan archivos del proyecto",
            f"No se encontraron {len(faltan)} archivo{plural} donde se dejaron. Sus clips "
            f"quedan rayados en rojo en el timeline.\n\n{lista}\n\n"
            f"Si los moviste, dime en qué carpeta están y los busco por nombre.",
            QMessageBox.NoButton, self)
        buscar = aviso.addButton("Buscar en una carpeta…", QMessageBox.AcceptRole)
        aviso.addButton("Ahora no", QMessageBox.RejectRole)
        aviso.setAttribute(Qt.WA_DeleteOnClose)
        aviso.buttonClicked.connect(
            lambda boton: self._pick_relink_folder() if boton is buscar else None)
        self._missing_notice = aviso
        aviso.open()            # sin detener nada: no es exec()

    def _close_missing_notice(self) -> None:
        """El aviso de archivos que faltan no detiene nada, así que puede
        seguir abierto cuando se cierra la ventana: se quedaba flotando, sin
        ventana detrás, y contaba como un modal abierto."""
        aviso, self._missing_notice = getattr(self, "_missing_notice", None), None
        if aviso is None:
            return
        try:
            aviso.close()
        except RuntimeError:
            pass            # ya se había cerrado y Qt lo borró (WA_DeleteOnClose)

    def _pick_relink_folder(self) -> None:
        carpeta = QFileDialog.getExistingDirectory(self, "¿En qué carpeta están los archivos?")
        if carpeta:
            self.relink_media(Path(carpeta))

    def relink_media(self, carpeta: Path) -> int:
        """Busca por nombre, dentro de `carpeta`, los archivos que faltan y los vuelve a enlazar."""
        faltan = self.missing_media()
        if not faltan:
            return 0
        por_nombre: dict[str, list[Path]] = {}
        for ruta in faltan:
            por_nombre.setdefault(ruta.name, []).append(ruta)
        hallados: dict[str, Path] = {}
        for candidato in Path(carpeta).rglob("*"):
            if candidato.name in por_nombre and candidato.is_file():
                for viejo in por_nombre.pop(candidato.name):
                    hallados[str(viejo)] = candidato
                if not por_nombre:
                    break

        if hallados:
            for secuencia in self.project.sequences:
                for track in secuencia.tracks:
                    for item in track.clips:
                        nuevo = hallados.get(str(getattr(item, "source", "")))
                        if nuevo is not None:
                            item.source = nuevo
            self._close_sources()
            self.frames.reset()
            self._commit("Buscar archivos faltantes")

        restantes = self.missing_media()
        self.timeline.missing = {str(p) for p in restantes}
        self._refresh()
        self._refresh_bin()
        self.statusBar().showMessage(
            f"Se encontraron {len(hallados)} de {len(faltan)} archivos"
            + (f"; siguen faltando {len(restantes)}." if restantes else "."), 8000)
        return len(hallados)

    def save(self) -> bool:
        self._flush()
        if self._path is None:
            return self.save_as()
        try:
            # La ruta que devuelve manda: si el nombre no traía extensión, el
            # archivo real es otro, y el candado, las versiones y el
            # autoguardado tienen que apuntar ahí.
            self._path = save_project(self.project, self._path)
        except OSError as error:
            QMessageBox.critical(self, "No se pudo guardar", str(error))
            return False
        self._dirty = False
        self._clear_autosave()      # lo guardado ya está a salvo
        self._update_title()
        if versions.read_lock(self._path) is None:
            versions.acquire(self._path, self._session)
        return True

    def save_as(self) -> bool:
        suggested = str(self._path or Path.home() / f"proyecto{EXTENSION}")
        path, _ = QFileDialog.getSaveFileName(self, "Guardar proyecto", suggested, PROJECT_FILTER)
        if not path:
            return False
        anterior, nombre_anterior = self._path, self.project.name
        self._path = Path(path)
        self.project.name = self._path.stem
        if not self.save():
            # Disco lleno, USB desconectado, carpeta sin permiso: el proyecto
            # se queda apuntando a donde estaba, no a la ruta que falló.
            self._path, self.project.name = anterior, nombre_anterior
            self._update_title()
            return False
        if anterior is not None and anterior != self._path:
            versions.release(anterior, self._session)   # soltar el candado del de antes
        return True

    # --- autoguardado -----------------------------------------------------

    def autosave(self) -> Path | None:
        """Escribe la copia de seguridad si hay algo que salvar.

        Sin cambios no escribe nada: autoguardar un proyecto recién guardado
        solo gasta disco y deja una copia que luego habría que explicar.
        """
        self._flush()        # lo que se está tecleando también cuenta
        if not self._dirty:
            return None
        try:
            destino = write_autosave(self.project, self._path, self._session)
        except OSError as error:
            self.statusBar().showMessage(f"No se pudo autoguardar: {error}", 8000)
            return None

        # Si el proyecto cambió de nombre (Guardar como), la copia vieja ya
        # no corresponde a nada.
        if self._autosave_path is not None and self._autosave_path != destino:
            discard(self._autosave_path)
        self._autosave_path = destino
        return destino

    def _clear_autosave(self) -> None:
        discard(self._autosave_path)
        self._autosave_path = None

    def offer_recovery(self) -> bool:
        """Al arrancar: si quedó una copia de un cierre de golpe, ofrecerla.

        Aquí sí va un diálogo: recuperar o tirar trabajo es una decisión que
        el usuario tiene que ver, no un aviso que se pierda en la barra.
        """
        copias = list_recoverable()
        if not copias:
            return False

        copia = copias[0]
        cuando = time.strftime("%d/%m %H:%M", time.localtime(copia.saved_at))
        donde = f"\n\nProyecto: {copia.original}" if copia.original else ""
        respuesta = QMessageBox.question(
            self, "Recuperar trabajo",
            f"Vortex Studio se cerró sin guardar «{copia.name}».\n"
            f"Hay una copia automática de las {cuando}.{donde}\n\n"
            f"¿Recuperarla?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)

        if respuesta != QMessageBox.Yes:
            # La copia se queda: un "no ahorita" no es "bórrala para siempre".
            # Se limpia sola al guardar o al cerrar bien el proyecto.
            return False
        return self.recover(copia)

    def recover(self, copia) -> bool:
        try:
            project = load_recovery(copia)
        except Exception as error:
            QMessageBox.critical(self, "No se pudo recuperar", str(error))
            return False

        self._close_sources()
        self.project = project
        self._made_sequences.clear()
        self._set_aside.clear()
        self._quit_after_render = False     # como en `new_project`
        self._path = copia.original
        self._adopt(project.active, reset_history=True)
        # Queda como "sin guardar" a propósito: lo recuperado todavía no
        # está en el .vortex del usuario hasta que él lo guarde.
        self._dirty = True
        self._autosave_path = copia.path
        self._update_title()
        self.statusBar().showMessage(
            f"Recuperado de la copia automática de las "
            f"{time.strftime('%H:%M', time.localtime(copia.saved_at))}. "
            f"Guarda para no perderlo.", 10000)
        return True

    @property
    def _dirty(self) -> bool:
        """Hay cambios sin guardar."""
        return self._unsaved

    @_dirty.setter
    def _dirty(self, valor: bool) -> None:
        # Cada cambio cuenta, aunque el proyecto ya estuviera sin guardar: así
        # se sabe si hubo algo nuevo después de contestar «¿Guardar?» (ver
        # `closeEvent`). Con solo el sí/no no se distinguía, y no todos los
        # cambios pasan por el historial: importar al panel de medios, mover
        # un keyframe a medio arrastre…
        if valor:
            self._unsaved_changes += 1
        self._unsaved = bool(valor)

    def _confirm_discard(self) -> bool:
        if not self._dirty:
            return True
        answer = QMessageBox.question(
            self, "Hay cambios sin guardar",
            "¿Guardar el proyecto antes de continuar?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
        )
        if answer == QMessageBox.Cancel:
            return False
        if answer == QMessageBox.Save:
            return self.save()
        return True

    def _update_title(self) -> None:
        name = self._path.stem if self._path else "Sin título"
        self.setWindowTitle(f"{'*' if self._dirty else ''}{name} — Vortex Studio")
        self._update_top_info()

    def _proyecto_vacio(self) -> bool:
        """Sin medios importados ni clips: solo entonces el monitor invita a importar."""
        if self.project.media:
            return False
        return not any(t.clips for sq in self.project.sequences for t in sq.tracks)

    def _update_status(self) -> None:
        """Lo que hay que saber de un vistazo sin abrir ningún menú."""
        seq = self.sequence
        piezas = sum(len(track.clips) for track in seq.tracks)
        marcadores = (f"   ·   {len(seq.markers)} marcador"
                      f"{'es' if len(seq.markers) != 1 else ''}" if seq.markers else "")
        herramienta = NOMBRES_HERRAMIENTA.get(self.timeline.tool, "Selección")
        if getattr(getattr(self, "mask_pen", None), "active", False):
            herramienta = "Pluma"
        marcas = ""
        if self.timeline.mark_in is not None or self.timeline.mark_out is not None:
            inicio, fin = self._range()
            marcas = f"   ·   Marcas {timecode(inicio, seq.fps)} → {timecode(fin, seq.fps)}"

        proxies = "   ·   Proxies" if getattr(self, "use_proxies", False) else ""
        if len(self.project.sequences) > 1:
            marcadores = marcadores + f"   ·   Secuencia «{seq.name}»"
        self.statusBar().showMessage(
            f"{seq.width}×{seq.height}   ·   {seq.fps:g} fps   ·   "
            f"{timecode(seq.duration, seq.fps)}   ·   "
            f"{piezas} elemento{'s' if piezas != 1 else ''}   ·   "
            f"{herramienta}{marcadores}{marcas}{proxies}"
        )
        if hasattr(self, "timeline_tools"):
            self.timeline_tools.set_count(piezas)
        self._update_top_info()

    def _update_top_info(self) -> None:
        """«demo.vortex · 1280×720 · 30 fps», a la derecha de la barra de arriba."""
        barra = getattr(self, "top_bar", None)
        if barra is None:
            return
        seq = self.sequence
        nombre = self._path.name if self._path else "Sin título"
        barra.info.setText(f"{'• ' if self._dirty else ''}{nombre}  ·  "
                           f"{seq.width}×{seq.height}  ·  {seq.fps:g} fps")

    # --- historial --------------------------------------------------------

    def _schedule(self, label: str) -> None:
        """Apunta un cambio para registrarlo cuando el usuario deje de teclear."""
        self._absorb_animation()
        self._edit_serial += 1
        self._pending = label
        self._commit_timer.start()
        self._dirty = True
        self._update_title()
        self._refresh()

    def _flush(self) -> None:
        if self._pending is None:
            return
        self.history.push(self.sequence, self._pending)
        self._pending = None
        self._update_history_actions()

    def _commit(self, label: str, creates=()) -> None:
        """Registra un cambio ya aplicado y refresca lo que dependa de él.

        `creates`: las secuencias que nacieron con este cambio. Ver `_restore`.
        """
        self._edit_serial += 1
        self._commit_timer.stop()
        self._pending = None
        self.history.push(self.sequence, label, creates)
        # Las marcas I/O que guardó un paso de más adelante ya no existen.
        for k in [k for k in self.history.marcas_paso if k >= self.history._index]:
            del self.history.marcas_paso[k]
        self._reclaim_set_aside()
        self._dirty = True
        self._update_title()
        self._update_history_actions()
        self._refresh()
        self._update_status()
        self._refresh_render_bar()

    def _poner_marcas(self, par, lado: int) -> None:
        """Devuelve las marcas I/O que tenía un paso (Extraer, Elevar) al deshacerlo o rehacerlo."""
        if par is not None:
            self.timeline.mark_in, self.timeline.mark_out = par[lado]
            self.timeline.update()
            self._update_status()

    def undo(self) -> None:
        self._flush()
        creadas = self.history.undo_creates
        paso = self.history._index
        self._restore(self.history.undo(), set_aside=creadas)
        self._poner_marcas(self.history.marcas_paso.get(paso), 0)

    def redo(self) -> None:
        self._flush()
        creadas = self.history.redo_creates
        self._restore(self.history.redo(), bring_back=creadas)
        self._poner_marcas(self.history.marcas_paso.get(self.history._index), 1)

    def _restore(self, sequence: Sequence | None, set_aside=(), bring_back=()) -> None:
        """Pone el estado que dio el historial.

        Las secuencias que creó una edición siguen a esa edición: deshacer
        «Anidar» aparta la anidada que creó, y rehacerlo la regresa tal cual,
        con lo editado adentro y su historial. Antes la anidada se quedaba en
        el proyecto, huérfana, y se guardaba con él.

        Y solo esa edición las mueve. Antes cada deshacer, en cualquier
        secuencia, apartaba toda secuencia hecha que nadie usara: una anidada
        que el usuario dejó sin usar a propósito se iba con lo que tuviera
        adentro, y ya no se guardaba. Y como se comparaba el objeto, deshacer
        adentro de esa anidada la sacaba del proyecto mientras se editaba.
        """
        if sequence is None:
            return
        self._pause()
        self.project.sequences[self.project.active_index()] = sequence
        self._set_aside_made(set_aside, keep=sequence.id)
        self._bring_back(bring_back)
        self._reclaim_set_aside()
        self._adopt(sequence, reset_history=False)
        self._dirty = True
        self._update_title()

    def _referenced(self) -> set[str]:
        """Las secuencias que usa algún clip del proyecto."""
        return set().union(*(children_of(s) for s in self.project.sequences))

    def _set_aside_made(self, idents, keep: str) -> None:
        """Aparta lo que creó la edición que se deshizo, si ya nadie lo usa.

        La que se está editando no se aparta nunca, y tampoco una que otra
        secuencia usa: pegada en otro lado, apartarla dejaba ahí un clip
        apuntando a nada.
        """
        pendientes = list(idents)
        while pendientes:
            ident = pendientes.pop()
            presente = self.project.sequence_by_id(ident)
            if presente is None or ident == keep or ident in self._referenced():
                continue
            self.project.sequences = [s for s in self.project.sequences if s is not presente]
            self._set_aside[ident] = presente
            # Una anidada hecha adentro de la que se fue queda huérfana: se va
            # con ella (y regresa con ella, ver `_bring_back`).
            pendientes.extend(i for i in children_of(presente) if i in self._made_sequences)

    def _bring_back(self, idents) -> None:
        """Regresa las apartadas tal cual, con las que traían adentro."""
        pendientes = list(idents)
        while pendientes:
            secuencia = self._set_aside.pop(pendientes.pop(), None)
            if secuencia is not None:
                self.project.sequences.append(secuencia)
                pendientes.extend(children_of(secuencia))

    def _reclaim_set_aside(self) -> None:
        """Una apartada que algo vuelve a usar regresa al proyecto.

        Pegar el clip de una anidada después de deshacer su «Anidar» dejaba
        un clip apuntando a una secuencia que no estaba en el proyecto: se
        veía vacío, y al guardar quedaba colgando para siempre, porque lo
        apartado no se guarda. Igual al rehacer, en otra secuencia, un pegado
        que la usaba.
        """
        if self._set_aside:
            self._bring_back(self._referenced() & self._set_aside.keys())

    def _adopt(self, sequence: Sequence, reset_history: bool) -> None:
        """Pone una secuencia nueva en circulación por toda la interfaz."""
        self._edit_serial += 1
        self.sequence = sequence
        if any(s is sequence for s in self.project.sequences):
            self.project.active_id = sequence.id
        self.timeline.sequence = sequence
        self.timeline.selected = None
        self.timeline.extra = []
        # Las marcas son de la secuencia que se estaba viendo: con otra
        # secuencia marcaban un tramo que ni existe, y exportar sacaba negro.
        self.timeline.mark_in = self.timeline.mark_out = None
        self.timeline.refresh()
        self._title = None
        self.preview.set_canvas(sequence.width, sequence.height)
        if reset_history:
            self._refresh_bin()
            if self.use_proxies:
                self._scan_proxies()

        if reset_history:
            self.history.reset(sequence)
            self.history.marcas_paso.clear()
        self._update_history_actions()

        self._fit_zoom()
        self._seek(min(self.timeline.playhead, sequence.duration))
        self._update_status()
        if getattr(self, "design", None) is not None:
            self.design.project_changed()       # otro proyecto, otras composiciones

    def _update_history_actions(self) -> None:
        self._undo_action.setEnabled(self.history.can_undo)
        self._redo_action.setEnabled(self.history.can_redo)
        self._undo_action.setText(
            f"&Deshacer {self.history.undo_label}".rstrip() if self.history.can_undo
            else "&Deshacer")
        self._redo_action.setText(
            f"&Rehacer {self.history.redo_label}".rstrip() if self.history.can_redo
            else "&Rehacer")

    # --- importar ---------------------------------------------------------

    def import_media(self, paths=None) -> None:
        """Un solo diálogo, con varios archivos: decide por la extensión a qué pista va."""
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(self, "Importar", "", MEDIA_FILTER)
        for path in paths or []:
            suffix = Path(path).suffix.lower()
            if suffix in IMAGE_EXT:
                self._place_image(Path(path))
            elif suffix in VIDEO_EXT:
                self._place_video(Path(path))
            elif suffix in AUDIO_EXT:
                self._place_audio(Path(path))
            else:
                QMessageBox.warning(self, "Formato no reconocido",
                                    f"No sé qué hacer con «{suffix}».")

    def import_video(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importar video", "", MEDIA_FILTER)
        if path:
            self._place_video(Path(path))

    def import_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importar imagen", "", MEDIA_FILTER)
        if path:
            self._place_image(Path(path))

    def place_media(self, path: Path, at: float | None = None, track_index: int = -1) -> None:
        """Pone un archivo en el timeline según lo que dijo el sondeo.

        `at` y `track_index` vienen de soltarlo con el mouse; sin ellos, cada
        clase de archivo va a su lugar de siempre.
        """
        path = Path(path)
        try:
            info = self._media_info(path)
        except Exception as error:
            self.statusBar().showMessage(
                f"No se pudo abrir {path.name}: {open_error_text(error)}", 8000)
            return
        if info.kind == AUDIO:
            self._place_audio(path, at, track_index)
        elif info.kind == IMAGE:
            self._place_image(path, at, track_index)
        else:
            self._place_video(path, at, track_index)

    def _target_track(self, index: int, kind: str):
        """La pista donde se soltó, si es de la clase correcta y no está bloqueada."""
        if 0 <= index < len(self.sequence.tracks):
            pista = self.sequence.tracks[index]
            if pista.kind == kind and not pista.locked:
                return pista
        return None

    def _free_track(self, kind: str, last: bool = False):
        """La primera pista de esa clase sin bloquear; con `last`, la de más abajo.

        Antes, si no había pista libre, se caía a V1 o T1 aunque estuvieran
        bloqueadas, y bloquear una pista no protegía contra importar encima.
        """
        pistas = [p for p in self.sequence.tracks if p.kind == kind and not p.locked]
        if not pistas:
            return None
        return pistas[-1] if last else pistas[0]

    def _locked_notice(self, kind: str) -> None:
        self.statusBar().showMessage(f"Todas las pistas de {kind} están bloqueadas.", 5000)

    def _can_edit(self, item) -> bool:
        """¿Se puede tocar desde un menú? No si su pista está bloqueada."""
        track = self._track_of(item) if item is not None else None
        if track is None:
            return False
        if track.locked:
            self.statusBar().showMessage(f"{track.name} está bloqueada.", 4000)
            return False
        return True

    def _place_video(self, path: Path, at: float | None = None, track_index: int = -1) -> None:
        if not HAS_PYAV:
            QMessageBox.warning(
                self, "Falta PyAV",
                "Instala las dependencias para poder leer video:\n\n"
                "./.venv/bin/pip install -r requirements.txt")
            return

        try:
            info = self._media_info(path)
        except Exception as error:  # el archivo puede estar roto o no ser video
            QMessageBox.critical(self, "No se pudo abrir",
                                 f"{path.name}\n\n{open_error_text(error)}")
            return

        # La extensión no manda: un .mp4 puede traer solo audio, y un .mkv
        # puede ser una foto. Decide lo que dijo el sondeo.
        if info.kind == AUDIO:
            self._place_audio(path)
            return
        if info.kind == IMAGE:
            self._place_image(path)
            return

        track = self._target_track(track_index, "video")
        if track is None and track_index >= 0:
            # Se soltó sobre una pista que no acepta o está bloqueada: antes el
            # clip aterrizaba en otra pista y partía lo que hubiera ahí.
            self.statusBar().showMessage(
                "Ahí no se puede: esa pista está bloqueada o no es de video.", 4000)
            return
        track = track or self._free_track("video", last=True)   # V1, la de hasta abajo
        if track is None:
            self._locked_notice("video")
            return
        first = not self.sequence.video_tracks()[-1].clips
        duration = info.duration or 0.0
        if at is None:
            clip = track.append(path, duration)
        else:
            clip = Clip(path, max(0.0, at), duration)
            overwrite(track, clip)
            track.add(clip)

        # El audio del archivo entra como su propio clip en una pista de
        # audio, alineado y **enlazado** con el video: se mueven, recortan,
        # cortan y borran juntos. Alt+clic agarra un solo lado, y Ctrl+L los
        # desenlaza.
        audio = None
        if info.has_audio:
            audio = self._free_audio_track(clip.start, clip.end, crear=True)
        if audio is not None:
            clip.link = new_link()
            sonido = Clip(source=path, start=clip.start, duration=duration, link=clip.link)
            overwrite(audio, sonido)
            audio.add(sonido)
            self.timeline.waves.get(path)   # la onda empieza a calcularse ya

        if first:
            self.sequence.fps = info.fps or self.sequence.fps
            self.sequence.width = info.width or self.sequence.width
            self.sequence.height = info.height or self.sequence.height
            self.preview.set_canvas(self.sequence.width, self.sequence.height)

        # Con proxies prendidos, un video que se importa después también usa
        # el suyo si ya existe; antes leía el original hasta apagar y prender.
        if self.use_proxies:
            self._scan_proxies()

        # Material HDR: se convierte solo, o se vería lavado y gris.
        from vortex_studio.media.colorspace import space_for_transfer

        espacio = space_for_transfer(info.color_transfer)
        if espacio:
            clip.color.input_space = espacio

        self._fit_zoom()
        self.timeline.select(clip)
        self._commit("Importar video")
        self._seek(clip.start)
        if espacio:
            self.statusBar().showMessage(f"{path.name} es {espacio}: se convierte a Rec.709 "
                                         f"(Color → Espacio de color del material).", 8000)

    def _media_info(self, path: Path):
        """El sondeo del archivo, del caché del proyecto si sigue vigente."""
        antes = len(self.project.media)
        info = lookup(self.project.media, path, probe_media)
        if len(self.project.media) != antes:
            self._refresh_bin()
        return info

    # --- panel de medios --------------------------------------------------

    def _refresh_bin(self) -> None:
        self.media_bin.set_proxies(self._proxy_paths)
        self.media_bin.set_organizer(self.project.organizer)
        self.media_bin.set_library(self.project.media)

    def _new_bin_folder(self) -> None:
        """Ctrl+B: carpeta nueva en el panel Proyecto, lista para ponerle nombre."""
        self.media_bin.show()
        self.media_bin.raise_()
        self.media_bin.new_folder_interactive()

    def _new_history(self) -> History:
        """Un historial que también recuerda los cambios de carpetas de cada paso."""
        historial = History()
        historial.extra = self._org_delta
        historial.extra_apply = self._apply_organizer
        historial.marcas_paso = {}      # paso -> (marcas antes, marcas después), de Extraer/Elevar
        return historial

    def _org_delta(self):
        """Lo que cambió en las carpetas desde el último paso (de cualquier secuencia)."""
        delta = self.project.organizer.delta_since(self._org_last)
        self._org_last = self.project.organizer.to_dict()
        return delta

    def _apply_organizer(self, lado: dict) -> None:
        """Deshacer o rehacer un paso: solo se tocan las carpetas de ese paso."""
        self.project.organizer.patch(lado)
        self._org_last = self.project.organizer.to_dict()
        self.media_bin.set_organizer(self.project.organizer)

    def import_to_bin(self, paths=None) -> int:
        """Trae archivos al panel de medios sin ponerlos en el timeline."""
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(self, "Importar al panel", "",
                                                    MEDIA_FILTER)
        agregados, fallas = 0, []
        for path in paths or []:
            try:
                self._media_info(Path(path))
                agregados += 1
            except Exception:
                fallas.append(Path(path).name)
        if agregados or fallas:
            self._dirty = self._dirty or bool(agregados)
            self._update_title()
            self._refresh_bin()
            self.media_bin.show()
            aviso = f"{agregados} archivo{'s' if agregados != 1 else ''} en el panel de medios"
            if fallas:
                aviso += f"  ·  no se pudo leer: {', '.join(fallas)}"
            self.statusBar().showMessage(aviso, 6000)
        return agregados

    # --- proxies ----------------------------------------------------------

    def set_use_proxies(self, on: bool) -> None:
        """El interruptor global: el preview lee de los proxies que existan.

        Exportar sigue leyendo siempre de los originales. Al prenderlo se
        encargan los proxies que falten de los videos pesados.
        """
        self.use_proxies = bool(on)
        save_settings({"proxies": self.use_proxies})
        if self._proxy_action.isChecked() != self.use_proxies:
            self._proxy_action.setChecked(self.use_proxies)
        if self.use_proxies:
            self._scan_proxies()
            self.create_proxies()
        self._refresh()
        self._update_status()

    def _video_sources(self) -> list[Path]:
        vistos: list[Path] = []
        for track in self.sequence.video_tracks():
            for clip in track.clips:
                if isinstance(clip, Clip) and not isinstance(clip, NestedClip) \
                        and Path(clip.source) not in vistos:
                    vistos.append(Path(clip.source))
        return vistos

    def _scan_proxies(self) -> None:
        for fuente in self._video_sources():
            proxy = existing_proxy(fuente)
            if proxy is not None:
                self._proxy_paths[fuente] = proxy

    def create_proxies(self, only_heavy: bool = True) -> int:
        """Encarga los proxies que falten. Un video de 540p o menos no lo necesita."""
        fuentes = []
        for fuente in self._video_sources():
            try:
                info = self._media_info(fuente)
            except Exception:
                continue
            if info.kind == VIDEO and (not only_heavy or needs_proxy(info.width, info.height)):
                fuentes.append(fuente)
        nuevos = self.proxies.request(fuentes)
        if nuevos:
            self.statusBar().showMessage(
                f"Creando {nuevos} prox{'ies' if nuevos != 1 else 'y'} en segundo plano…", 5000)
        elif fuentes or only_heavy:
            self._scan_proxies()
        return nuevos

    def _proxy_ready(self, original, proxy) -> None:
        self._proxy_paths[Path(original)] = Path(proxy)
        self._refresh_bin()
        if self.use_proxies:
            self._refresh()
        if not self.proxies.busy:
            self.statusBar().showMessage("Proxies listos.", 4000)

    def _proxy_progress(self, original, avance: float) -> None:
        self.statusBar().showMessage(
            f"Proxy de {Path(original).name}: {avance * 100:.0f} %", 2000)

    def _free_audio_track(self, start: float, end: float, crear: bool = False):
        """La primera pista de audio libre en ese tramo.

        Con `crear`, si no hay ninguna libre se agrega otra pista en vez de
        pisar lo que ya estaba: importar una toma no debe comerse la música.
        """
        pistas = [p for p in self.sequence.audio_tracks() if not p.locked]
        if not pistas:
            return None
        libre = next(
            (p for p in pistas
             if all(c.end <= start + 1e-9 or c.start >= end - 1e-9 for c in p.clips)),
            None)
        if libre is not None:
            return libre
        if not crear:
            return pistas[0]
        nueva = Track(f"A{len(self.sequence.audio_tracks()) + 1}", kind="audio")
        self.sequence.tracks.append(nueva)
        self.timeline.refresh()
        return nueva

    def _place_audio(self, path: Path, at: float | None = None, track_index: int = -1) -> None:
        """Un archivo de solo audio entra en la primera pista de audio libre.

        Libre en el tramo que va a ocupar, empezando en el playhead: así una
        música puesta encima de la voz cae sola en A2 en vez de pisar A1.
        Si todas están ocupadas ahí, se pega al final de A1.
        """
        if not HAS_PYAV:
            return
        try:
            info = self._media_info(path)
        except Exception as error:
            QMessageBox.critical(self, "No se pudo abrir", f"{path.name}\n\n{error}")
            return
        if not info.has_audio:
            self.statusBar().showMessage(f"{path.name} no trae audio.", 5000)
            return

        start = self.timeline.playhead if at is None else max(0.0, at)
        end = start + info.duration
        destino = self._target_track(track_index, "audio")
        if destino is None and track_index >= 0:
            self.statusBar().showMessage(
                "Ahí no se puede: esa pista está bloqueada o no es de audio.", 4000)
            return
        if destino is None:
            pistas = [p for p in self.sequence.audio_tracks() if not p.locked]
            destino = next(
                (p for p in pistas
                 if all(c.end <= start + 1e-9 or c.start >= end - 1e-9 for c in p.clips)),
                None)
            if destino is None:
                if not pistas:
                    self._locked_notice("audio")
                    return
                destino = pistas[0]
                if at is None:
                    start = destino.duration

        clip = Clip(source=path, start=start, duration=info.duration)
        overwrite(destino, clip)
        destino.add(clip)
        self.timeline.waves.get(path)       # la onda empieza a calcularse ya
        self._fit_zoom()
        self.timeline.select(clip)
        self._commit("Importar audio")
        self.statusBar().showMessage(f"{path.name} → {destino.name}", 4000)

    def _place_image(self, path: Path, at: float | None = None, track_index: int = -1) -> None:
        """Las imágenes entran a V2, la pista de arriba: van sobre el video."""
        image = load_image(path)
        if image.isNull():
            QMessageBox.critical(self, "No se pudo abrir", path.name)
            return

        self._images[path] = image
        overlay = ImageOverlay(start=self.timeline.playhead if at is None else max(0.0, at),
                               duration=DEFAULT_IMAGE_SECONDS, source=path)
        pista = self._target_track(track_index, "video")
        if pista is None and track_index >= 0:
            self.statusBar().showMessage(
                "Ahí no se puede: esa pista está bloqueada o no es de video.", 4000)
            return
        pista = pista or self._free_track("video")
        if pista is None:
            self._locked_notice("video")
            return
        overwrite(pista, overlay)
        pista.add(overlay)
        self.timeline.select(overlay)
        self.image_panel.set_target(overlay)
        self._commit("Insertar imagen")
        self.panel.show()
        self.panel.show_page(self.image_panel)

    def export_frame(self) -> None:
        if self.preview.is_empty and self.sequence.duration <= 0:
            self.statusBar().showMessage("No hay ningún cuadro en pantalla.", 4000)
            return
        # Del original y a tamaño completo, aunque el preview use proxies.
        image = self._renderer().compose(self.timeline.playhead,
                                         self.sequence.width, self.sequence.height)

        stamp = timecode(self.timeline.playhead, self.sequence.fps).replace(":", "-")
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar cuadro", f"cuadro_{stamp}.png", EXPORT_FILTER)
        if path and not image.save(path):
            QMessageBox.critical(self, "No se pudo guardar", path)

    # --- exportar video ---------------------------------------------------

    def export_video(self) -> None:
        if self.sequence.duration <= 0:
            self.statusBar().showMessage("La secuencia está vacía: nada que exportar.", 4000)
            return
        if not HAS_PYAV:
            QMessageBox.warning(self, "Falta PyAV",
                                "Sin PyAV no se puede codificar video.")
            return

        start, end = self._range()
        options = ExportDialog(self, start, end, self.sequence,
                               default_path=self._default_export_path(),
                               base_dir=self._export_base_dir())
        if options.exec() != QDialog.Accepted:
            return

        preset = options.export_preset()
        solo_audio = preset.kind == AUDIO_PRESET
        if solo_audio and not self._audio_clips():
            self.statusBar().showMessage("No hay audio que exportar.", 5000)
            return

        # «Nombre de salida» del diálogo, como en Premiere; si se dejó vacío se pregunta aquí.
        path = options.output_path()
        if path is None:
            nombre = self._path.stem if self._path else ("audio" if solo_audio else "video")
            path, _ = QFileDialog.getSaveFileName(
                self, "Exportar audio" if solo_audio else "Exportar video",
                f"{nombre}{preset.extension}", output_filter(preset.extension))
            if not path:
                return
            confirmar = False
        else:
            confirmar = True

        destino = _con_extension(Path(path), preset.extension)
        if self._media_in_use(destino):
            QMessageBox.warning(
                self, "Ese archivo lo usa el proyecto",
                f"«{destino.name}» es material de esta secuencia. Exportar encima lo "
                f"destruiría y la exportación saldría dañada.\n\nElige otro nombre.")
            return
        if confirmar and destino.exists() and QMessageBox.question(
                self, "Reemplazar archivo",
                f"«{destino.name}» ya existe en esa carpeta. ¿Reemplazarlo?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.queue_export(destino, start, end,
                          options.quality(), options.with_audio(), preset,
                          parallel=options.parallel())

    def _export_base_dir(self) -> Path:
        """Contra qué carpeta se resuelve una ruta relativa: la del proyecto, o ~/Videos."""
        if self._path:
            return Path(self._path).parent
        videos = Path.home() / "Videos"
        return videos if videos.is_dir() else Path.home()

    def _default_export_path(self) -> Path:
        """Dónde propone Exportar guardar: junto al proyecto, o en Videos si aún no se guarda."""
        if self._path:
            return Path(self._path).with_suffix(".mp4")
        return self._export_base_dir() / "video.mp4"

    def _media_in_use(self, destino: Path) -> bool:
        """¿Ese archivo es material de algún clip del proyecto?"""
        try:
            salida = destino.resolve()
        except OSError:
            return False
        for secuencia in self.project.sequences:
            for track in secuencia.tracks:
                for item in track.clips:
                    fuente = getattr(item, "source", None)
                    if not fuente or str(fuente) in ("", "."):
                        continue
                    try:
                        if Path(fuente).resolve() == salida:
                            return True
                    except OSError:
                        continue
        return False

    def queue_export(self, path: Path, start: float, end: float, quality: str = "Normal",
                     with_audio: bool = True, preset=DEFAULT_PRESET,
                     parallel: bool = False) -> RenderJob:
        """Manda la exportación a la cola y deja seguir editando.

        Se lleva una copia congelada de la secuencia: lo que se edite después
        de darle Exportar ya no cambia el archivo.
        """
        self._flush()
        job = RenderJob(path=Path(path), sequence=sequence_to_dict(self.sequence),
                        nested={s.id: sequence_to_dict(s) for s in self.project.sequences
                                if s is not self.sequence},
                        media=dict(self.project.media), start=start, end=end,
                        preset=preset, quality=quality, with_audio=with_audio,
                        parallel=parallel and supports_parallel(preset))
        self.render_queue.add(job)
        self.queue_panel.show()
        self.statusBar().showMessage(
            f"Exportando {job.name} en segundo plano. Puedes seguir editando.", 6000)
        return job

    def export_by_markers(self) -> None:
        """Un archivo por tramo entre marcadores, todos a la cola."""
        from vortex_studio.model.ranges import marker_ranges

        inicio, fin = self._range()
        if not marker_ranges(self.sequence, inicio, fin):
            self.statusBar().showMessage("Pon marcadores (M) donde empieza cada parte.", 5000)
            return
        opciones = ExportDialog(self, inicio, fin, self.sequence, by_markers=True)
        if opciones.exec() != QDialog.Accepted:
            return
        carpeta = QFileDialog.getExistingDirectory(self, "Carpeta para los tramos")
        if carpeta:
            self.queue_marker_exports(Path(carpeta), opciones.export_preset(),
                                      opciones.quality(), opciones.with_audio())

    def queue_marker_exports(self, folder: Path, preset=DEFAULT_PRESET, quality: str = "Normal",
                             with_audio: bool = True) -> list:
        from vortex_studio.model.ranges import marker_ranges, numbered_names

        inicio, fin = self._range()
        tramos = marker_ranges(self.sequence, inicio, fin)
        if not tramos:
            self.statusBar().showMessage("No hay marcadores en el tramo.", 5000)
            return []
        # Ningún tramo pisa un archivo que ya existe, que es material del proyecto o que
        # otro tramo de este mismo lote va a escribir: se le pone « (2)», « (3)»…
        ocupados: set[Path] = set()
        renombrados = 0
        trabajos = []
        for tramo, nombre in zip(tramos, numbered_names(tramos)):
            destino = Path(folder) / f"{nombre}{preset.extension}"
            n = 1
            while destino.exists() or destino in ocupados or self._media_in_use(destino):
                n += 1
                destino = Path(folder) / f"{nombre} ({n}){preset.extension}"
            if n > 1:
                renombrados += 1
            ocupados.add(destino)
            trabajos.append(self.queue_export(destino, tramo.start, tramo.end, quality,
                                              with_audio, preset))
        if renombrados:
            self.statusBar().showMessage(
                f"{renombrados} archivo{'s' if renombrados != 1 else ''} ya existía"
                f"{'n' if renombrados != 1 else ''}: se guardó con « (2)» para no pisarlo.", 8000)
            return trabajos
        self.statusBar().showMessage(f"{len(trabajos)} tramos en la cola de render.", 6000)
        return trabajos

    def _render_finished(self, job) -> None:
        if job.status == DONE:
            self.statusBar().showMessage(
                f"Exportado: {job.name}  ·  {job.end - job.start:.1f} s  ·  "
                f"{job.elapsed:.1f} s de render", 10000)
        elif job.status == FAILED:
            self.statusBar().showMessage(f"Falló la exportación de {job.name}: {job.error}",
                                         15000)
        elif job.status == CANCELLED:
            self.statusBar().showMessage(f"Exportación cancelada: {job.name}", 5000)

        if self._quit_after_render:
            if job.status == FAILED:
                # Si algo falló no se cierra solo: el aviso se perdería con la
                # ventana y uno creería que todo salió.
                self._quit_after_render = False
                QMessageBox.warning(
                    self, "No se cerró el editor",
                    f"Falló la exportación de {job.name}:\n\n{job.error}")
            elif not self.render_queue.busy:
                # No desde aquí adentro: cancelar el último trabajo en el panel
                # avisa en el mismo momento, y se cerraba todo a media llamada.
                QTimer.singleShot(0, self._close_after_render)

    def _close_after_render(self) -> None:
        """El cierre de «Salir al terminar», en cuanto no haya un diálogo abierto.

        El aviso de la cola llega aunque haya uno encima —exportar, guardar
        como…—: cerrar ahí apagaba el editor por debajo, y lo que el diálogo
        hiciera al aceptarse caía en una ventana ya cerrada. Si mientras tanto
        se agregó otra exportación, se espera a esa también.
        """
        if not self._quit_after_render or self.render_queue.busy or not self.isVisible():
            return
        if self._own_modal_open():
            QTimer.singleShot(300, self._close_after_render)
            return
        self.close()

    def _own_modal_open(self) -> bool:
        """¿Hay un diálogo modal de esta ventana abierto?

        Solo los suyos: con `activeModalWidget()` a secas, un modal de otra
        ventana —o uno que quedó colgado de una ventana anterior— detenía el
        cierre para siempre.
        """
        modal = QApplication.activeModalWidget()
        if modal is None or not modal.isVisible():
            return False
        actual = modal
        while actual is not None:
            if actual is self:
                return True
            actual = actual.parentWidget()
        return False

    def _ask_quit_with_exports(self) -> str:
        """«esperar», «cancelar» o «seguir». Aparte para poder probarlo."""
        caja = QMessageBox(self)
        caja.setIcon(QMessageBox.Question)
        caja.setWindowTitle("Hay exportaciones en curso")
        caja.setText("Hay exportaciones sin terminar.")
        caja.setInformativeText(
            "Puedes dejar que terminen y el editor se cierra solo, o cancelarlas "
            "ahora: los archivos a medias se borran.")
        esperar = caja.addButton("Salir al terminar", QMessageBox.AcceptRole)
        cancelar = caja.addButton("Cancelarlas y salir", QMessageBox.DestructiveRole)
        seguir = caja.addButton("Seguir editando", QMessageBox.RejectRole)
        caja.setDefaultButton(esperar)
        caja.exec()
        return {esperar: "esperar", cancelar: "cancelar"}.get(caja.clickedButton(), "seguir")

    def _audio_clips(self) -> list:
        """Lo que suena: respeta silencio y solo por pista, y el modo Silenciar."""
        return self.sequence.audio_clips(self.project.sequence_by_id, self.project.source_duration)

    def _renderer(self) -> SequenceRenderer:
        """El armador de cuadros de la secuencia actual, con los
        decodificadores e imágenes de la ventana."""
        return SequenceRenderer(self.sequence, self.project.media, self._sources, self._images,
                                resolve=self.project.sequence_by_id)

    def _aspect_of(self, clip) -> float | None:
        return self._renderer().aspect_of(clip)

    def _run_export(self, path: Path, start: float, end: float,
                    quality: str, with_audio: bool, preset=DEFAULT_PRESET) -> bool:
        """Exporta con el preset elegido. Devuelve si el archivo quedó hecho."""
        if preset.kind == AUDIO_PRESET:
            return self._run_audio_export(path, start, end, preset)

        fps = preset.fps or self.sequence.fps
        total = max(1, int(round((end - start) * fps)))
        ancho, alto = output_size(preset, self.sequence.width, self.sequence.height)

        dialog = QProgressDialog("Exportando…", "Cancelar", 0, total, self)
        dialog.setWindowTitle("Exportar video")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)

        def report(done: int, of: int) -> bool:
            dialog.setValue(done)
            dialog.setLabelText(
                f"Cuadro {done} de {of}   ·   {timecode(start + done / fps, fps)}")
            return not dialog.wasCanceled()

        try:
            export_video(
                path,
                lambda: self._frames(start, end, fps, (ancho, alto)),
                total,
                ancho,
                alto,
                fps,
                quality,
                report,
                (lambda: AudioMixer(self._audio_clips(), **self.sequence.audio_mix_options())
                 .stream(start, end)) if with_audio and self._audio_clips() else None,
                **encode_args(preset),
            )
        except Cancelled:
            dialog.close()
            return False
        except Exception as error:
            dialog.close()
            QMessageBox.critical(self, "Falló la exportación", str(error))
            return False
        finally:
            self._seek(self.timeline.playhead)

        dialog.close()
        # A la barra de estado y no a un diálogo: terminar de exportar no
        # amerita detener al usuario con un clic de "Aceptar".
        sonido = "con audio" if with_audio and self._audio_clips() else "sin audio"
        self.statusBar().showMessage(
            f"Exportado: {path.name}  ·  {ancho}×{alto}  ·  {total} cuadros  ·  "
            f"{(end - start):.1f} s  ·  {sonido}", 10000)
        return True

    def _run_audio_export(self, path: Path, start: float, end: float,
                          preset=DEFAULT_PRESET) -> bool:
        if not self._audio_clips():
            self.statusBar().showMessage("No hay audio que exportar.", 5000)
            return False

        total = max(1, int(round((end - start) * 1000)))
        dialog = QProgressDialog("Exportando audio…", "Cancelar", 0, total, self)
        dialog.setWindowTitle("Exportar audio")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)

        def report(done: int, of: int) -> bool:
            dialog.setValue(done)
            dialog.setLabelText(f"{done / 1000:.1f} de {of / 1000:.1f} s")
            return not dialog.wasCanceled()

        try:
            export_audio(path, AudioMixer(self._audio_clips(), **self.sequence.audio_mix_options())
                         .stream(start, end),
                         end - start, report, codec=encode_args(preset)["codec"],
                         audio_kbps=encode_args(preset)["audio_kbps"])
        except Cancelled:
            dialog.close()
            return False
        except Exception as error:
            dialog.close()
            QMessageBox.critical(self, "Falló la exportación", str(error))
            return False

        dialog.close()
        self.statusBar().showMessage(
            f"Exportado: {path.name}  ·  solo audio  ·  {(end - start):.1f} s", 10000)
        return True

    def _frames(self, start: float, end: float, fps: float, size=None):
        """Va entregando el cuadro compuesto de cada instante. Ver `ui/renderer.py`."""
        yield from self._renderer().frames(start, end, fps, size)

    def _preview_path(self, clip) -> Path:
        """De qué archivo lee el preview: el proxy si está prendido y existe."""
        if self.use_proxies:
            proxy = self._proxy_paths.get(Path(clip.source))
            if proxy is not None:
                return proxy
        return clip.source

    def _jobs_at(self, t: float) -> list[tuple]:
        """(clip, trabajo de decodificación, peso) de cada capa en ese instante.

        Una capa de color liso no tiene trabajo: va con `None`.
        """
        plan = []
        for clip, peso in self.sequence.video_stack_at(t, self._aspect_of):
            if isinstance(clip, (Fill, AdjustmentLayer, TransitionOp)):
                plan.append((clip, None, peso))
                continue
            if isinstance(clip, NestedClip):
                datos, firma, medios = self._project_snapshot()
                vista = animate.view(clip, local_in(clip, t))
                angulo = None
                if isinstance(clip, multicam.MulticamClip):
                    hija = self.project.sequence_by_id(clip.sequence_id)
                    angulo = multicam.angle_at(clip, local_in(clip, t),
                                               multicam.angle_count(hija))
                trabajo = FrameJob.make(
                    id(clip), Path(f"secuencia-{clip.sequence_id}-{firma}-{angulo}"),
                    clip.source_time(inside(clip, t)), vista.color, None,
                    nested=(datos, firma, clip.sequence_id, medios, angulo),
                    scale=self.preview_scale())
                plan.append((clip, trabajo, peso))
                continue
            vista = animate.view(clip, local_in(clip, t))
            trabajo = FrameJob.make(id(clip), self._preview_path(clip),
                                    material_time(clip, t), vista.color,
                                    vista.chroma, sampling=getattr(clip, "interpolation", None),
                                    scale=self.preview_scale())
            plan.append((clip, trabajo, peso))
        return plan

    def _layers_at(self, t: float, sync: bool = False) -> list[Layer]:
        """Las capas de video del instante, de abajo hacia arriba.

        Quién va en la pila lo decide la secuencia: una capa por pista de
        video con material, más una extra por cada transición viva.

        Para el preview (`sync=False`) **nunca se decodifica aquí**: se toma
        el cuadro del servidor si ya está, o el último que hubo de ese clip
        mientras llega el nuevo, y se encarga lo que falte. Para exportar
        (`sync=True`) sí se decodifica en orden, porque el archivo final no
        puede llevar cuadros atrasados.
        """
        if sync:
            return self._renderer().layers(t)

        capas = []
        trabajos = []
        for clip, trabajo, peso in self._jobs_at(t):
            if trabajo is None:
                if isinstance(clip, TransitionOp):
                    capas.append(transition_layer(clip))
                else:
                    capas.append(adjustment_layer(clip, t, peso)
                                 if isinstance(clip, AdjustmentLayer) else fill_layer(clip, peso))
                continue
            frame = self.frames.get(trabajo) or self.frames.latest(trabajo.key)
            trabajos.append(trabajo)
            capas.append(layer_for(clip, frame, t, peso, self.sequence.fps))

        if trabajos and HAS_PYAV:
            self.frames.request(trabajos, self._ahead(t))
        return capas

    def preview_scale(self) -> int:
        """El divisor de resolución del preview ahora: reproducción o pausa.

        Solo vale para el monitor. Exportar usa `_renderer()`, que decodifica
        siempre completo.
        """
        if self._res_override is not None:
            return self._res_override
        return self._res_play if self._playing else self._res_pause

    def set_preview_resolution(self, reproduccion: int, pausa: int) -> None:
        """Cambia las resoluciones del monitor, las recuerda y vuelve a pintar."""
        self._res_play, self._res_pause = valid_scale(reproduccion), valid_scale(pausa)
        if self.res_bar.scales() != (self._res_play, self._res_pause):
            self.res_bar.set_scales(self._res_play, self._res_pause)
        save_scales(self._res_play, self._res_pause)
        self._render(self.timeline.playhead)

    def _ahead(self, t: float) -> list:
        """Los cuadros que vienen, para que al reproducir ya estén listos."""
        if not self._playing:
            return []
        paso = self.sequence.frame_duration * max(self._speed, 0.25)
        adelante = []
        for i in range(1, READ_AHEAD + 1):
            adelante += [trabajo for _, trabajo, _ in self._jobs_at(t + i * paso)
                         if trabajo is not None]
        return adelante

    def _frames_ready(self) -> None:
        """Llegaron cuadros nuevos. Se repinta una vez, aunque lleguen varios.

        El hilo avisa por cada cuadro; sin juntar los avisos, una lectura
        adelantada de ocho cuadros serían ocho repintados seguidos.
        """
        if self._ready_scheduled:
            return
        self._ready_scheduled = True
        QTimer.singleShot(0, self._apply_ready)

    def _apply_ready(self) -> None:
        self._ready_scheduled = False
        self._render(self.timeline.playhead)

    def _settle_preview(self) -> None:
        """Antes de sacar el cuadro en limpio, espera al cuadro exacto.

        Pintar la pantalla nunca espera: se ve el cuadro anterior mientras
        llega el nuevo. Pero exportar un cuadro, o una prueba que mide
        pixeles, no puede llevarse el anterior.
        """
        if not HAS_PYAV:
            return
        t = self.timeline.playhead
        # El cuadro en limpio siempre sale a resolución completa.
        self._res_override = 1
        try:
            trabajos = [trabajo for _, trabajo, _ in self._jobs_at(t) if trabajo is not None]
            if trabajos:
                self.frames.wait_for(trabajos, timeout=10.0)
            self._render(t)
        finally:
            self._res_override = None

    def _frame_of(self, clip, t: float):
        """El cuadro de ese clip en ese instante, ya corregido de color.

        El tiempo se puede salir del clip durante una transición: se recorta
        a su material para no pedirle al archivo algo que no tiene.
        """
        return self._renderer().frame_of(clip, t)

    def _frame_at(self, t: float):
        """El cuadro de fondo suelto, sin transición. Lo usa la exportación."""
        clip = self.sequence.top_clip_at(t)
        return self._frame_of(clip, t)

    # --- edición ----------------------------------------------------------

    def set_format(self, ancho: int, alto: int) -> None:
        """Cambia el tamaño del cuadro: vertical para redes, ancho para cine.

        El material no se recorta: se acomoda dentro del cuadro nuevo y lo
        que sobra queda negro. Desde ahí se encuadra con el panel
        Transformar, que es donde el usuario decide qué se ve.
        """
        self.sequence.width, self.sequence.height = ancho, alto
        self.preview.set_canvas(ancho, alto)
        self._commit(f"Formato {ancho}×{alto}")
        self.statusBar().showMessage(
            f"Formato {ancho}×{alto}. Para llenarlo sin franjas: Secuencia › "
            f"Rellenar el cuadro con todos los clips.", 6000)

    def format_from_clip(self) -> None:
        clip = next((c for track in self.sequence.video_tracks()
                     for c in track.clips if isinstance(c, Clip)), None)
        if clip is None:
            return
        try:
            info = self._media_info(clip.source)
        except Exception:
            return
        # Tamaño y fps: antes solo el tamaño, y la secuencia se quedaba con
        # los fps de antes aunque el menú dice que toma los del clip.
        if info.fps and info.fps > 0:
            self.sequence.fps = round(float(info.fps), 5)
        if info.width:
            self.set_format(info.width, info.height)
        self._update_status()

    def _track_of(self, item):
        return self.sequence.track_of(item)

    def set_tool(self, tool: str) -> None:
        self.timeline.set_tool(tool)
        if hasattr(self, "timeline_tools"):
            self.timeline_tools.set_tool(tool)
        accion = getattr(self, "_tool_actions", {}).get(tool)
        if accion is not None and not accion.isChecked():
            accion.setChecked(True)
        self._update_status()

    def cut_at_playhead(self) -> None:
        """Corta lo que esté seleccionado, o todo lo que cruce el playhead."""
        t = self.timeline.playhead
        seleccion = self.timeline.selected_items(with_links=False)
        # Sin selección se corta todo lo que cruce el playhead, en todas las
        # pistas: antes solo se cortaba la de hasta arriba y el video quedaba
        # partido y su audio no.
        targets = seleccion or [c for track in self.sequence.tracks
                                for c in track.items_at(t)]
        self._run(Split(items=targets, time=t, name="Cortar",
                        with_links=not self.timeline.ignore_link))

    def _cut(self, item, t: float, commit: bool = True) -> bool:
        """Parte un elemento —y su enlazado— en dos por el tiempo `t`.

        La lógica vive en `model/commands.py`, donde se prueba sin ventana;
        ahí está por qué cada mitad se lleva solo lo que le toca.
        """
        if item is None:
            # Cuchilla con Mayús: todas las pistas, como en Premiere.
            todos = [c for track in self.sequence.tracks for c in track.items_at(t)]
            comando = Split(items=todos, time=t, name="Cortar todas las pistas", with_links=False)
            if not comando.apply(self.sequence):
                return False
            if commit:
                self._commit("Cortar todas las pistas")
            return True
        comando = Split(items=[item], time=t, name="Cortar")
        if not comando.apply(self.sequence):
            return False

        if commit:
            segunda = next((c for c in comando.created
                            if self._track_of(c) is self._track_of(item)), comando.created[0])
            self.timeline.select(segunda)
            self._commit("Cortar")
        return True

    def duplicate_selected(self) -> None:
        """Pega una copia justo después de lo seleccionado y recorre lo que sigue.

        Antes la copia pisaba al clip de junto: "Duplicar" se llevaba el
        siguiente sin avisar.
        """
        items = self.timeline.selected_items(with_links=False)
        if not items:
            return
        grupo = self.sequence.with_linked(items)
        if any(getattr(self._track_of(i), "locked", False) for i in grupo):
            self.statusBar().showMessage("Está en una pista bloqueada.", 4000)
            return
        entradas = copy_items(self.sequence, items, with_links=not self.timeline.ignore_link)
        inicio = min(i.start for i in grupo)
        fin = max(i.end for i in grupo)
        largo = fin - inicio

        for pista in {id(self._track_of(i)): self._track_of(i) for i in grupo}.values():
            if pista is None or pista.locked:
                continue
            for otro in pista.clips:
                if otro.start >= fin - 1e-9:
                    otro.start += largo
            pista.clips.sort(key=lambda c: c.start)

        comando = Paste(entries=entradas, time=fin, name="Duplicar")
        if self._run(comando):
            self._select_many(comando.created)
            self._fit_zoom()

    def set_fade(self, entrada: float | None = None, salida: float | None = None) -> None:
        """Fundidos del elemento seleccionado, o del que esté bajo el playhead."""
        item = self.timeline.selected or self.sequence.top_clip_at(self.timeline.playhead)
        if not self._can_edit(item):
            return

        if entrada is not None:
            item.fade_in = min(entrada, item.duration)
        if salida is not None:
            item.fade_out = min(salida, item.duration)
        self._commit("Fundido")

    def set_clip_speed(self, speed: float) -> None:
        """Cámara lenta o rápida. Solo aplica a clips de archivo."""
        item = self.timeline.selected or self.sequence.top_clip_at(self.timeline.playhead)
        self._apply_speed(item, speed)

    def _apply_speed(self, item, speed: float) -> None:
        """La velocidad cambia junto en el video y en su audio enlazado."""
        if not isinstance(item, Clip):
            return
        if self._run(SetSpeed(clip=item, speed=speed, name=f"Velocidad {speed:g}×")):
            self._fit_zoom()
            self._sync_panels(self.timeline.playhead)

    def set_audio_mode(self, modo: str) -> None:
        """Qué hace el sonido a otra velocidad, en el clip y su enlazado."""
        item = self.timeline.selected or self.sequence.top_clip_at(self.timeline.playhead)
        self._apply_audio_mode(item, modo)

    def _apply_audio_mode(self, item, modo: str) -> None:
        """Lo usan el menú y el panel: el modo va también al audio enlazado.

        Antes el interruptor del panel solo cambiaba el clip seleccionado; con
        el video seleccionado, su audio seguía sonando con el tono cambiado o
        sin silenciar.
        """
        if not isinstance(item, Clip) or modo not in AUDIO_MODES or not self._can_edit(item):
            return
        for clip in self.sequence.with_linked([item]):
            if isinstance(clip, Clip) and not getattr(self._track_of(clip), "locked", True):
                clip.audio_mode = modo
        self._commit(f"Audio: {modo.lower()}")
        self._sync_panels(self.timeline.playhead)

    def set_interpolation(self, modo: str) -> bool:
        """Cuadros intermedios del clip de video: repetir, mezclar o flujo óptico."""
        item = self.timeline.selected or self.sequence.top_clip_at(self.timeline.playhead)
        if not isinstance(item, Clip) or modo not in SAMPLINGS or not self._can_edit(item):
            return False
        if getattr(self._track_of(item), "kind", "") != "video":
            return False
        item.interpolation = modo
        self._commit(f"Cuadros intermedios: {modo.lower()}")
        self._sync_panels(self.timeline.playhead)
        return True

    def remap_speed_from_playhead(self, speed: float) -> bool:
        """Remapeo de tiempo: desde el playhead, el clip va a esa velocidad.

        El audio enlazado recibe el mismo remapeo para no desfasarse, y por
        eso va mudo: un audio que acelera y frena a pedazos no se entiende.
        """
        from vortex_studio.model.commands import editable_group

        t = self.timeline.playhead
        item = self.timeline.selected or self.sequence.top_clip_at(t)
        if not isinstance(item, Clip) or not self._can_edit(item):
            return False
        if not item.contains(t):
            self.statusBar().showMessage("Pon el playhead sobre el clip que quieres remapear.", 4000)
            return False
        grupo = [c for c in editable_group(self.sequence, [item])
                 if isinstance(c, Clip) and c.contains(t)]
        for clip in grupo:
            timeremap.set_speed_from(clip, t - clip.start, speed)
        nombre = "Congelar" if speed == 0 else "Reversa" if speed < 0 else f"Velocidad {speed:g}×"
        self._commit(f"Remapeo: {nombre.lower()}")
        self._sync_panels(t)
        aviso = f"Remapeo de tiempo: {nombre.lower()} desde {timecode(t, self.sequence.fps)}."
        if len(grupo) > 1:
            aviso += " El audio enlazado va mudo mientras tenga remapeo."
        self.statusBar().showMessage(aviso, 6000)
        return True

    def remove_time_remap(self) -> bool:
        from vortex_studio.model.commands import editable_group

        item = self.timeline.selected or self.sequence.top_clip_at(self.timeline.playhead)
        if not isinstance(item, Clip) or not self._can_edit(item):
            return False
        quitados = [timeremap.disable(c) for c in editable_group(self.sequence, [item])
                    if isinstance(c, Clip)]
        if not any(quitados):
            self.statusBar().showMessage("El clip no tiene remapeo de tiempo.", 4000)
            return False
        self._commit("Quitar remapeo")
        self._sync_panels(self.timeline.playhead)
        return True

    # --- detectar y seguir ------------------------------------------------------

    def _file_clip_at_playhead(self):
        """El clip de archivo seleccionado, o el de video bajo el playhead."""
        seleccion = self.timeline.selected
        if isinstance(seleccion, Clip) and not isinstance(seleccion, NestedClip):
            return seleccion
        clip = self.sequence.top_clip_at(self.timeline.playhead)
        return None if isinstance(clip, NestedClip) else clip

    def _source_size(self, clip) -> tuple[int, int]:
        try:
            info = self._media_info(Path(clip.source))
            if info.width and info.height:
                return info.width, info.height
        except Exception:
            pass
        return self.sequence.width, self.sequence.height

    def track_with_mask(self, target: str = "mascara") -> int:
        """Sigue lo que encierra la máscara, desde el playhead hasta el final del clip.

        Con `target="mascara"` la máscara se mueve con el objeto; con
        `"texto"`, el texto del playhead. Devuelve cuántos keyframes puso.
        """
        from vortex_studio.media.tracking import LOST, track
        from vortex_studio.model import tracking as seguir

        t = self.timeline.playhead
        clip = self._file_clip_at_playhead()
        if clip is None or not clip.contains(t):
            self.statusBar().showMessage("Pon el playhead sobre un clip de video.", 4000)
            return 0
        local = t - clip.start
        mascara = animate.view(clip, local).mask
        if mascara.is_off or not mascara.uses_size:
            self.statusBar().showMessage(
                "Pon una máscara de rectángulo o círculo sobre el objeto que quieres seguir.", 5000)
            return 0
        destino = clip
        if target == "texto":
            textos = self.sequence.titles_at(t)
            destino = self._title if self._title in textos else (textos[0] if textos else None)
            if destino is None:
                self.statusBar().showMessage("No hay texto en el playhead que siga al objeto.", 4000)
                return 0
        if not self._can_edit(clip) or not self._can_edit(destino):
            return 0

        fuente, cuadro = self._source_size(clip), (self.sequence.width, self.sequence.height)

        def a_material(fx, fy):
            return seguir.frame_to_source(fx, fy, fuente, cuadro, clip.transform, local)

        cx, cy = a_material(mascara.x, mascara.y)
        izquierda, _ = a_material(mascara.x - mascara.width / 2, mascara.y)
        derecha, _ = a_material(mascara.x + mascara.width / 2, mascara.y)
        _, arriba = a_material(mascara.x, mascara.y - mascara.height / 2)
        _, abajo = a_material(mascara.x, mascara.y + mascara.height / 2)
        caja = (cx, cy, abs(derecha - izquierda), abs(abajo - arriba))

        desde, hasta = clip.source_time(t), clip.source_time(clip.end - 1e-3)
        self.statusBar().showMessage("Siguiendo el objeto…")
        QApplication.processEvents()
        try:
            filas = track(clip.source, min(desde, hasta), max(desde, hasta), caja)
        except Exception as error:
            self.statusBar().showMessage(f"No se pudo seguir el objeto: {error}", 6000)
            return 0
        puntos = seguir.samples(clip, filas, local, self.sequence.fps, fuente, cuadro)
        hechos = (seguir.apply_to_item(destino, clip, puntos) if target == "texto"
                  else seguir.apply_to_mask(clip, puntos))
        if not hechos:
            self.statusBar().showMessage("No se pudo seguir el objeto.", 4000)
            return 0
        self._commit("El texto sigue al objeto" if target == "texto" else "Seguir con la máscara")
        self._sync_panels(t)
        perdidos = int((filas[:, 3] < LOST).sum()) if len(filas) else 0
        aviso = f"{hechos} keyframes siguiendo al objeto."
        if perdidos:
            aviso += f" Se perdió en {perdidos} cuadros: revísalos en el editor de keyframes."
        self.statusBar().showMessage(aviso, 8000)
        return hechos

    def remove_silences(self, threshold_db: float = -40.0, min_duration: float = 0.5) -> int:
        """Corta los silencios del clip y cierra los huecos, con su enlazado."""
        from vortex_studio.media.silence import silent_ranges
        from vortex_studio.model.cuts import CutRanges, timeline_ranges

        item = self._file_clip_at_playhead()
        if item is None:
            self.statusBar().showMessage("Selecciona el clip al que le quieres quitar los silencios.",
                                         4000)
            return 0
        if not self._can_edit(item):
            return 0
        tramos = timeline_ranges(item, silent_ranges(item.source, threshold_db, min_duration))
        if not tramos:
            self.statusBar().showMessage(
                f"No hay silencios de más de {min_duration:g} s que cortar en el clip.", 5000)
            return 0
        comando = CutRanges(item=item, ranges=tramos, name="Quitar silencios")
        if not self._run(comando):
            return 0
        self._fit_zoom()
        self.statusBar().showMessage(
            f"Se quitaron {comando.count} silencio{'s' if comando.count != 1 else ''} "
            f"({comando.removed:.1f} s).", 6000)
        return comando.count

    def detect_scenes(self, split: bool = True, sensitivity: float = 50.0) -> int:
        """Busca los cortes dentro del clip y lo divide o pone marcadores ahí."""
        from vortex_studio.media.scenes import cuts, scores

        item = self._file_clip_at_playhead()
        if item is None:
            self.statusBar().showMessage("Selecciona el clip donde buscar escenas.", 4000)
            return 0
        if split and not self._can_edit(item):
            return 0
        if timeremap.is_remapped(item) or item.speed <= 0:
            self.statusBar().showMessage("No se buscan escenas en un clip remapeado o congelado.",
                                         5000)
            return 0
        self.statusBar().showMessage("Buscando cambios de escena…")
        QApplication.processEvents()
        try:
            datos = scores(item.source)
        except Exception as error:
            self.statusBar().showMessage(f"No se pudieron buscar escenas: {error}", 6000)
            return 0
        fin = item.in_point + item.duration * item.speed
        tiempos = [self.sequence.snap_to_frame(item.start + (c - item.in_point) / item.speed)
                   for c in cuts(datos, sensitivity) if item.in_point + 1e-3 < c < fin - 1e-3]
        tiempos = [x for x in tiempos if item.start + 1e-6 < x < item.end - 1e-6]
        if not tiempos:
            self.statusBar().showMessage("No se encontraron cambios de escena en el clip.", 5000)
            return 0
        if split:
            for momento in sorted(tiempos, reverse=True):
                Split(items=[item], time=momento).apply(self.sequence)
            self._commit("Dividir por escenas")
        else:
            for momento in tiempos:
                self.sequence.add_marker(momento, name="Escena")
            self._commit("Marcar escenas")
        self.statusBar().showMessage(f"{len(tiempos)} cambio{'s' if len(tiempos) != 1 else ''} "
                                     f"de escena.", 5000)
        return len(tiempos)

    # --- multicámara -------------------------------------------------------------

    def create_multicam(self, paths=None, method: str = "audio"):
        """Arma la multicámara con esos archivos y la mete en el playhead."""
        from vortex_studio.media.sync import audio_offset, timecode_seconds

        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(self, "Cámaras de la misma toma", "",
                                                    MEDIA_FILTER)
        rutas = [Path(p) for p in paths or []]
        if len(rutas) < 2:
            self.statusBar().showMessage("Elige al menos dos cámaras de la misma toma.", 5000)
            return None
        infos = []
        for ruta in rutas:
            try:
                info = self._media_info(ruta)
            except Exception:
                info = None
            if info is None or not info.has_video:
                self.statusBar().showMessage(f"{ruta.name} no es un video que se pueda usar.", 5000)
                return None
            infos.append(info)

        metodo, desfases, dudosas = method, [0.0], []
        if method == "timecode":
            codigos = [timecode_seconds(r) for r in rutas]
            if any(c is None for c in codigos):
                metodo = "audio"            # sin código de tiempo, por el audio
            else:
                desfases = [c - codigos[0] for c in codigos]
        if metodo == "audio":
            desfases = [0.0]
            for ruta in rutas[1:]:
                desfase, confianza = audio_offset(rutas[0], ruta)
                desfases.append(desfase)
                if confianza < 5:
                    dudosas.append(ruta.name)

        pista = self._free_track("video", last=True)
        if pista is None:
            self._locked_notice("video")
            return None
        referencia = infos[0]
        angulos = [multicam.Angle(r, d, i.duration, i.has_audio, f"Cámara {n + 1}")
                   for n, (r, d, i) in enumerate(zip(rutas, desfases, infos))]
        multi = multicam.build(angulos, referencia.width or self.sequence.width,
                               referencia.height or self.sequence.height,
                               referencia.fps or self.sequence.fps,
                               name=f"Multicámara {len(self.project.sequences)}")
        self.project.sequences.append(multi)
        self._made_sequences.add(multi.id)
        if all(not t.clips for t in self.sequence.tracks):
            self.sequence.width, self.sequence.height = multi.width, multi.height
            self.sequence.fps = multi.fps
            self.preview.set_canvas(multi.width, multi.height)

        clip = multicam.MulticamClip(source=Path(""), start=self.timeline.playhead,
                                     duration=multi.duration, sequence_id=multi.id,
                                     name=multi.name)
        overwrite(pista, clip)
        pista.add(clip)
        self.timeline.select(clip)
        self._fit_zoom()
        self._commit("Multicámara", creates={multi.id})
        aviso = f"Multicámara de {len(rutas)} cámaras, sincronizada por " \
                f"{'código de tiempo' if metodo == 'timecode' else 'audio'}. Corta con 1 a 4."
        if dudosas:
            aviso += f" Revisa la sincronía de: {', '.join(dudosas)}."
        self.statusBar().showMessage(aviso, 8000)
        return clip

    def switch_angle(self, index: int) -> bool:
        """Corta a esa cámara en el playhead, en el clip multicámara que haya ahí."""
        t = self.timeline.playhead
        clip = next((c for pista in self.sequence.visible_video_tracks()
                     for c in pista.items_at(t) if isinstance(c, multicam.MulticamClip)), None)
        if clip is None:
            self.statusBar().showMessage("No hay un clip multicámara en el playhead.", 4000)
            return False
        cuantas = multicam.angle_count(self.project.sequence_by_id(clip.sequence_id))
        if not 0 <= index < cuantas:
            self.statusBar().showMessage(f"La multicámara tiene {cuantas} cámaras.", 4000)
            return False
        if not self._can_edit(clip):
            return False
        multicam.cut_to(clip, t - clip.start, index)
        self._commit(f"Cámara {index + 1}")
        return True

    def set_dissolve(self, seconds: float, kind: str | None = None,
                     direction: str | None = None) -> None:
        """Pone una transición con el clip de la izquierda: cruzada, o
        pasando por negro o por blanco."""
        item = self.timeline.selected or self.sequence.top_clip_at(self.timeline.playhead)
        if not isinstance(item, Clip) or not self._can_edit(item):
            return

        track = self._track_of(item)
        anterior = track.before(item) if track else None
        if anterior is None:
            # Aviso en la barra, no en un diálogo: un modal para esto
            # interrumpe el trabajo por algo que se corrige solo moviendo
            # el clip, y además vuelve la función imposible de probar.
            if seconds > 0:
                self.statusBar().showMessage(
                    "La transición necesita otro clip pegado a la izquierda.", 4000)
            return

        # No puede durar más que la mitad de ninguno de los dos, o el cruce
        # se saldría del material disponible.
        tope = min(item.duration, anterior.duration)
        item.dissolve = min(seconds, tope)
        if kind is not None:
            item.transition = kind
        if direction is not None or kind is not None:
            item.transition_dir = valid_direction(item.transition, direction or "")
        nombres = {CROSS: "Transición", DIP_BLACK: "Fundido a negro",
                   DIP_WHITE: "Fundido a blanco"}
        self._commit("Quitar transición" if seconds <= 0
                     else nombres.get(item.transition, "Transición"))

    def key_all_transform(self) -> None:
        """Clava un keyframe de las cinco propiedades donde está el playhead.

        Es el gesto que más se repite al animar: fijar el estado de partida
        antes de mover el playhead y cambiar algo.
        """
        item = self.timeline.selected or self.sequence.top_clip_at(self.timeline.playhead)
        if not isinstance(item, Clip) or not self._can_edit(item):
            return

        local = item.local(self.timeline.playhead)
        for prop in PROPS:
            item.transform.set_key(prop, local, item.transform.at(prop, local))

        self._commit("Keyframe de todo")
        self._sync_panels(self.timeline.playhead)

    def clear_transform_keys(self) -> None:
        item = self.timeline.selected or self.sequence.top_clip_at(self.timeline.playhead)
        if not isinstance(item, Clip) or not item.transform.keys or not self._can_edit(item):
            return
        item.transform.clear_keys()
        self._commit("Quitar animación")
        self._sync_panels(self.timeline.playhead)

    def freeze_frame(self) -> None:
        """Mete 2 segundos del cuadro actual congelado, y el resto se recorre.

        Se parte el clip en el playhead, se inserta un pedazo con velocidad
        cero y lo que sigue se corre 2 segundos, en su pista y en la de su
        audio enlazado (que queda en silencio bajo el congelado). Antes el
        congelado reemplazaba el resto del clip: se perdía el material y el
        audio seguía sonando sin imagen.
        """
        t = self.timeline.playhead
        seleccion = self.timeline.selected
        clip = (seleccion if isinstance(seleccion, Clip) and seleccion.contains(t)
                else self.sequence.top_clip_at(t))
        if clip is None or not self._can_edit(clip):
            return

        largo = 2.0
        grupo = [c for c in self.sequence.with_linked([clip])
                 if c.contains(t) and not getattr(self._track_of(c), "locked", True)]
        congelado = None
        for item in grupo:
            pista = self._track_of(item)
            resto = split_item(self.sequence, item, t)
            if resto is None:
                continue
            for otro in pista.clips:
                if otro.start >= t - 1e-9:
                    otro.start += largo
            if item is clip:
                # Sin enlace a propósito: el cuadro congelado es solo imagen.
                congelado = copy.deepcopy(resto)
                congelado.uid = uuid.uuid4().hex[:12]
                congelado.start = t
                congelado.duration = largo
                congelado.speed = 0.0       # el tiempo del archivo deja de avanzar
                congelado.link = ""
                congelado.fade_in = congelado.fade_out = 0.0
                congelado.markers = []
                congelado.anim = {}
                pista.add(congelado)
            pista.clips.sort(key=lambda c: c.start)
        if congelado is not None:
            self.timeline.select(congelado)
        self._fit_zoom()
        self._commit("Congelar cuadro")

    # --- capa: fusión, máscara y cuadro dentro de cuadro --------------------

    def _layer_target(self):
        """La capa sobre la que actúan los comandos de Capa.

        Lo seleccionado si se puede pintar, y si no el video que esté bajo
        el playhead. Un clip de una pista de audio no cuenta: no hay nada
        que tapar ni con qué fusionar.
        """
        item = self.timeline.selected
        if isinstance(item, ImageOverlay):
            return item
        if isinstance(item, Clip):
            pista = self._track_of(item)
            if pista is not None and pista.kind == "audio":
                return None
            return item
        return self.sequence.top_clip_at(self.timeline.playhead)

    def set_blend(self, nombre: str) -> None:
        item = self._layer_target()
        if item is None or nombre not in BLENDS:
            return
        item.blend = nombre
        self._commit(f"Fusión: {nombre.lower()}")
        self._sync_panels(self.timeline.playhead)

        if nombre != "Normal" and len(self.sequence.video_stack_at(
                self.timeline.playhead)) < 2:
            self.statusBar().showMessage(
                "Un modo de fusión mezcla con la pista de abajo, y ahí no "
                "hay nada todavía.", 6000)

    def set_mask_shape(self, nombre: str) -> None:
        item = self._layer_target()
        if item is None or nombre not in SHAPES:
            return
        item.mask.shape = nombre
        self._commit("Quitar máscara" if nombre == "Ninguna"
                     else f"Máscara: {nombre.lower()}")
        self._sync_panels(self.timeline.playhead)
        self.panel.show_page(self.mask_panel)

    def invert_mask(self) -> None:
        item = self._layer_target()
        if item is None or item.mask.is_off:
            return
        item.mask.invert = not item.mask.invert
        self._commit("Invertir máscara")
        self._sync_panels(self.timeline.playhead)

    def picture_in_picture(self) -> None:
        """Encoge la capa y la manda a la esquina de arriba a la derecha.

        Con el apilado de pistas esto ya se podía armar a mano en el panel
        Transformar, pero nadie lo iba a descubrir. Un comando que lo deja
        hecho es lo que vuelve visible que V1 y V2 ahora se ven las dos.
        """
        item = self._layer_target()
        if not isinstance(item, Clip):
            return

        item.transform.clear_keys()
        item.transform.scale = 0.34
        item.transform.x, item.transform.y = 0.30, -0.30
        self._commit("Cuadro dentro de cuadro")
        self._sync_panels(self.timeline.playhead)
        self._render(self.timeline.playhead)

        if len(self.sequence.video_stack_at(self.timeline.playhead)) < 2:
            self.statusBar().showMessage(
                "Listo. Pon el video de fondo en la pista de abajo para que "
                "se vea detrás.", 6000)

    def set_fit(self, modo: str) -> None:
        """Cómo cae el material en el cuadro: ajustar, rellenar o estirar."""
        item = self._layer_target()
        if not isinstance(item, Clip) or modo not in FIT_MODES:
            return
        item.transform.fit = modo
        self._commit(f"Encuadre: {modo.lower()}")
        self._sync_panels(self.timeline.playhead)

    def reframe_all(self, modo: str = FILL) -> None:
        """Todos los clips de video con el mismo encuadre.

        Es el gesto de pasar un horizontal a vertical: se cambia el formato
        de la secuencia y se rellena el cuadro con todo, sin clip por clip.
        """
        clips = [c for t in self.sequence.video_tracks() if not t.locked
                 for c in t.clips if isinstance(c, Clip)]
        cambiados = [c for c in clips if c.transform.fit != modo]
        for clip in cambiados:
            clip.transform.fit = modo
        if cambiados:
            self._commit(f"Encuadre de todo: {modo.lower()}")
            self._sync_panels(self.timeline.playhead)

    def fill_frame(self) -> None:
        """Regresa la capa a llenar el cuadro. El deshacer del anterior."""
        item = self._layer_target()
        if not isinstance(item, Clip):
            return
        item.transform.reset()
        self._commit("Llenar el cuadro")
        self._sync_panels(self.timeline.playhead)
        self._render(self.timeline.playhead)

    def delete_selected(self) -> None:
        if self._pen_key("delete"):
            return          # Supr con un vértice de máscara elegido: borra el vértice, no el clip
        items = self.timeline.selected_items(with_links=False)
        if not items:
            self.delete_gap()       # sin clips elegidos, Supr cierra el hueco seleccionado
            return
        if self._run(Delete(items=items, with_links=not self.timeline.ignore_link)):
            self.timeline.select(None)
        else:
            self.statusBar().showMessage("Está en una pista bloqueada.", 4000)

    def ripple_delete(self) -> None:
        """Borra y recorre lo que sigue en esa pista, para no dejar hueco."""
        item = self.timeline.selected
        if item is None:
            self.delete_gap()
            return
        if self._run(RippleDelete(item=item, with_links=not self.timeline.ignore_link)):
            self.timeline.select(None)

    # --- portapapeles y enlace --------------------------------------------

    def _select_many(self, items: list) -> None:
        if not items:
            return
        self.timeline.select(items[0])
        self.timeline.extra = list(items[1:])
        self.timeline.update()

    def copy_selected(self) -> int:
        """Copia lo seleccionado —con su enlazado— para pegarlo después."""
        items = self.timeline.selected_items(with_links=False)
        if not items:
            self.statusBar().showMessage("Selecciona algo para copiar.", 3000)
            return 0
        self._clipboard = copy_items(self.sequence, items,
                                     with_links=not self.timeline.ignore_link)
        n = len(self._clipboard)
        self.statusBar().showMessage(f"Copiado: {n} elemento{'s' if n != 1 else ''}.", 3000)
        return n

    def cut_to_clipboard(self) -> None:
        if not self.copy_selected():
            return
        items = self.timeline.selected_items(with_links=False)
        if self._run(Delete(items=items, with_links=not self.timeline.ignore_link,
                            name="Cortar")):
            self.timeline.select(None)

    def paste(self) -> None:
        """Pega en el playhead, cada cosa en su pista, y deja el playhead al final.

        Así, pegar varias veces seguidas pone las copias una detrás de otra,
        que es lo que hace Premiere.
        """
        if not self._clipboard:
            self.statusBar().showMessage("No hay nada copiado.", 3000)
            return
        # Pegar una anidada dentro de sí misma (o de quien la contiene) se
        # colaba por aquí: Insertar secuencia sí lo revisaba, pegar no. Y lo
        # apartado también cuenta: pegar una anidada cuyo «Anidar» se deshizo
        # la regresa al proyecto (ver `_reclaim_set_aside`), y fuera de él la
        # revisión no veía lo que tiene adentro.
        alcance = SimpleNamespace(sequences=[*self.project.sequences, *self._set_aside.values()])
        for entrada in self._clipboard:
            ident = (entrada.get("data") or {}).get("sequence_id") or ""
            if ident and would_cycle(alcance, self.sequence.id, ident):
                self.statusBar().showMessage(
                    "No se puede pegar aquí: la secuencia quedaría dentro de sí misma.", 6000)
                return
        comando = Paste(entries=self._clipboard, time=self.timeline.playhead)
        if not self._run(comando):
            self.statusBar().showMessage("No hay una pista libre donde pegarlo.", 4000)
            return
        self._select_many(comando.created)
        self._fit_zoom()
        self._scrubbed(max(c.end for c in comando.created))

    def paste_insert(self) -> None:
        """Ctrl+Shift+V: pega en el playhead empujando lo de después (sync lock)."""
        if not self._clipboard:
            self.statusBar().showMessage("No hay nada copiado.", 3000)
            return
        t = self.timeline.playhead
        largo = max((float(e.get("offset", 0.0)) + float((e.get("data") or {}).get("duration") or 0.0)
                     for e in self._clipboard), default=0.0)
        if largo <= 0:
            self.paste()
            return
        from vortex_studio.model import trims
        from vortex_studio.model.commands import head_state, restore_head
        # Si al final no cabe, todo vuelve como estaba: las listas de cada
        # pista (los cortes agregan clips) y los tiempos de cada clip.
        listas = [(track, list(track.clips)) for track in self.sequence.tracks]
        estados = [(c, head_state(c)) for track in self.sequence.tracks for c in track.clips]
        for track in trims.targeted(self.sequence) or self.sequence.tracks:
            if track.locked:
                continue
            for item in list(track.items_at(t)):
                if item.start < t - 1e-6:
                    Split(items=[item], time=t, name="Cortar", with_links=False).apply(self.sequence)
        trims.shift_after(self.sequence, t - 1e-6, largo)
        comando = Paste(entries=self._clipboard, time=t)
        if not comando.apply(self.sequence):
            for track, lista in listas:
                track.clips = lista
            for clip, estado in estados:
                restore_head(clip, estado)
            self.statusBar().showMessage("No hay una pista libre donde pegarlo.", 4000)
            self._refresh()
            return
        self._commit("Pegar e insertar")
        self._select_many(comando.created)
        self._scrubbed(max(c.end for c in comando.created))

    def clipboard_source(self):
        """El elemento principal de lo copiado, reconstruido."""
        if not self._clipboard:
            return None
        return item_from_dict(self._clipboard[0]["data"])

    def paste_attributes(self) -> None:
        source = self.clipboard_source()
        if source is None:
            self.statusBar().showMessage("Primero copia el clip del que quieres los ajustes.",
                                         4000)
            return
        dialogo = PasteAttributesDialog(self, source)
        if dialogo.exec() == QDialog.Accepted:
            self.paste_attributes_with(dialogo.groups())

    def paste_attributes_with(self, groups) -> bool:
        source = self.clipboard_source()
        targets = self.timeline.selected_items(with_links=False)
        if not targets:
            debajo = self.sequence.top_clip_at(self.timeline.playhead)
            targets = [debajo] if debajo else []
        if source is None or not targets or not groups:
            return False
        hecho = self._run(PasteAttributes(source=source, targets=targets, groups=tuple(groups)))
        if hecho:
            self._fit_zoom()
            self._sync_panels(self.timeline.playhead)
        return hecho

    def toggle_link(self) -> None:
        """Ctrl+L: desenlaza si algo está enlazado; si no, enlaza lo seleccionado."""
        items = self.timeline.selected_items(with_links=False)
        if not items:
            return
        if any(getattr(i, "link", "") for i in items):
            self._run(Unlink(items=items))
        elif not self._run(Link(items=items)):
            self.statusBar().showMessage(
                "Para enlazar, selecciona con Ctrl+clic un video y un audio.", 5000)

    # --- pistas -----------------------------------------------------------

    def set_track_flag(self, track, nombre: str, valor: bool) -> None:
        if getattr(track, nombre) == valor:
            return
        setattr(track, nombre, valor)
        self._track_toggled(track, nombre)

    def _track_toggled(self, track, nombre: str) -> None:
        """Un interruptor de pista cambió. Entra al historial y se oye al momento."""
        etiqueta = TRACK_FLAG_LABELS.get((nombre, getattr(track, nombre)), "Pista {}")
        if track.locked and self.timeline.selected is not None and \
                self._track_of(self.timeline.selected) is track:
            self.timeline.select(None)
        self._commit(etiqueta.format(track.name))
        if self._playing and track.kind == "audio":
            # La mezcla se arma al dar play: hay que rearmarla para que el
            # silencio o el solo se oigan sin detener la reproducción.
            origen = self.timeline.playhead
            self._pause()
            self._seek(origen)
            self._play()

    def _run(self, command) -> bool:
        """Aplica un comando de `model/commands.py` y lo registra con su nombre."""
        if not command.apply(self.sequence):
            return False
        self._commit(command.name)
        return True

    def _source_duration(self, clip) -> float | None:
        """Cuánto dura el archivo del clip, del caché de sondeos."""
        try:
            return self._media_info(clip.source).duration or None
        except Exception:
            return None

    def slip_selected(self, frames: int) -> None:
        """Desliza el contenido del clip seleccionado, de cuadro en cuadro.

        Un cuadro de la secuencia, contado en tiempo de archivo: en un clip a
        2× cada paso recorre dos cuadros del original, igual que al verlo.
        """
        clip = self.timeline.selected
        if not isinstance(clip, Clip):
            self.statusBar().showMessage("Selecciona un clip de video o de audio.", 4000)
            return

        delta = frames * self.sequence.frame_duration * max(clip.speed, 0.0)
        comando = Slip(clip=clip, delta=delta, source_duration=self._source_duration(clip))
        if self._run(comando):
            self.statusBar().showMessage(
                f"Entrada en {timecode(clip.in_point, self.sequence.fps)}", 3000)
        else:
            lado = "antes" if frames < 0 else "después"
            self.statusBar().showMessage(f"No hay más material {lado}.", 4000)

    # --- marcadores de clip ------------------------------------------------

    def add_marker_to_clip(self, name: str = "") -> Marker | None:
        """Marcador dentro del clip seleccionado, donde está el playhead.

        Viaja con el clip: si lo mueves, el marcador va con él.
        """
        name = name if isinstance(name, str) else ""     # ver `add_marker`
        t = self.timeline.playhead
        item = self.timeline.selected or self.sequence.top_clip_at(t)
        if item is None or not hasattr(item, "markers") or not item.contains(t):
            self.statusBar().showMessage(
                "El playhead tiene que estar sobre el clip seleccionado.", 4000)
            return None
        local = round(t - item.start, 6)
        medio = self.sequence.frame_duration / 2
        item.markers = [m for m in item.markers if abs(m.time - local) > medio]
        marcador = Marker(time=local, name=name)
        item.markers.append(marcador)
        item.markers.sort(key=lambda m: m.time)
        self._commit("Marcador en el clip")
        return marcador

    def edit_marker(self, marker, owner=None) -> None:
        """Abre el marcador para ponerle nombre, nota y color."""
        if not isinstance(marker.name, str):
            marker.name = ""        # los guardados con la 0.1.0b2 traen False
        dialogo = MarkerDialog(self, marker, owner.name if owner is not None else "")
        resultado = dialogo.exec()
        if resultado == MarkerDialog.DELETE:
            self.delete_marker(marker, owner)
        elif resultado == QDialog.Accepted:
            self.update_marker(marker, owner, **dialogo.values())

    def update_marker(self, marker, owner=None, name: str = "", note: str = "",
                      color: str | None = None) -> None:
        marker.name, marker.note = name, note
        if color:
            marker.color = color
        self._commit("Editar marcador")

    def delete_marker(self, marker, owner=None) -> None:
        lista = owner.markers if owner is not None else self.sequence.markers
        quedan = [m for m in lista if m is not marker]
        if len(quedan) == len(lista):
            return
        if owner is not None:
            owner.markers = quedan
        else:
            self.sequence.markers = quedan
        self._commit("Borrar marcador")

    def _selected(self, item) -> None:
        """Al seleccionar en el timeline, los paneles siguen la selección."""
        self._follow_selection(item)

        # La pestaña de Máscara se apaga si lo seleccionado no se pinta. Se
        # hace aquí y no solo al mover el playhead porque si no, seleccionar
        # un clip de audio dejaba la pestaña encendida con el panel vacío —
        # y una pestaña encendida que no hace nada parece un programa roto.
        self.panel.set_enabled(self.mask_panel,
                               self.mask_panel.target is not None)

    def _follow_selection(self, item) -> None:
        if item is None:
            # Sin esto los paneles seguían editando el clip recién borrado:
            # no cambiaba nada en el timeline y sí ensuciaba el historial.
            self._sync_panels(self.timeline.playhead)
            return
        if isinstance(item, AdjustmentLayer):
            self.color_panel.set_target(item.color, item.name)
            self.mask_panel.set_target(item)
            self.panel.set_enabled(self.color_panel, True)
            if not self.panel.current_is(self.color_panel, self.mask_panel):
                self.panel.show_page(self.color_panel)
            return
        if isinstance(item, Title):
            self._title = item
            self.text_panel.set_titles(self._titles_in_track(), item)
            self.panel.show_page(self.text_panel)
        elif isinstance(item, ImageOverlay):
            self.image_panel.set_target(item)
            self.mask_panel.set_target(item)
            if not self.panel.current_is(self.mask_panel):
                self.panel.show_page(self.image_panel)
        elif isinstance(item, Clip):
            track = self._track_of(item)
            es_audio = bool(track and track.kind == "audio")
            self.clip_panel.set_target(item, es_audio)
            self.transform_panel.set_target(None if es_audio else item,
                                            item.local(self.timeline.playhead))
            self.color_panel.set_target(item.color, item.name)
            self.mask_panel.set_target(None if es_audio else item)
            self.effects_panel.set_target(None if es_audio else item)
            self.audio_panel.set_target(item if es_audio else None,
                                        track if es_audio else None, self.sequence)
            self.essential_panel.set_target(item if es_audio else None)
            self.panel.set_enabled(self.audio_panel, es_audio)
            self.panel.set_enabled(self.transform_panel, not es_audio)
            self.panel.set_enabled(self.effects_panel, not es_audio)

            # Solo se cambia de pestaña si la de ahora no aplica al clip. Si
            # el usuario ya estaba en Color o en Transformar, se respeta:
            # arrancarle la pestaña de abajo cada vez que selecciona algo es
            # de las cosas que más estorban de un editor.
            aplica = [self.clip_panel] + ([self.audio_panel] if es_audio else [])
            if not es_audio:
                aplica += [self.transform_panel, self.color_panel, self.mask_panel,
                           self.effects_panel]
            if not self.panel.current_is(*aplica):
                self.panel.show_page(self.clip_panel if es_audio
                                     else self.transform_panel)

    def _titles_in_track(self) -> list[Title]:
        return [c for track in self.sequence.text_tracks() for c in track.clips]

    # --- texto ------------------------------------------------------------

    def add_title(self, anchor: str = "Subtítulo") -> None:
        track = self._free_track("texto")     # T1, si no está bloqueada
        if track is None:
            self._locked_notice("texto")
            return
        x, y = ANCHORS.get(anchor, ANCHORS["Subtítulo"])

        title = Title(start=self.timeline.playhead, duration=DEFAULT_TITLE_SECONDS,
                      text="Texto nuevo", x=x, y=y, align=align_for_anchor(anchor))
        track.add(title)
        self._title = title

        self.timeline.select(title)
        self._commit("Insertar texto")
        self._sync_panels(self.timeline.playhead)
        self.panel.show()
        self.panel.show_page(self.text_panel)

    # --- scopes -------------------------------------------------------------

    def scope_image(self, width: int = 320):
        """El cuadro de ahora, chico, para los scopes. Nunca espera al decodificador:
        usa lo que el preview ya tiene."""
        from vortex_studio.ui.compositor import compose

        if self.preview.is_empty:
            return None
        alto = max(2, round(width * self.sequence.height / max(1, self.sequence.width)))
        return compose(width, alto, self.preview._layers, self.preview._overlays,
                       self.preview._titles, self.preview._time)

    def show_scopes(self) -> None:
        self.scopes.show()
        self.scopes.raise_()
        self.scopes.submit(self.scope_image())

    # --- subtítulos ---------------------------------------------------------

    def import_subtitles(self, path=None) -> int:
        """Cada subtítulo del archivo entra como un texto en la posición de subtítulo.

        Van a la primera pista de texto que esté libre en todo el tramo; si
        ninguna lo está, se crea otra arriba. Así importar nunca pisa los
        títulos que ya estaban.
        """
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Importar subtítulos", "",
                                                  "Subtítulos (*.srt *.vtt)")
            if not path:
                return 0
        try:
            cues = subtitles.read_file(path)
        except OSError as error:
            self.statusBar().showMessage(f"No se pudo leer {Path(path).name}: {error}", 6000)
            return 0
        if not cues:
            self.statusBar().showMessage(f"{Path(path).name} no trae subtítulos válidos.", 6000)
            return 0

        inicio, fin = cues[0].start, max(c.end for c in cues)
        pista = next((p for p in self.sequence.text_tracks() if not p.locked and
                      all(c.end <= inicio + 1e-9 or c.start >= fin - 1e-9 for c in p.clips)),
                     None)
        if pista is None:
            pista = Track(f"T{len(self.sequence.text_tracks()) + 1}", kind="texto")
            self.sequence.tracks.insert(0, pista)
            self.timeline.refresh()

        x, y = ANCHORS["Subtítulo"]
        for cue in cues:
            pista.add(Title(start=cue.start, duration=cue.end - cue.start, text=cue.text,
                            x=x, y=y, size=0.06, bold=False))
        self._fit_zoom()
        self._commit("Importar subtítulos")
        self.statusBar().showMessage(f"{len(cues)} subtítulos en {pista.name}.", 5000)
        return len(cues)

    def export_subtitles(self, path=None):
        """Escribe los textos de las pistas visibles como SRT o VTT."""
        textos = sorted((t for p in self.sequence.text_tracks() if p.enabled
                         for t in p.clips if isinstance(t, Title) and t.text.strip()),
                        key=lambda t: t.start)
        if not textos:
            self.statusBar().showMessage("No hay ningún texto que exportar.", 5000)
            return None
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Exportar subtítulos", "subtitulos.srt",
                                                  "SRT (*.srt);;WebVTT (*.vtt)")
            if not path:
                return None
        ruta = subtitles.write_file(path, [subtitles.Cue(t.start, t.end, t.text) for t in textos])
        self.statusBar().showMessage(f"{len(textos)} subtítulos en {ruta.name}.", 5000)
        return ruta

    # --- secuencias anidadas ---------------------------------------------------

    def _project_snapshot(self):
        """Todas las secuencias en datos planos, con su firma. Una vez por edición.

        Es lo que se le manda al hilo del decodificador para componer una
        anidada: datos congelados, nunca los objetos que se están editando.
        """
        if self._snapshot_memo is not None and self._snapshot_memo[0] == self._edit_serial:
            return self._snapshot_memo[1:]
        import hashlib
        import json

        datos = {s.id: sequence_to_dict(s) for s in self.project.sequences}
        firma = hashlib.sha1(json.dumps(datos, sort_keys=True, default=str)
                             .encode("utf-8")).hexdigest()[:12]
        self._snapshot_memo = (self._edit_serial, datos, firma, dict(self.project.media))
        return datos, firma, self._snapshot_memo[3]

    def _nested_frame_job(self, job):
        """Compone un cuadro de secuencia anidada. Corre en el hilo del decodificador."""
        from vortex_studio.model.serialize import sequence_from_dict
        from vortex_studio.media.color import ColorProcessor
        from vortex_studio.ui.renderer import color_frame, image_to_rgb_frame

        datos, firma, ident, medios, *resto = job.nested
        angulo = resto[0] if resto else None
        entrada = self._nested_workers.get(firma)
        if entrada is None:
            for vieja in self._nested_workers.values():
                for render in vieja[1].values():
                    render.close()
            self._nested_workers.clear()
            secuencias = {i: sequence_from_dict(d) for i, d in datos.items()}
            entrada = self._nested_workers[firma] = (secuencias, {}, ColorProcessor())
        secuencias, renders, procesador = entrada
        hija = secuencias.get(ident)
        if hija is None:
            return None
        render = renders.get((ident, angulo))
        if render is None:
            vista = multicam.angle_view(hija, angulo) if angulo is not None else hija
            render = renders[(ident, angulo)] = SequenceRenderer(vista, dict(medios),
                                                                 resolve=secuencias.get)
        # La resolución de reproducción también vale aquí: se compone chico.
        escala = max(1, job.scale)
        imagen = render.compose(job.time, max(2, hija.width // escala),
                                max(2, hija.height // escala))
        return color_frame(image_to_rgb_frame(imagen), job.adjust, procesador)

    def new_sequence(self):
        nueva = Sequence.default()
        nueva.name = f"Secuencia {len(self.project.sequences) + 1}"
        nueva.width, nueva.height, nueva.fps = (self.sequence.width, self.sequence.height,
                                                self.sequence.fps)
        self.project.sequences.append(nueva)
        self._dirty = True
        self.switch_sequence(nueva.id)
        return nueva

    def switch_sequence(self, ident: str) -> bool:
        """Edita otra secuencia del proyecto, cada una con su propio deshacer."""
        destino = self.project.sequence_by_id(ident)
        if destino is None or destino is self.sequence:
            return False
        self._flush()
        self._pause()
        # El historial se guarda por secuencia: antes, ir a otra y volver
        # dejaba sin deshacer todo lo que llevabas hecho.
        self._histories[self.sequence.id] = self.history
        self.project.active_id = ident
        previo = self._histories.get(ident)
        # Un objeto por secuencia: reusar el mismo y reiniciarlo borraba
        # también el de la secuencia que se acababa de guardar.
        self.history = previo if previo is not None else self._new_history()
        self._adopt(destino, reset_history=previo is None)
        self._update_title()
        self.statusBar().showMessage(f"Editando «{destino.name}».", 4000)
        return True

    def open_nested(self, clip) -> bool:
        return isinstance(clip, NestedClip) and self.switch_sequence(clip.sequence_id)

    def insert_sequence(self, ident: str):
        """Mete otra secuencia como clip en el playhead, si no hace ciclo."""
        hija = self.project.sequence_by_id(ident)
        if hija is None:
            return None
        if would_cycle(self.project, self.sequence.id, ident):
            self.statusBar().showMessage(
                f"No se puede: meter «{hija.name}» aquí haría un ciclo.", 6000)
            return None
        if hija.duration <= 0:
            self.statusBar().showMessage(f"«{hija.name}» está vacía.", 4000)
            return None
        pista = next((p for p in reversed(self.sequence.video_tracks()) if not p.locked), None)
        if pista is None:
            return None
        anidada = NestedClip(source=Path(""), start=self.timeline.playhead,
                             duration=hija.duration, sequence_id=ident, name=hija.name)
        overwrite(pista, anidada)
        pista.add(anidada)
        self.timeline.select(anidada)
        self._fit_zoom()
        self._commit("Insertar secuencia")
        return anidada

    def nest_selection(self):
        """Mete lo seleccionado en una secuencia nueva y deja un clip en su lugar.

        Cada elemento conserva su pista y su distancia; la anidada cae en la
        pista de video más alta que tenía la selección.
        """
        items = self.timeline.selected_items(with_links=not self.timeline.ignore_link)
        items = [i for i in items if self._track_of(i) is not None
                 and not self._track_of(i).locked]
        if not items:
            self.statusBar().showMessage("Selecciona lo que quieres anidar.", 4000)
            return None

        madre = self.sequence
        inicio = min(i.start for i in items)
        fin = max(i.end for i in items)
        hija = Sequence.default()
        hija.name = f"Anidada {len(self.project.sequences)}"
        hija.width, hija.height, hija.fps = madre.width, madre.height, madre.fps
        por_nombre = {t.name: t for t in hija.tracks}

        destino = None
        for item in items:
            pista = self._track_of(item)
            copia_pista = por_nombre.get(pista.name)
            if copia_pista is None or copia_pista.kind != pista.kind:
                copia_pista = Track(pista.name, kind=pista.kind)
                hija.tracks.append(copia_pista)
                por_nombre[pista.name] = copia_pista
            copia = copy.deepcopy(item)
            copia.start -= inicio
            copia_pista.add(copia)
            if pista.kind == "video" and (destino is None or madre.tracks.index(pista)
                                          < madre.tracks.index(destino)):
                destino = pista

        for item in items:
            pista = self._track_of(item)
            pista.clips = [c for c in pista.clips if c is not item]
        destino = destino or self._free_track("video", last=True)
        if destino is None:
            self.statusBar().showMessage("Todas las pistas de video están bloqueadas.", 4000)
            return None

        self.project.sequences.append(hija)
        self._made_sequences.add(hija.id)
        anidada = NestedClip(source=Path(""), start=inicio, duration=fin - inicio,
                             sequence_id=hija.id, name=hija.name)
        overwrite(destino, anidada)
        destino.add(anidada)
        self.timeline.select(anidada)
        self._commit("Anidar", creates={hija.id})
        return anidada

    def _fill_switch_menu(self) -> None:
        self._switch_menu.clear()
        for secuencia in self.project.sequences:
            accion = self._switch_menu.addAction(secuencia.name)
            accion.setCheckable(True)
            accion.setChecked(secuencia is self.sequence)
            accion.triggered.connect(lambda _=False, i=secuencia.id: self.switch_sequence(i))

    def _fill_insert_menu(self) -> None:
        self._insert_menu.clear()
        for secuencia in self.project.sequences:
            accion = self._insert_menu.addAction(secuencia.name)
            accion.setEnabled(not would_cycle(self.project, self.sequence.id, secuencia.id))
            accion.triggered.connect(lambda _=False, i=secuencia.id: self.insert_sequence(i))

    def add_adjustment_layer(self, seconds: float = 5.0) -> AdjustmentLayer | None:
        """Una capa de ajuste en V2, en el playhead, encima del material."""
        pista = next((p for p in self.sequence.video_tracks() if not p.locked), None)
        if pista is None:
            self.statusBar().showMessage("Todas las pistas de video están bloqueadas.", 4000)
            return None
        capa = AdjustmentLayer(start=self.timeline.playhead, duration=seconds)
        overwrite(pista, capa)
        pista.add(capa)
        self.timeline.select(capa)
        self._commit("Capa de ajuste")
        self._sync_panels(self.timeline.playhead)
        return capa

    def delete_title(self, title: Title | None) -> None:
        if title is None or not self._can_edit(title):
            return
        for track in self.sequence.text_tracks():
            if title in track.clips:
                track.clips.remove(title)
        self._title = None
        self._commit("Eliminar texto")
        self._sync_panels(self.timeline.playhead)

    def _text_changed(self) -> None:
        self._title = self.text_panel._title
        for track in self.sequence.text_tracks():
            track.clips.sort(key=lambda c: c.start)
        self._schedule("Editar texto")

    def _color_changed(self) -> None:
        self._schedule("Corregir color")

    # Cuentagotas y Auto de Lumetri: el panel pide, el monitor da el color.
    def _start_color_pick(self, tipo: str) -> None:
        self._pick_kind = tipo
        self.preview.set_pick_mode(True)

    def _color_picked(self, nx: float, ny: float) -> None:
        color = self.preview.sample_at(nx, ny)
        if color is not None:
            self.color_panel.apply_pick(getattr(self, "_pick_kind", "wb"), color)

    def _auto_color(self) -> None:
        import numpy as np

        imagen = self.preview.current_image()
        if imagen is None or imagen.isNull():
            return
        imagen = imagen.convertToFormat(imagen.Format.Format_RGB888)
        ancho, alto = imagen.width(), imagen.height()
        crudo = np.frombuffer(imagen.constBits(), dtype=np.uint8).reshape(
            alto, imagen.bytesPerLine())[:, :ancho * 3].reshape(alto, ancho, 3)
        self.color_panel.apply_auto(crudo.copy())

    def _clip_committed(self, etiqueta: str) -> None:
        """Los cambios pesados del panel de clip: velocidad y transición."""
        if etiqueta.startswith("__dissolve__"):
            self.set_dissolve(float(etiqueta.removeprefix("__dissolve__")))
            return
        if etiqueta.startswith("__speed__"):
            self._apply_speed(self.clip_panel._item,
                              float(etiqueta.removeprefix("__speed__")))
            return
        if etiqueta.startswith("__audio_mode__"):
            self._apply_audio_mode(self.clip_panel._item,
                                   etiqueta.removeprefix("__audio_mode__"))
            return
        self._fit_zoom()
        self._commit(etiqueta)

    def _image_changed(self) -> None:
        for track in self.sequence.video_tracks():
            track.clips.sort(key=lambda c: c.start)
        self._schedule("Ajustar imagen")
        self._update_status()

    # --- navegación -------------------------------------------------------

    def _seek(self, t: float) -> None:
        t = min(max(0.0, t), self.sequence.duration)
        self.timeline.set_playhead(t)
        self.transport.set_timecode(
            timecode(t, self.sequence.fps),
            timecode(self.sequence.duration, self.sequence.fps),
        )
        self._render(t)
        self._sync_panels(t)

    def _sync_panels(self, t: float) -> None:
        """Los paneles muestran lo que hay bajo el playhead.

        Sin esto habría que seleccionar el clip a mano antes de corregirlo,
        y el orden natural es al revés: te paras donde se ve mal y ajustas.
        """
        # Lo animado se muestra con su valor de este instante. Ver `bake`.
        for track in self.sequence.tracks:
            for item in track.items_at(t):
                animate.bake(item, local_in(item, t))

        clip = self.sequence.top_clip_at(t)
        if isinstance(self.timeline.selected, AdjustmentLayer):
            self.color_panel.set_target(self.timeline.selected.color, "Capa de ajuste")
        else:
            self.color_panel.set_target(clip.color if clip else None,
                                        clip.name if clip else "")

        seleccion = self.timeline.selected
        objetivo = seleccion if isinstance(seleccion, Clip) else clip
        pista = self._track_of(objetivo) if objetivo else None
        # Una pista bloqueada no se edita ni desde los paneles: los menús ya lo
        # respetaban y los deslizadores de la derecha no.
        if pista is not None and pista.locked:
            objetivo = None
            pista = None
        es_audio = bool(pista and pista.kind == "audio")
        self.clip_panel.set_target(objetivo, es_audio)
        # Un clip de una pista de audio no tiene imagen que transformar: la
        # pestaña se apaga en vez de quedar prendida sin hacer nada.
        self.transform_panel.set_target(
            None if es_audio else objetivo, objetivo.local(t) if objetivo else 0.0)

        # La máscara y la fusión aplican a lo que se pinta: un clip de video
        # o una imagen encima. En una pista de audio no hay nada que tapar.
        capa = seleccion if isinstance(seleccion, (ImageOverlay, AdjustmentLayer)) else (
            None if es_audio else objetivo)
        self.mask_panel.set_target(capa)


        titles = self.sequence.titles_at(t)
        if self._title not in titles:
            self._title = titles[0] if titles else None
        self.text_panel.set_titles(titles, self._title)

        overlays = self.sequence.overlays_at(t)
        selected = self.timeline.selected
        self.image_panel.set_target(
            selected if isinstance(selected, ImageOverlay) and selected in overlays
            else (overlays[-1] if overlays else None))

        # Las pestañas que no aplican se apagan, no se esconden: esconderlas
        # las haría bailar de lugar cada vez que cambia la selección.
        self.panel.set_enabled(self.text_panel, bool(titles))
        self.panel.set_enabled(self.image_panel, bool(overlays))
        self.panel.set_enabled(self.clip_panel, objetivo is not None)
        self.panel.set_enabled(self.transform_panel, objetivo is not None and not es_audio)
        self.panel.set_enabled(self.color_panel, clip is not None
                               or isinstance(seleccion, AdjustmentLayer))
        self.panel.set_enabled(self.mask_panel, capa is not None)
        efectos = None if es_audio or not isinstance(objetivo, Clip) else objetivo
        self.effects_panel.set_target(efectos)
        self.panel.set_enabled(self.effects_panel, efectos is not None)
        sonido = objetivo if es_audio and isinstance(objetivo, Clip) else None
        self.audio_panel.set_target(sonido, pista if sonido is not None else None, self.sequence)
        self.panel.set_enabled(self.audio_panel, sonido is not None)
        self.essential_panel.set_target(sonido)

        destino = seleccion if seleccion is not None else clip
        self.keyframe_editor.set_target(
            destino, local_in(destino, t) if destino is not None else 0.0)
        self._pen_after_sync(capa, t)
        self._sync_effect_controls(t, destino)

    def _sync_effect_controls(self, t: float | None = None, destino=None) -> None:
        """Controles de efectos: solo de un clip (no de textos ni imágenes).

        Se llama también al editar las bandas del timeline, para que el panel
        muestre al instante el nivel y los keyframes que se acaban de mover.
        """
        t = self.timeline.playhead if t is None else t
        if destino is None:
            destino = self.timeline.selected or self.sequence.top_clip_at(t)
        es_clip = isinstance(destino, Clip)
        pista_fx = self.sequence.track_of(destino) if es_clip else None
        self.effect_controls.set_target(
            destino if es_clip else None, local_in(destino, t) if es_clip else 0.0,
            bool(pista_fx is not None and pista_fx.kind == "audio"), self.sequence.safe_fps,
            bool(pista_fx is not None and pista_fx.locked))

    def normalize_loudness(self, target: float = -14.0, clips=None) -> dict:
        """Lleva cada clip de audio a `target` LUFS ajustando su volumen.

        Se mide cada clip por separado, con sus efectos pero sin su volumen
        ni sus fundidos: lo que se quiere igualar es el material. Devuelve
        lo que midió cada uno, en LUFS.
        """
        from vortex_studio.media.audio import AudioRenderer
        from vortex_studio.media.loudness import gain_for, integrated

        if clips is None:
            seleccion = [c for c in self.timeline.selected_items(with_links=False)
                         if isinstance(c, Clip)
                         and getattr(self._track_of(c), "kind", "") == "audio"]
            clips = seleccion or [c for t in self.sequence.audio_tracks() for c in t.clips]
        medidas = {}
        for clip in clips:
            prueba = copy.copy(clip)
            prueba.gain, prueba.fade_in, prueba.fade_out = 1.0, 0.0, 0.0
            prueba.anim = {k: v for k, v in (clip.anim or {}).items() if k != "gain"}
            try:
                lufs = integrated(AudioRenderer([prueba]).stream(clip.start, clip.end))
            except Exception:
                continue
            medidas[id(clip)] = lufs
            clip.anim.pop("gain", None)
            clip.gain = gain_for(lufs, target)
        if medidas:
            import math

            # La ganancia tiene tope: un clip muy bajo no llega al objetivo, y
            # antes el aviso decía que sí.
            cortos = sum(1 for clip in clips if id(clip) in medidas and clip.gain > 0
                         and abs(medidas[id(clip)] + 20 * math.log10(clip.gain) - target) > 0.5)
            self._commit(f"Normalizar a {target:g} LUFS")
            self._sync_panels(self.timeline.playhead)
            aviso = f"{len(medidas)} clip{'s' if len(medidas) != 1 else ''} a {target:g} LUFS."
            if cortos:
                aviso += (f" {cortos} no llega{'n' if cortos != 1 else ''}: su audio es muy "
                          f"bajo y la ganancia ya está al tope.")
            self.statusBar().showMessage(aviso, 8000)
        else:
            self.statusBar().showMessage("No hay audio que normalizar.", 4000)
        return medidas

    # --- audio como en Premiere -------------------------------------------

    def _mixer_live(self) -> None:
        """Se movió un fader, una perilla o el Master: se oye ya, sin cortar el play."""
        self._dirty = True
        self._update_title()
        if self._audio_on:
            self.audio.update_strips(self.sequence.audio_mix_options())

    def _essential_committed(self, label: str) -> None:
        """Una etiqueta o un interruptor de Audio esencial: con el play en marcha se rearma la mezcla."""
        self._commit(label)
        if self._playing and self._audio_on:
            origen = self.timeline.playhead
            self._pause()
            self._seek(origen)
            self._play()

    def audio_gain_dialog(self) -> bool:
        """«Ganancia de audio» (Premiere, G) sobre los clips de audio seleccionados.

        Devuelve True si se aplicó. El coordinador le pone la tecla.
        """
        from vortex_studio.media import gain
        from vortex_studio.ui.audio_gain import AudioGainDialog

        clips = [c for c in self.timeline.selected_items(with_links=False)
                 if isinstance(c, Clip) and getattr(self._track_of(c), "kind", "") == "audio"]
        if not clips:
            self.statusBar().showMessage("Selecciona uno o más clips de audio para cambiar su ganancia.", 5000)
            return False
        texto = ""
        if len(clips) == 1:
            try:
                db = gain.peak_db(clips[0])
                texto = "silencio" if db == float("-inf") else f"{db:.1f} dB"
            except Exception:
                import logging
                logging.getLogger(__name__).debug("no se pudo medir el pico", exc_info=True)
                texto = ""
        dialogo = AudioGainDialog(self, len(clips), texto)
        if not dialogo.exec():
            return False
        return self.apply_audio_gain(clips, dialogo.mode(), dialogo.value())

    def apply_audio_gain(self, clips: list, modo: str, valor: float) -> bool:
        """Aplica la ganancia y la deja en el historial. Es lo que usa el diálogo."""
        from vortex_studio.media import gain

        hechos = gain.apply(clips, modo, valor)
        if not hechos:
            self.statusBar().showMessage("No hay audio que normalizar: el clip está en silencio.", 5000)
            return False
        self._commit("Ganancia de audio")
        self._sync_panels(self.timeline.playhead)
        omitidos = len(clips) - len(hechos)
        self.statusBar().showMessage(
            f"Ganancia aplicada a {len(hechos)} clip{'s' if len(hechos) != 1 else ''}."
            + (f" {omitidos} en silencio, sin cambios." if omitidos else ""), 6000)
        return True

    def _effects_committed(self, label: str) -> None:
        self._request_stabilization()
        self._commit(label)
        self._sync_panels(self.timeline.playhead)

    def _request_stabilization(self) -> None:
        """Encarga el análisis de los clips que piden estabilizar y no lo tienen."""
        fuentes = {Path(c.source) for t in self.sequence.video_tracks() for c in t.clips
                   if isinstance(c, Clip) and not isinstance(c, NestedClip)
                   and getattr(c, "stabilize", 0) > 0}
        if self.stabilizer.request(fuentes):
            self.effects_panel.set_stabilize_status("Analizando el movimiento…")

    def _stabilize_ready(self, path) -> None:
        self.effects_panel.set_stabilize_status("Listo: la toma ya se corrige.")
        self._refresh()

    def _animation_targets(self) -> list:
        t = self.timeline.playhead
        candidatos = [self.sequence.top_clip_at(t), self.clip_panel._item,
                      self.mask_panel.target, self.image_panel._overlay,
                      self.text_panel._title, self.timeline.selected]
        salida = []
        for item in candidatos:
            if item is not None and not any(item is x for x in salida):
                salida.append(item)
        return salida

    def _absorb_animation(self) -> None:
        """Lo que se movió en un panel sobre un valor animado se vuelve keyframe."""
        t = self.timeline.playhead
        for item in self._animation_targets():
            animate.absorb(item, local_in(item, t))

    def _keyframes_edited(self) -> None:
        self._dirty = True
        self._update_title()
        self._refresh()

    def _keyframes_committed(self, label: str) -> None:
        self._commit(label)
        self._sync_panels(self.timeline.playhead)

    def open_keyframe_editor(self, path: str | None = None) -> None:
        self.keyframe_editor.show()
        self.keyframe_editor.raise_()
        self._sync_panels(self.timeline.playhead)
        if path:
            self.keyframe_editor.select_param(path)

    def _scrubbed(self, t: float) -> None:
        """Arrastrar el playhead reubica el origen del reloj sin cortar el play."""
        self._origin = t
        self._elapsed.restart()
        self._seek(t)

    def _step(self, frames: int) -> None:
        self._pause()
        self._scrubbed(self.timeline.playhead + frames * self.sequence.frame_duration)

    def _skip(self, seconds: float) -> None:
        self._scrubbed(self.timeline.playhead + seconds)

    # --- caché de render ------------------------------------------------------

    def zones(self) -> list:
        """Las zonas de la secuencia, calculadas una vez por edición."""
        if self._zones_serial != self._edit_serial:
            _, firma, _ = self._project_snapshot()
            hay_anidadas = any(isinstance(c, NestedClip) for t in self.sequence.tracks
                               for c in t.clips)
            self._zones = render_zones.zones(self.sequence, firma if hay_anidadas else None)
            self._zones_serial = self._edit_serial
        return self._zones

    def _refresh_render_bar(self) -> None:
        self.timeline.render_bar = [
            (z.start, z.end, "listo" if render_cache.is_cached(z.signature) else z.level)
            for z in self.zones() if z.level > render_zones.NONE
            or render_cache.is_cached(z.signature)]
        self.timeline.update()

    def render_zones(self, start: float | None = None, end: float | None = None,
                     include_light: bool = False) -> int:
        """Renderiza las zonas pesadas del tramo que no estén en caché."""
        if start is None or end is None:
            start, end = self._range()
        pendientes = [z for z in self.zones() if z.end > start + 1e-6 and z.start < end - 1e-6
                      and (z.level == render_zones.HEAVY
                           or (include_light and z.level == render_zones.LIGHT))
                      and not render_cache.is_cached(z.signature)]
        if not pendientes:
            self.statusBar().showMessage("No hay zonas pesadas por renderizar.", 4000)
            return 0
        if not HAS_PYAV:
            return 0
        self._flush()
        otras = {s.id: sequence_to_dict(s) for s in self.project.sequences
                 if s is not self.sequence}
        if self.cache_worker.start(sequence_to_dict(self.sequence), otras,
                                   dict(self.project.media), pendientes):
            self.statusBar().showMessage(
                f"Renderizando {len(pendientes)} zona{'s' if len(pendientes) != 1 else ''}…", 5000)
            return len(pendientes)
        self.statusBar().showMessage(
            "Ya hay un render en curso: espera a que termine.", 4000)
        return 0

    def _cache_finished(self, hechas: int) -> None:
        self._refresh_render_bar()
        self._refresh()
        if hechas:
            self.statusBar().showMessage(
                f"{hechas} zona{'s' if hechas != 1 else ''} renderizada{'s' if hechas != 1 else ''}.",
                5000)

    def clear_render_cache(self) -> int:
        cuantos = render_cache.clear_cache()
        self._refresh_render_bar()
        self._refresh()
        self.statusBar().showMessage(f"Caché de render borrada ({cuantos} archivos).", 4000)
        return cuantos

    def _cached_zone_at(self, t: float):
        if not self.use_render_cache or not HAS_PYAV:
            return None
        zona = render_zones.zone_at(self.zones(), t)
        if zona is None or not render_cache.is_cached(zona.signature):
            return None
        return zona

    def _render(self, t: float) -> None:
        zona = self._cached_zone_at(t)
        if zona is not None:
            # La zona ya está renderizada con todo quemado: se lee del archivo
            # como un video más, sin textos ni imágenes encima (ya van dentro).
            trabajo = FrameJob.make(hash(zona.signature), render_cache.cached_file(zona.signature),
                                    max(0.0, t - zona.start))
            frame = self.frames.get(trabajo) or self.frames.latest(trabajo.key)
            self.frames.request([trabajo])
            self.preview.set_time(t)
            self.preview.set_layers([Layer(frame)] if frame is not None else [])
            self.preview.set_overlays([])
            self.preview.set_titles([])
            self._showing_cache = zona.signature
            return
        self._showing_cache = None
        self.preview.set_time(t)
        self.preview.set_layers(self._layers_at(t))
        # El ancho en pantalla: una composición de Diseño se pinta a ese tamaño.
        self.preview.set_overlays(overlays_at(
            self.sequence, t, self._image_for,
            int(self.preview._fit(self.preview._aspect).width() * self.preview.devicePixelRatioF())))
        self.preview.set_titles(titles_at(self.sequence, t))
        if not self.scopes.isHidden():
            self.scopes.set_reduced(self.preview_scale() > 1)
            self.scopes.submit(self.scope_image())

    def _refresh(self) -> None:
        """Vuelve a componer el cuadro actual sin mover el playhead."""
        self._render(self.timeline.playhead)
        # `refresh` y no solo `update`: la edición pudo cambiar la duración, y
        # con ella hasta dónde se recorre. Antes, borrar el final con la vista
        # al fondo la dejaba más allá de todo, vacía, y la barra con el rango
        # viejo; y alargar la secuencia no le daba recorrido a la barra. Se
        # arreglaba hasta la siguiente vuelta de la rueda.
        self.timeline.refresh()
        if self.mixer_panel.isVisible():
            self.mixer_panel.set_sequence(self.sequence)

    def _cover_scale(self, overlay) -> float:
        """Cuánto escalar una imagen para cubrir el cuadro de la secuencia.

        La escala se mide contra el ancho del cuadro: 1.0 es de orilla a
        orilla. Si la imagen es más ancha que el cuadro, con eso no llega
        arriba y abajo, y hay que agrandarla hasta cubrir el alto.
        """
        imagen = self._image_for(overlay.source)
        if imagen.isNull() or imagen.width() <= 0 or self.sequence.width <= 0:
            return 1.0
        cuadro = self.sequence.height / self.sequence.width
        propia = imagen.height() / imagen.width()
        return max(1.0, cuadro / propia)

    def _image_for(self, path: Path) -> QImage:
        """Las imágenes se cargan una vez y se guardan: el preview redibuja
        muchas veces por segundo y no puede volver a leer del disco."""
        if path not in self._images:
            self._images[path] = load_image(path)
        return self._images[path]

    def _close_sources(self) -> None:
        self.frames.reset()
        self._sources.close_all()
        self._images.clear()
        clear_mask_cache()

    def _fit_zoom(self) -> None:
        """Ajusta el zoom para que quepa toda la secuencia."""
        # Lo que queda a la derecha de las cabeceras, con un respiro al final,
        # y desde el principio: con la vista corrida no se vería el inicio.
        self.timeline.fit()

    # --- marcas de entrada y salida ---------------------------------------

    def mark_in(self) -> None:
        if self._source_active():
            self.source_monitor.set_in()
            return
        t = self.timeline.playhead
        if self.timeline.mark_out is not None and t >= self.timeline.mark_out:
            self.timeline.mark_out = None
        self.timeline.mark_in = t
        self.timeline.update()
        self._update_status()

    def mark_out(self) -> None:
        if self._source_active():
            self.source_monitor.set_out()
            return
        t = self.timeline.playhead
        if self.timeline.mark_in is not None and t <= self.timeline.mark_in:
            self.timeline.mark_in = None
        self.timeline.mark_out = t
        self.timeline.update()
        self._update_status()

    def clear_marks(self) -> None:
        if self._source_active():
            self.source_monitor.clear_marks()
            return
        self.timeline.mark_in = self.timeline.mark_out = None
        self.timeline.update()
        self._update_status()

    # --- marcadores -------------------------------------------------------

    def add_marker(self, name: str = "") -> None:
        # Desde el menú, `triggered` manda `checked` (un bool) como primer
        # argumento: el marcador quedaba llamado False y su diálogo tronaba.
        name = name if isinstance(name, str) else ""
        # M otra vez sobre un marcador lo abre para editarlo, como en Premiere.
        existente = self.sequence.marker_near(self.timeline.playhead)
        if existente is not None and not name:
            self.edit_marker(existente)
            return
        self.sequence.add_marker(self.timeline.playhead, name)
        self._commit("Poner marcador")

    def add_named_marker(self) -> None:
        """Shift+M: abre el marcador del playhead, poniéndolo si no hay."""
        t = self.timeline.playhead
        marcador = self.sequence.marker_near(t)
        if marcador is None:
            self.add_marker()
            marcador = self.sequence.marker_near(t)
        self.edit_marker(marcador)

    def next_marker(self) -> None:
        marcador = self.sequence.next_marker(self.timeline.playhead)
        if marcador is not None:
            self._scrubbed(marcador.time)

    def previous_marker(self) -> None:
        marcador = self.sequence.previous_marker(self.timeline.playhead)
        if marcador is not None:
            self._scrubbed(marcador.time)

    def clear_markers(self) -> None:
        if self.sequence.markers:
            self.sequence.markers.clear()
            self._commit("Borrar marcadores")

    def _range(self) -> tuple[float, float]:
        """El tramo que se reproduce: el marcado, o todo si no hay marcas."""
        start = self.timeline.mark_in if self.timeline.mark_in is not None else 0.0
        end = (self.timeline.mark_out if self.timeline.mark_out is not None
               else self.sequence.duration)
        return start, end

    # --- reproducción -----------------------------------------------------

    def toggle_play(self) -> None:
        if self._source_active():
            self.source_monitor.toggle_play()
            return
        if self._playing:
            self._pause()
            return
        self._direction = 1         # la barra espaciadora siempre va hacia adelante
        self._play()

    def _play(self) -> None:
        if self.sequence.duration <= 0:
            return

        start, end = self._range()
        atras = self._direction < 0
        if not atras and self.timeline.playhead >= end - 1e-6:
            self._seek(start)
        if atras and self.timeline.playhead <= start + 1e-6:
            return

        self._playing = True
        self._origin = self.timeline.playhead
        self._elapsed.start()
        self.timeline.reset_follow()

        # El audio acompaña a todas las velocidades, como en Premiere: más
        # rápido o más lento sin cambiar el tono, y al revés hacia atrás.
        if atras:
            self._audio_on = self.audio.start(self._audio_clips(), start, self._origin,
                                              self.sequence.audio_mix_options(),
                                              rate=self._speed, reverse=True)
        else:
            self._audio_on = self.audio.start(self._audio_clips(), self._origin, end,
                                              self.sequence.audio_mix_options(),
                                              rate=self._speed)

        self._clock.start(self._interval())
        self.transport.set_playing(True)

    def _pause(self) -> None:
        if not self._playing:
            return
        self._playing = False
        self._clock.stop()
        self.audio.stop()
        self._audio_on = False
        self.meter.reset()
        self.mixer_panel.reset_meters()
        self.transport.set_playing(False)
        if self._res_play != self._res_pause:
            self._render(self.timeline.playhead)    # al pausar, el cuadro se rehace a la resolución de pausa

    def _interval(self) -> int:
        """Cada cuánto revisar: un tercio de cuadro, para no perder ninguno.

        Antes era un cuadro entero: 33 ms contra cuadros de 33.4 ms a 29.97.
        Con el temblor normal del temporizador, dos revisiones caían en el
        mismo cuadro y la siguiente se brincaba uno, y eso se ve como tirones.
        """
        return max(4, int(1000 / (self.sequence.fps * max(self._speed, 0.25)) / 3))

    def _tick(self) -> None:
        start, end = self._range()

        # Con sonido, la referencia es lo que ya salió por la tarjeta; sin
        # él, el reloj de la interfaz.
        if self._audio_on:
            t = self._origin + self._direction * self.audio.position()
        else:
            t = self._origin + self._direction * (self._elapsed.elapsed() / 1000.0) * self._speed

        if self._direction < 0 and t <= start:
            if self._loop:
                # Hacia atrás con repetir: vuelve a empezar desde la salida.
                self._origin = end
                self._elapsed.restart()
                if self._audio_on:
                    self._audio_on = self.audio.start(self._audio_clips(), start, end,
                                                      self.sequence.audio_mix_options(),
                                                      rate=self._speed, reverse=True)
                self._seek(end)
                return
            self._pause()
            self._seek(start)
            return
        if t >= end:
            if self._loop:
                self._origin = start
                self._elapsed.restart()
                if self._audio_on:
                    # A la misma velocidad: sin `rate` la segunda vuelta sonaba a 1×.
                    self._audio_on = self.audio.start(self._audio_clips(), start, end,
                                                      self.sequence.audio_mix_options(),
                                                      rate=self._speed)
                self._seek(start)
                return
            self._pause()
            self._seek(end)
            return

        if self._audio_on:
            izq, der, limitado = self.audio.levels()
            self.meter.set_levels(izq, der, limitado)
            if self.mixer_panel.isVisible():
                self.mixer_panel.set_levels(self.audio.track_levels(), (izq, der))

        # Al cuadro exacto: los cuadros adelantados se encargan en múltiplos
        # del cuadro, y un instante suelto nunca daría con ellos en el búfer.
        fps = self.sequence.fps
        self._seek(int(t * fps + 1e-6) / fps if fps > 0 else t)

    def set_speed(self, speed: float) -> None:
        # Reanclar el reloj: sin esto, cambiar de velocidad reinterpreta
        # el tiempo ya transcurrido y el playhead pega un salto.
        self._origin = self.timeline.playhead
        self._elapsed.restart()

        cambio = abs(speed - self._speed) > 1e-9
        self._speed = speed
        self.transport.set_speed(speed)
        if self._playing:
            self._clock.start(self._interval())
            if cambio and self._audio_on:
                # El sonido se armó para la velocidad de antes: se rearma.
                self._pause()
                self._play()

    def _shift_speed(self, direction: int) -> None:
        index = SPEEDS.index(self._speed) if self._speed in SPEEDS else SPEEDS.index(1.0)
        self.set_speed(SPEEDS[max(0, min(len(SPEEDS) - 1, index + direction))])

    def set_loop(self, enabled: bool) -> None:
        self._loop = enabled
        self.transport.set_loop(enabled)
        self._loop_action.setChecked(enabled)

    def toggle_loop(self) -> None:
        self.set_loop(not self._loop)

    # --- pantalla completa ------------------------------------------------

    def toggle_fullscreen(self) -> None:
        """Saca el preview a su propia ventana y lo regresa a su lugar.

        Se reparenta el widget en vez de duplicarlo: así sigue siendo el
        mismo destino de los cuadros y la reproducción no se interrumpe.
        """
        if self._fullscreen:
            self.preview.setWindowFlags(Qt.Widget)
            self._top_layout.insertWidget(0, self.preview, 1)
            self.preview.show()
            self._fullscreen = False
            self.activateWindow()
        else:
            self._top_layout.removeWidget(self.preview)
            self.preview.setParent(None)
            self.preview.setWindowFlags(Qt.Window)
            self.preview.setWindowTitle("Vortex Studio — pantalla completa")
            self.preview.showFullScreen()
            self.preview.setFocus()
            self._fullscreen = True

    # --- teclado ----------------------------------------------------------

    def keyPressEvent(self, event) -> None:
        # Las flechas, Inicio y Fin ya son acciones del mapa de atajos. Aquí
        # solo queda Escape, que no se deja cambiar: en todo el sistema es la
        # tecla de "suelta lo que estoy haciendo", y un editor que la usara
        # para otra cosa sorprendería.
        if event.key() == Qt.Key_Escape:
            if not self._pen_key("escape"):
                self.timeline.select(None)
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        self._flush()
        # «¿Guardar?» ya se contestó al elegir «Salir al terminar». Con «No
        # guardar» el proyecto seguía sin guardar, el cierre que llega al
        # terminar la cola volvía a preguntar, y el editor se quedaba abierto
        # esperando un clic. Solo si algo cambió después se pregunta otra vez.
        contestado = (self._quit_after_render
                      and self._quit_answered_at == self._unsaved_changes)
        if not contestado and not self._confirm_discard():
            # Si no se cierra, «Salir al terminar» se desarma: se quedaba
            # puesto, y una exportación de mucho después cerraba el editor.
            self._quit_after_render = False
            event.ignore()
            return
        if self.render_queue.busy:
            respuesta = self._ask_quit_with_exports()
            # Mientras se contestaba pudo terminar todo, y el aviso de la cola
            # no cierra con este diálogo abierto (ver `_close_after_render`):
            # si ya no hay qué esperar, se cierra ahora. Si no, se quedaba
            # armado y ninguna exportación iba a volver a avisar.
            if respuesta == "esperar" and self.render_queue.busy:
                # Antes la única salida era cancelar: una exportación de una
                # hora se perdía por cerrar la ventana.
                self._quit_after_render = True
                self._quit_answered_at = self._unsaved_changes
                self.queue_panel.show()
                self.statusBar().showMessage(
                    "El editor se cerrará cuando terminen las exportaciones.")
                event.ignore()
                return
            if respuesta not in ("esperar", "cancelar"):
                self._quit_after_render = False
                event.ignore()
                return
        # Ya se cierra de verdad: que ningún aviso de la cola lo vuelva a pedir.
        self._quit_after_render = False
        self._close_missing_notice()
        self.render_queue.shutdown()
        self.cache_worker.shutdown()
        self.proxies.shutdown()
        self.stabilizer.shutdown()
        self.text_panel_dock.worker.shutdown()

        self._clock.stop()
        self._autosave_timer.stop()
        self.audio.stop()
        self.source_monitor.close_server()
        if self._fullscreen:
            self.preview.close()
        # Cierre normal: el usuario ya decidió guardar o descartar, así que
        # la copia de emergencia sobra. Si el programa truena, esto nunca
        # corre y la copia se queda para la próxima.
        self._clear_autosave()
        versions.release(self._path, self._session)
        self._close_sources()
        self.timeline.thumbs.shutdown()
        self.frames.close()
        super().closeEvent(event)


def output_filter(extension: str) -> str:
    """«Video MP4 (*.mp4)»: el filtro del diálogo de guardar para ese formato."""
    from vortex_studio.media.codecs import FORMATOS

    return f"{FORMATOS.get(extension.lower(), extension.upper())} (*{extension.lower()})"


def _con_extension(path: Path, extension: str) -> Path:
    """Le pone la extensión sin comerse el nombre ni duplicarla.

    «corte final v1.2» sigue siendo «corte final v1.2.mp4» (no es una extensión
    de video), pero «video.mov» con MP4 da «video.mp4». Ver `codecs.con_extension`.
    """
    from vortex_studio.media.codecs import con_extension

    return con_extension(path, extension)


def open_error_text(error) -> str:
    """El error de FFmpeg en palabras: «moov atom not found» no le dice nada a nadie."""
    texto = str(error)
    if "moov atom" in texto or "Invalid data found" in texto:
        return ("El archivo parece incompleto o dañado; pasa cuando una descarga se "
                "cortó. Vuelve a bajarlo o revisa que abra en otro reproductor.")
    return texto

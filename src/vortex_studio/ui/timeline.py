"""El timeline: regla de tiempo, pistas, clips, playhead y edición.

Dibujado y manipulado a mano con QPainter. Un editor necesita control fino
de cada pixel — imantado, recorte por los bordes, arrastre entre pistas — y
ningún widget de Qt hecho da eso.

Reparto de la superficie, igual que en cualquier editor:
  · la regla de arriba mueve el playhead
  · un clic en el área vacía de las pistas también lo mueve; arrastrar ahí
    dibuja un rectángulo que selecciona lo que toque (con Ctrl, lo suma)
  · encima de un clip, el clic selecciona y arrastra
"""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import QScrollBar, QSizePolicy, QToolTip, QWidget

from pathlib import Path

from vortex_studio.model import Clip, ImageOverlay, Sequence, Title, accepts, timecode
from vortex_studio.model import animate
from vortex_studio.model.commands import link_offset, overwrite
from vortex_studio.model.commands import slip as slip_clip
from vortex_studio.model.pistas import HEIGHT_THUMBS, clamp_height, gap_at
from vortex_studio.model.project import DIP_BLACK, DIP_WHITE
from vortex_studio.model.transitions import TRANSITION_MIME, decode_drag
from vortex_studio.ui import theme
from vortex_studio.ui.timeline_bands import BandsMixin
from vortex_studio.ui.clip_thumbs import ThumbCache
from vortex_studio.ui.waveforms import WaveformCache
from vortex_studio.ui.widgets import draw_icon

MEDIA_MIME = "application/x-vortex-media"

HEADER_WIDTH = 116
BUTTON = 17            # lado de los botones de la cabecera de pista
RULER_HEIGHT = 26
TRACK_HEIGHT = 40
TRACK_GAP = 2
# Pixeles por segundo: una hora cabe en 1800 px. Es el piso de acercar y
# alejar a mano; «ajustar» baja de ahí si la secuencia no cabe de otro modo.
ZOOM_MIN = 0.5
ZOOM_MAX = 2000.0
ZOOM_STEP = 1.25
EDGE_GRAB = 7          # pixeles de cada extremo que sirven para recortar
SNAP_PIXELS = 9        # qué tan cerca hay que estar para que imante
MARQUEE_START = 5      # pixeles que hay que arrastrar para que sea rectángulo y no clic
MARQUEE_FILL = QColor(95, 155, 216, 40)
MARQUEE_EDGE = QColor("#5f9bd8")

TOOL_SELECT = "seleccion"
TOOL_RAZOR = "navaja"
TOOL_SLIP = "deslizar"
# Las de Premiere (ver `model/trims.py`).
TOOL_TRACK_FWD = "adelante"     # A
TOOL_RIPPLE = "ripple"          # B
TOOL_ROLL = "rolling"           # N
TOOL_STRETCH = "velocidad"      # R
TOOL_SLIDE = "slide"            # U
TOOL_HAND = "mano"              # H
TOOL_ZOOM = "zoom"              # Z
EDGE_TOOLS = (TOOL_RIPPLE, TOOL_ROLL, TOOL_STRETCH)
TARGET_ON = QColor("#3d6fa8")   # el V1/A1 resaltado de una pista de destino

# Colores del diseño de la beta: fondo de tarjeta, pistas apenas marcadas y
# clips oscuros con borde y letra del mismo tono, uno por clase de cosa.
BG = QColor(theme.TARJETA)
RULER_BG = QColor(theme.TARJETA)
RULER_TICK = QColor(theme.BORDE_FUERTE)
TRACK_BG = QColor("#141417")
TRACK_BG_TARGET = QColor("#1c1c21")
CLIP_VIDEO = QColor("#1b2242")
CLIP_AUDIO = QColor("#13261a")
CLIP_TEXT = QColor("#2b2316")
CLIP_IMAGE = QColor("#261b35")
CLIP_ADJUST = QColor("#23261a")
CLIP_NESTED = QColor("#132a2c")
CLIP_BORDER = QColor("#0f1113")
# (borde, letra) de cada color de clip
CLIP_TINTS = {
    CLIP_VIDEO.name(): (QColor("#36437a"), QColor("#c9d3f2")),
    CLIP_AUDIO.name(): (QColor("#2a4d34"), QColor("#a9d6b5")),
    CLIP_TEXT.name(): (QColor("#8a6a30"), QColor("#ecca8c")),
    CLIP_IMAGE.name(): (QColor("#53407a"), QColor("#d7c6f0")),
    CLIP_ADJUST.name(): (QColor("#5b6632"), QColor("#dbe0a8")),
    CLIP_NESTED.name(): (QColor("#2f6063"), QColor("#a9dddd")),
}
SELECTED = QColor("#ffffff")
TEXT = QColor(theme.TEXTO)
DIM_TEXT = QColor(theme.MUY_TENUE)
PLAYHEAD = QColor(theme.PLAYHEAD)
RANGE_FILL = QColor(61, 111, 168, 46)
RANGE_EDGE = QColor("#5f9bd8")
OUTSIDE = QColor(10, 11, 13, 96)
SNAP_LINE = QColor("#e8c15a")
WAVE = QColor("#3f8a56")
FADE = QColor(12, 14, 16, 170)
FADE_EDGE = QColor(235, 238, 242, 130)
SPEED_TAG = QColor("#f0d68a")
MARKER = QColor("#e8c15a")
DISSOLVE = QColor(120, 170, 230, 120)
DISSOLVE_EDGE = QColor("#8fb6e0")
DIP_FILLS = {DIP_BLACK: QColor(10, 10, 12, 190), DIP_WHITE: QColor(240, 242, 245, 170)}
MARKER_TEXT = QColor("#1b1d21")
LINKED_SELECTED = QColor("#b9c6d6")
OFFSET_TAG = QColor("#ff6b5e")
MISSING = QColor(229, 72, 77, 150)     # rayado de un clip cuyo archivo no está
LOCKED_HATCH = QColor(0, 0, 0, 90)
BUTTON_BG = QColor("#2b2f34")
BUTTON_ON = {"enabled": QColor("#5f9bd8"), "muted": QColor("#e8904a"),
             "solo": QColor("#e8c15a"), "locked": QColor("#e0574a")}

THUMB_NONE, THUMB_START, THUMB_ENDS, THUMB_CONT = "ninguna", "inicio", "inicio_fin", "continuas"
THUMB_MODES = {THUMB_NONE: "Sin miniaturas", THUMB_START: "Solo el inicio",
               THUMB_ENDS: "Inicio y fin", THUMB_CONT: "Continuas"}


def _load_thumb_mode() -> str:
    try:
        from vortex_studio.ui.settings import load_settings
        modo = load_settings().get("miniaturas")
    except Exception:
        modo = None
    return modo if modo in THUMB_MODES else THUMB_CONT


PEAKS_PER_SECOND = 60
WAVE_FLOOR_DB = 48.0    # lo que queda por debajo de −48 dB se dibuja plano

# Qué tipo de cosa acepta cada clase de pista. Vive en el modelo
# (`accepts`); esto queda para quien ya lo usaba.
ACCEPTS = {
    "video": (Clip, ImageOverlay),
    "texto": (Title,),
    "audio": (Clip,),
}

# Los botones de cada clase de pista, de izquierda a derecha.
TRACK_BUTTONS = {
    "video": ("enabled", "locked"),
    "texto": ("enabled", "locked"),
    "audio": ("muted", "solo", "locked"),
}
BUTTON_TIPS = {
    "enabled": "Mostrar u ocultar la pista",
    "locked": "Bloquear la pista: nada se mueve ni se borra",
    "muted": "Silenciar la pista",
    "solo": "Solo: oír nada más esta pista (y las otras en solo)",
}


def _wave_level(pico: float) -> float:
    """De 0 a 1, en decibeles y no en amplitud.

    En amplitud, una voz normal —a −18 dB, un octavo de la escala— ocupaba
    el 12 % de la altura y se veía como una línea punteada. En decibeles se
    ve como en Premiere: lo fuerte llena el clip, y lo bajito se nota.
    """
    if pico <= 0:
        return 0.0
    db = 20.0 * math.log10(pico)
    return max(0.0, min(1.0, 1.0 + db / WAVE_FLOOR_DB))


def _color_for(track, clip) -> QColor:
    """El color dice qué es cada bloque sin tener que leer su nombre."""
    if isinstance(clip, Title):
        return CLIP_TEXT
    if isinstance(clip, ImageOverlay):
        return CLIP_IMAGE
    if type(clip).__name__ == "AdjustmentLayer":
        return CLIP_ADJUST
    # Por herencia y no por nombre exacto: la multicámara también es una
    # anidada y se pintaba como video normal.
    if any(clase.__name__ == "NestedClip" for clase in type(clip).__mro__):
        return CLIP_NESTED
    return CLIP_AUDIO if track.kind == "audio" else CLIP_VIDEO


def _tints(color: QColor) -> tuple[QColor, QColor]:
    """El borde y la letra que van con el color de un clip."""
    return CLIP_TINTS.get(color.name(), (color.lighter(170), TEXT))


def _mono(pixels: int) -> QFont:
    fuente = QFont()
    fuente.setFamilies(theme.MONO_FAMILIAS)
    fuente.setPixelSize(pixels)
    return fuente


class TimelineWidget(BandsMixin, QWidget):
    """Muestra la secuencia y deja editarla."""

    playhead_moved = Signal(float)
    selection_changed = Signal(object)
    edit_finished = Signal(str)          # etiqueta para el historial
    cut_requested = Signal(object, float)
    live_edit = Signal()                 # algo cambió a medio arrastre
    track_toggled = Signal(object, str)  # pista, interruptor
    marker_activated = Signal(object, object)   # marcador, dueño (None = secuencia)
    media_dropped = Signal(object, float, int)  # ruta, tiempo, pista
    transition_dropped = Signal(str, str, bool, float, int)  # tipo, dirección, ¿audio?, tiempo, pista
    clip_activated = Signal(object)             # doble clic sobre un elemento
    view_changed = Signal()                     # cambió el zoom o el desplazamiento
    # Pistas (ver `ui/pistas_ui.py`): clic derecho, doble clic en el nombre.
    header_menu_requested = Signal(object, object)   # pista (o None), posición global
    gap_menu_requested = Signal(object)              # posición global
    track_rename_requested = Signal(object)          # pista

    def __init__(self, sequence: Sequence, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.sequence = sequence
        self.playhead = 0.0
        self.pixels_per_second = 80.0
        # Cuántos pixeles de tiempo quedan escondidos a la izquierda. Antes el
        # timeline siempre empezaba en el segundo 0 y lo que no cabía no se
        # podía ver más que alejando el zoom.
        self.scroll_x = 0.0
        self.mark_in: float | None = None
        self.mark_out: float | None = None

        self.tool = TOOL_SELECT
        self.selected = None
        # Lo que se sumó a la selección con Ctrl+clic. `selected` sigue
        # siendo el principal: el que siguen los paneles.
        self.extra: list = []
        # Alt+clic selecciona un lado del enlace sin el otro, como en
        # Premiere: para mover el audio suelto sin desenlazar.
        self.ignore_link = False
        # Los interruptores de Imán y Enlace de la fila de herramientas.
        # Apagar el enlace es como tener Alt apretado en cada clic.
        self.snapping = True
        self.missing: set[str] = set()      # rutas de archivos que ya no están
        self.linked_selection = True

        self._scrubbing = False
        self._drag: dict | None = None
        self._snap_at: float | None = None
        # Selección con rectángulo: arranca al presionar en un hueco y solo es
        # rectángulo si el mouse se movió; si no, fue un clic.
        self._marquee: dict | None = None
        # La barra de abajo agarrada con el mouse. La pone `TimelineScrollBar`:
        # mientras tanto la vista es de quien la arrastra y no pasa de página.
        self.scroll_held = False
        # La vista la movió uno a propósito (rueda o barra) y el playhead quedó
        # fuera: mientras siga así, el play no la regresa. Se apaga en cuanto
        # el playhead se vuelve a ver, al dar play o con un salto grande.
        self._view_moved = False

        # Cuánto dura el archivo de un clip. Lo pone la ventana, que es quien
        # tiene el caché de sondeos; sin él, el slip solo se detiene en cero.
        self.source_duration = None

        # La onda se calcula en un hilo aparte y se guarda: decodificar el
        # audio entero dentro del repintado congelaba la ventana.
        self.waves = WaveformCache(PEAKS_PER_SECOND, self)
        self.waves.ready.connect(self.update)

        # Miniaturas de los clips de video en pistas altas (hilo aparte, caché acotado).
        self.thumbs = ThumbCache(self)
        self.thumbs.ready.connect(self.update)
        self.thumb_mode = _load_thumb_mode()
        # Desplazamiento vertical (Alt + rueda) cuando las pistas no caben, y el
        # hueco seleccionado ({"track", "start", "end"}) para borrarlo con rizo.
        self.scroll_y = 0.0
        self.selected_gap: dict | None = None

        self.setMinimumHeight(self._min_height())
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAcceptDrops(True)
        # Zonas de render: [(inicio, fin, estado)] con estado "listo", 2 (pesada)
        # o 1 (ligera). La pone la ventana; ver `model/render_zones.py`.
        self.render_bar: list = []

    # --- conversión tiempo <-> pixel -------------------------------------

    def x_for(self, t: float) -> float:
        return HEADER_WIDTH + t * self.pixels_per_second - self.scroll_x

    def time_for(self, x: float) -> float:
        return max(0.0, (x - HEADER_WIDTH + self.scroll_x) / self.pixels_per_second)

    def set_playhead(self, t: float) -> None:
        t = max(0.0, t)
        if abs(t - self.playhead) > 1e-9:
            antes, self.playhead = self.playhead, t
            self._follow(antes, t)
            self.update()

    # --- zoom y desplazamiento ------------------------------------------------

    def view_width(self) -> float:
        """Pixeles de tiempo que se ven: lo que queda a la derecha de las cabeceras."""
        return max(1.0, float(self.width() - HEADER_WIDTH))

    def content_width(self) -> float:
        """Pixeles que mide todo lo que se puede recorrer.

        La secuencia más medio ancho de vista de sobra, para tener dónde soltar
        algo al final; y nunca menos que hasta el playhead.
        """
        hasta = max(self.sequence.duration, self.playhead)
        return hasta * self.pixels_per_second + self.view_width() * 0.5

    def max_scroll(self) -> float:
        hasta = max(self.sequence.duration, self.playhead)
        if hasta * self.pixels_per_second <= self.view_width() - 8:
            return 0.0      # todo cabe: no hay nada que recorrer
        return max(0.0, self.content_width() - self.view_width())

    def set_scroll(self, pixels: float) -> None:
        pixels = max(0.0, min(float(pixels), self.max_scroll()))
        if abs(pixels - self.scroll_x) > 1e-6:
            self.scroll_x = pixels
            self.update()
        self.view_changed.emit()

    def set_zoom(self, pixels_per_second: float, anchor_x: float | None = None) -> None:
        """Cambia el zoom dejando quieto el instante que está bajo `anchor_x`.

        Sin ancla se queda quieto el playhead si se ve, o la orilla izquierda.
        """
        # Se aleja hasta ZOOM_MIN, o hasta donde cabe todo si eso queda más
        # lejos: con una secuencia de horas, alejar después de ajustar
        # brincaba de regreso a 0.5 px/s y el final volvía a quedar fuera.
        ajuste = self._fit_pps()
        piso = ZOOM_MIN if ajuste is None else min(ZOOM_MIN, ajuste)
        nuevo = max(piso, min(ZOOM_MAX, float(pixels_per_second)))
        if anchor_x is None:
            x_play = self.x_for(self.playhead)
            anchor_x = x_play if HEADER_WIDTH <= x_play <= self.width() else HEADER_WIDTH
        # El ancla siempre en el área del tiempo. Con el mouse sobre las
        # cabeceras, `time_for` daba el segundo 0 y el zoom lo dejaba escondido
        # detrás de ellas; ahí lo que se queda quieto es la orilla izquierda.
        anchor_x = max(float(HEADER_WIDTH), min(float(anchor_x), float(self.width())))
        t = self.time_for(anchor_x)
        self.pixels_per_second = nuevo
        self.scroll_x = 0.0
        self.set_scroll(HEADER_WIDTH + t * nuevo - anchor_x)
        self.update()

    def zoom_in(self) -> None:
        self.set_zoom(self.pixels_per_second * ZOOM_STEP)

    def zoom_out(self) -> None:
        self.set_zoom(self.pixels_per_second / ZOOM_STEP)

    def _fit_pps(self) -> float | None:
        """El zoom con el que cabe toda la secuencia; None si está vacía."""
        duracion = self.sequence.duration
        if duracion <= 0:
            return None
        return min(ZOOM_MAX, max(200.0, self.view_width() - 16) / duracion)

    def fit(self) -> None:
        """Que quepa toda la secuencia, desde el principio.

        Sin el piso de ZOOM_MIN: con él, una hora pedía 1800 px de vista, y en
        una ventana normal «ajustar» dejaba fuera el final de un podcast.
        """
        ajuste = self._fit_pps()
        if ajuste is not None:
            self.pixels_per_second = ajuste
        self.scroll_x = 0.0
        self.set_scroll(0.0)
        self.update()

    def ensure_visible(self, t: float, margin: float = 24.0) -> None:
        """Corre la vista lo justo para que se vea `t`."""
        x = self.x_for(t)
        if x < HEADER_WIDTH + margin:
            self.set_scroll(self.scroll_x - (HEADER_WIDTH + margin - x))
        elif x > self.width() - margin:
            self.set_scroll(self.scroll_x + (x - (self.width() - margin)))

    def _follow(self, antes: float, t: float) -> None:
        """Si el playhead se sale de la vista, la vista pasa de página.

        Como en Premiere: al reproducir, cuando el playhead llega a la orilla
        derecha, salta y queda cerca de la izquierda. No se arrastra con cada
        cuadro, que marea.

        No le pelea la vista a quien la mueve: si uno la corrió con la rueda o
        la barra para mirar otra parte, el cuadro siguiente ya no se la
        regresa (`_view_moved`). Tampoco con algo a medias —arrastrando, con
        la barra agarrada, o con un clic o un rectángulo pendientes en un
        hueco, que guardan pixeles—; pero en cuanto eso termina, el siguiente
        cuadro sí pasa de página. Antes se deducía «uno movió la vista» de
        «el playhead no se ve», y arrastrar el playhead en la regla más allá
        de la orilla dejaba el play sin seguirlo nunca.
        """
        if abs(t - antes) * self.pixels_per_second > self.view_width():
            self._view_moved = False        # un salto: Inicio, Fin, un marcador…
        if (self._scrubbing or self._drag is not None or self._marquee is not None
                or self.scroll_held or self.width() <= HEADER_WIDTH):
            return
        x = self.x_for(t)
        if HEADER_WIDTH <= x <= self.width() - 8:
            self._view_moved = False        # se ve: lo que siga, se sigue
            return
        if self._view_moved:
            return
        self.set_scroll(t * self.pixels_per_second - self.view_width() * 0.1)

    def reset_follow(self) -> None:
        """Al dar play la vista vuelve a seguir al playhead, aunque se hubiera
        movido a mano."""
        self._view_moved = False

    def user_scrolled(self, pixels: float) -> None:
        """La vista la mueve uno, con la barra o la rueda."""
        self._view_moved = True
        self.set_scroll(pixels)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.set_scroll(self.scroll_x)      # al crecer puede sobrar desplazamiento
        self.set_scroll_y(self.scroll_y)

    def set_tool(self, tool: str) -> None:
        self.tool = tool
        cursores = {TOOL_RAZOR: Qt.CrossCursor, TOOL_SLIP: Qt.SplitHCursor}
        self.setCursor(cursores.get(tool, Qt.ArrowCursor))

    def select(self, item, keep_extra: bool = False) -> None:
        if not keep_extra:
            self.extra = []
            self.ignore_link = False
        if item is not None:
            self.selected_gap = None
        if item is not self.selected:
            self.selected = item
            self.selection_changed.emit(item)
        self.update()

    def toggle_extra(self, item) -> None:
        """Ctrl+clic: suma o quita un elemento de la selección."""
        if item is self.selected:
            siguiente = self.extra.pop(0) if self.extra else None
            self.selected = siguiente
            self.selection_changed.emit(siguiente)
        elif any(item is x for x in self.extra):
            self.extra = [x for x in self.extra if x is not item]
        elif self.selected is None:
            self.selected = item
            self.selection_changed.emit(item)
        else:
            self.extra.append(item)
        self.update()

    def selected_items(self, with_links: bool = True) -> list:
        """Todo lo seleccionado; con sus enlazados salvo que fue Alt+clic."""
        base = [x for x in [self.selected, *self.extra] if x is not None]
        if with_links and not self.ignore_link and self.linked_selection:
            return self.sequence.with_linked(base)
        return base

    def _is_selected(self, item) -> tuple[bool, bool]:
        """(seleccionado directo, seleccionado por enlace)."""
        directo = item is self.selected or any(item is x for x in self.extra)
        if directo or self.ignore_link or not self.linked_selection:
            return directo, False
        return False, any(item is x for x in self.selected_items())

    def refresh(self) -> None:
        """Tras cambiar la secuencia por fuera (deshacer, importar…)."""
        self.setMinimumHeight(self._min_height())
        self._check_gap()
        self.set_scroll_y(self.scroll_y)
        self.set_scroll(self.scroll_x)      # la duración pudo cambiar: y con ella la barra
        self.update()

    # --- geometría de pistas ---------------------------------------------

    def track_height(self, index: int) -> float:
        """El alto de esa pista: cada una trae el suyo (`Track.height`)."""
        return float(clamp_height(getattr(self.sequence.tracks[index], "height", TRACK_HEIGHT)))

    def _track_top(self, index: int) -> float:
        y = RULER_HEIGHT + TRACK_GAP - self.scroll_y
        for i in range(index):
            y += self.track_height(i) + TRACK_GAP
        return y

    def _track_index_at(self, y: float) -> int | None:
        if y < RULER_HEIGHT:
            return None
        arriba = RULER_HEIGHT + TRACK_GAP - self.scroll_y
        for index in range(len(self.sequence.tracks)):
            alto = self.track_height(index)
            if arriba <= y < arriba + alto + TRACK_GAP:
                return index
            arriba += alto + TRACK_GAP
        return None

    def content_height(self) -> float:
        """Lo que miden la regla y todas las pistas juntas."""
        return (RULER_HEIGHT + TRACK_GAP + 10
                + sum(self.track_height(i) + TRACK_GAP for i in range(len(self.sequence.tracks))))

    def _min_height(self) -> int:
        """Como siempre: cabe cada pista a su alto de fábrica. Si son más altas, se desplaza."""
        return int(RULER_HEIGHT + len(self.sequence.tracks) * (TRACK_HEIGHT + TRACK_GAP) + 10)

    def max_scroll_y(self) -> float:
        return max(0.0, self.content_height() - self.height())

    def set_scroll_y(self, pixels: float) -> None:
        pixels = max(0.0, min(float(pixels), self.max_scroll_y()))
        if abs(pixels - self.scroll_y) > 1e-6:
            self.scroll_y = pixels
            self.update()

    def ensure_track_visible(self, index: int) -> None:
        if not 0 <= index < len(self.sequence.tracks):
            return
        arriba = self._track_top(index) + self.scroll_y
        abajo = arriba + self.track_height(index)
        if arriba < self.scroll_y + RULER_HEIGHT:
            self.set_scroll_y(arriba - RULER_HEIGHT - TRACK_GAP)
        elif abajo > self.scroll_y + self.height():
            self.set_scroll_y(abajo - self.height() + TRACK_GAP)

    def set_thumb_mode(self, modo: str) -> None:
        if modo in THUMB_MODES and modo != self.thumb_mode:
            self.thumb_mode = modo
            try:
                from vortex_studio.ui.settings import save_settings
                save_settings({"miniaturas": modo})
            except Exception:
                pass
            self.update()

    # --- huecos -------------------------------------------------------------

    def select_gap(self, track, start: float, end: float) -> None:
        """Selecciona el hueco vacío entre dos clips (Supr lo cierra con rizo)."""
        self.select(None)
        self.selected_gap = {"track": track, "start": start, "end": end}
        self.update()

    def _check_gap(self) -> None:
        """Si la edición cambió o tapó el hueco, ya no hay hueco seleccionado."""
        g = self.selected_gap
        if g is None:
            return
        vivo = any(g["track"] is t for t in self.sequence.tracks)
        actual = gap_at(g["track"], (g["start"] + g["end"]) / 2) if vivo else None
        if actual is None or abs(actual[0] - g["start"]) > 1e-6 or abs(actual[1] - g["end"]) > 1e-6:
            self.selected_gap = None

    def gap_at_point(self, x: float, y: float):
        """(pista, inicio, fin) del hueco bajo ese punto, o None."""
        indice = self._track_index_at(y)
        if indice is None or x < HEADER_WIDTH:
            return None
        pista = self.sequence.tracks[indice]
        if pista.locked or self._item_at(x, y)[1] is not None:
            return None
        hueco = gap_at(pista, self.time_for(x))
        return (pista, *hueco) if hueco else None

    def _item_at(self, x: float, y: float):
        """Devuelve (índice de pista, item, zona) o (None, None, "")."""
        index = self._track_index_at(y)
        if index is None:
            return None, None, ""

        for item in reversed(self.sequence.tracks[index].clips):
            left, right = self.x_for(item.start), self.x_for(item.end)
            if left <= x <= right:
                if x - left <= EDGE_GRAB:
                    return index, item, "inicio"
                if right - x <= EDGE_GRAB:
                    return index, item, "fin"
                return index, item, "cuerpo"
        return index, None, ""

    # --- dibujo -----------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), BG)

        # Las pistas primero: con desplazamiento vertical pasan por debajo de la regla.
        self._draw_tracks(painter)
        painter.fillRect(QRectF(0, 0, self.width(), RULER_HEIGHT), BG)
        self._draw_ruler(painter)
        self._draw_markers(painter)
        if not any(t.clips for t in self.sequence.tracks):
            self._draw_empty_hint(painter)
        # Lo que va encima del tiempo no puede pisar las cabeceras: con la
        # vista corrida, el rango y el playhead quedarían sobre los botones.
        painter.setClipRect(QRectF(HEADER_WIDTH - 5, 0, self.width(), self.height()))
        self._draw_marker_labels(painter)
        self._draw_range(painter)
        self._draw_snap(painter)
        self._draw_playhead(painter)
        self._draw_marquee(painter)
        painter.end()

    def _draw_empty_hint(self, painter: QPainter) -> None:
        """Un timeline vacío dice qué hacer, en vez de quedarse en negro."""
        painter.setPen(DIM_TEXT)
        painter.setFont(QFont("", 10))
        area = QRectF(HEADER_WIDTH, RULER_HEIGHT, self.view_width(), self.height() - RULER_HEIGHT)
        painter.drawText(area, Qt.AlignCenter,
                         "Arrastra aquí videos, audios o imágenes del panel de medios\n"
                         "o impórtalos con Ctrl+I")

    def _draw_ruler(self, painter: QPainter) -> None:
        painter.fillRect(0, 0, self.width(), RULER_HEIGHT, RULER_BG)
        painter.setFont(_mono(9))

        step = self._ruler_step()
        painter.save()
        painter.setClipRect(QRectF(HEADER_WIDTH - 2, 0, self.width(), RULER_HEIGHT))
        t = max(0.0, (self.time_for(HEADER_WIDTH) // step - 1) * step)
        while self.x_for(t) < self.width():
            x = self.x_for(t)
            painter.setPen(QPen(RULER_TICK, 1))
            painter.drawLine(QPointF(x, RULER_HEIGHT - 14), QPointF(x, RULER_HEIGHT - 3))
            painter.setPen(DIM_TEXT)
            etiqueta = self._ruler_label(t, step)
            # Una etiqueta cortada en la orilla («01» por «01:00») confunde más
            # de lo que ayuda: si no cabe entera, solo va la rayita. En las dos
            # orillas: con la vista corrida, la de la izquierda quedaba a medias
            # detrás de las cabeceras.
            izquierda = x + 4
            derecha = izquierda + painter.fontMetrics().horizontalAdvance(etiqueta)
            if izquierda >= HEADER_WIDTH - 2 and derecha <= self.width():
                painter.drawText(QPointF(izquierda, RULER_HEIGHT - 9), etiqueta)
            t += step
        painter.restore()
        self._draw_render_bar(painter)

    @staticmethod
    def _ruler_label(t: float, step: float) -> str:
        """«00:04» en la regla; el código de tiempo completo ya está en el monitor."""
        centesimas = int(round(t * 100))
        horas, resto = divmod(centesimas, 360000)
        minutos, resto = divmod(resto, 6000)
        segundos = resto / 100
        base = f"{horas}:{minutos:02d}" if horas else f"{minutos:02d}"
        if step < 1:
            return f"{base}:{segundos:04.1f}"
        return f"{base}:{int(segundos):02d}"

    def _draw_render_bar(self, painter: QPainter) -> None:
        """La barra de Premiere: verde renderizado, rojo pesado, amarillo ligero."""
        colores = {"listo": QColor("#4fb866"), 2: QColor("#d9534f"), 1: QColor("#e0b43c")}
        for inicio, fin, estado in self.render_bar:
            color = colores.get(estado)
            if color is None:
                continue
            x0, x1 = max(HEADER_WIDTH, self.x_for(inicio)), min(self.width(), self.x_for(fin))
            if x1 > x0:
                painter.fillRect(QRectF(x0, RULER_HEIGHT - 3, x1 - x0, 3), color)

    def _draw_markers(self, painter: QPainter) -> None:
        """Los marcadores van clavados en la regla, con su línea hacia abajo."""
        for marker in self.sequence.markers:
            x = self.x_for(marker.time)
            if x < HEADER_WIDTH or x > self.width():
                continue

            painter.setPen(QPen(QColor(marker.color), 1, Qt.DotLine))
            painter.drawLine(QPointF(x, RULER_HEIGHT), QPointF(x, self.height()))

            banderita = QPainterPath()
            banderita.moveTo(x, RULER_HEIGHT)
            banderita.lineTo(x - 5, RULER_HEIGHT - 8)
            banderita.lineTo(x + 5, RULER_HEIGHT - 8)
            banderita.closeSubpath()
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(marker.color))
            painter.drawPath(banderita)

    def _draw_marker_labels(self, painter: QPainter) -> None:
        """El nombre de cada marcador, en una etiqueta encima de las pistas.

        Va después de pintar las pistas y no junto con la banderita: antes se
        dibujaba primero y el fondo de la primera pista lo tapaba, así que el
        nombre nunca se veía.
        """
        painter.setFont(QFont("", 7))
        metricas = painter.fontMetrics()
        for marker in self.sequence.markers:
            x = self.x_for(marker.time)
            if not marker.name or x < HEADER_WIDTH or x > self.width():
                continue
            etiqueta = marker.name[:22] + (" ✎" if marker.note else "")
            caja = QRectF(x + 3, RULER_HEIGHT + 1, metricas.horizontalAdvance(etiqueta) + 8, 13)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(marker.color))
            painter.drawRoundedRect(caja, 3, 3)
            painter.setPen(MARKER_TEXT)
            painter.drawText(caja, Qt.AlignCenter, etiqueta)

    def _ruler_step(self) -> float:
        """Separación entre marcas, para que no se encimen al alejar el zoom.

        Llega a días porque «ajustar» ya no tiene piso: con una secuencia de
        varias horas, las marcas de una hora quedaban a unos pixeles y las
        etiquetas se encimaban.
        """
        for step in (0.5, 1, 2, 5, 10, 30, 60, 300, 600, 1800,
                     3600, 7200, 10800, 21600, 43200, 86400):
            if step * self.pixels_per_second >= 110:
                return float(step)
        return 86400.0 * math.ceil(110 / (86400.0 * self.pixels_per_second))

    def _draw_tracks(self, painter: QPainter) -> None:
        dragging = self._drag["item"] if self._drag else None

        for index, track in enumerate(self.sequence.tracks):
            y = self._track_top(index)
            alto = self.track_height(index)
            if y + alto < RULER_HEIGHT or y > self.height():
                continue

            # Al arrastrar, las pistas donde sí cabe lo que traes se aclaran.
            highlight = dragging is not None and isinstance(dragging, ACCEPTS.get(track.kind, ()))
            painter.setPen(Qt.NoPen)
            painter.setBrush(TRACK_BG_TARGET if highlight else TRACK_BG)
            painter.drawRoundedRect(QRectF(HEADER_WIDTH - 2, y, self.width() - HEADER_WIDTH,
                                           alto), 6, 6)

            self._draw_header(painter, index, track, y)

            painter.save()
            painter.setClipRect(QRectF(HEADER_WIDTH, max(y, RULER_HEIGHT),
                                       self.width() - HEADER_WIDTH, alto))
            apagada = not track.enabled or (track.kind == "audio" and (
                track.muted or (any(t.solo for t in self.sequence.audio_tracks())
                                and not track.solo)))
            if apagada:
                painter.setOpacity(0.45)
            for clip in track.clips:
                self._draw_clip(painter, clip, y, _color_for(track, clip), track.kind, alto)
            if track.kind == "video":
                self._draw_dissolves(painter, track, y, alto)
            painter.setOpacity(1.0)
            self._draw_gap(painter, track, y, alto)
            if track.locked:
                painter.setPen(QPen(LOCKED_HATCH, 1))
                x = HEADER_WIDTH - (y % 12)
                while x < self.width():
                    painter.drawLine(QPointF(x, y + alto), QPointF(x + alto, y))
                    x += 12
            painter.restore()

    # --- cabecera de pista --------------------------------------------------

    def _draw_gap(self, painter: QPainter, track, y: float, alto: float) -> None:
        g = self.selected_gap
        if g is None or g["track"] is not track:
            return
        rect = QRectF(self.x_for(g["start"]), y + 2, (g["end"] - g["start"]) * self.pixels_per_second,
                      alto - 4)
        painter.setPen(QPen(SELECTED, 1.2, Qt.DashLine))
        painter.setBrush(QColor(255, 255, 255, 34))
        painter.drawRoundedRect(rect, 4, 4)

    def header_buttons(self, index: int) -> list[tuple[str, QRectF]]:
        """(interruptor, rectángulo) de cada botón de la cabecera de la pista."""
        track = self.sequence.tracks[index]
        y = self._track_top(index) + (self.track_height(index) - BUTTON) / 2
        nombres = TRACK_BUTTONS.get(track.kind, ())
        x = HEADER_WIDTH - 6 - len(nombres) * (BUTTON + 3)
        salida = []
        for nombre in nombres:
            salida.append((nombre, QRectF(x, y, BUTTON, BUTTON)))
            x += BUTTON + 3
        return salida

    def target_rect(self, index: int) -> QRectF:
        """La píldora del nombre de la pista: clic = pista de destino o no."""
        y = self._track_top(index) + (self.track_height(index) - 18) / 2
        return QRectF(8, y, 30, 18)

    def _draw_header(self, painter: QPainter, index: int, track, y: float) -> None:
        """Cabecera mínima: el nombre con su puntito y los botones sin caja.

        Los botones se ven tenues mientras están en su estado normal y toman
        color solo cuando algo está fuera de lo normal (oculta, bloqueada, en
        silencio o en solo), que es lo único que hay que notar de un vistazo.
        """
        painter.setFont(_mono(10))
        # El nombre es también el interruptor de pista de destino, como el
        # V1/A1 de Premiere: resaltado = ahí caen insertar y sobrescribir.
        caja = self.target_rect(index)
        destino = getattr(track, "target", True)
        if destino:
            painter.setPen(Qt.NoPen)
            painter.setBrush(TARGET_ON)
            painter.drawRoundedRect(caja, 4, 4)
        painter.setPen(QColor("#ffffff") if destino else
                       (DIM_TEXT if track.enabled else QColor(theme.APAGADO)))
        painter.drawText(caja, Qt.AlignCenter, track.name)

        for nombre, rect in self.header_buttons(index):
            valor = getattr(track, nombre)
            # "enabled" se prende al revés que los demás: encendido es lo normal.
            resaltado = (not valor) if nombre == "enabled" else valor
            if resaltado:
                fondo = QColor(BUTTON_ON[nombre])
                fondo.setAlpha(38)
                painter.setPen(Qt.NoPen)
                painter.setBrush(fondo)
                painter.drawRoundedRect(rect, 4, 4)
            color = BUTTON_ON[nombre] if resaltado else QColor(theme.APAGADO)
            self._draw_button_icon(painter, nombre, rect, color, valor)

    @staticmethod
    def _draw_button_icon(painter: QPainter, nombre: str, rect: QRectF,
                          color: QColor, valor: bool) -> None:
        c = rect.center()
        painter.setPen(QPen(color, 1.3))
        painter.setBrush(Qt.NoBrush)
        if nombre == "enabled":
            ojo = QPainterPath()
            ojo.moveTo(c.x() - 6, c.y())
            ojo.quadTo(c.x(), c.y() - 6, c.x() + 6, c.y())
            ojo.quadTo(c.x(), c.y() + 6, c.x() - 6, c.y())
            painter.drawPath(ojo)
            painter.setBrush(color)
            painter.drawEllipse(c, 1.8, 1.8)
            if not valor:
                painter.drawLine(QPointF(c.x() - 6, c.y() + 5), QPointF(c.x() + 6, c.y() - 5))
        elif nombre == "locked":
            painter.drawRect(QRectF(c.x() - 4, c.y() - 1, 8, 6))
            arco = QPainterPath()
            arco.moveTo(c.x() - 2.5, c.y() - 1)
            arco.lineTo(c.x() - 2.5, c.y() - 3.5)
            arco.arcTo(QRectF(c.x() - 2.5, c.y() - 6, 5, 5), 180, -180)
            arco.lineTo(c.x() + 2.5, c.y() - (1 if valor else 3))
            painter.drawPath(arco)
        else:
            painter.setFont(QFont("", 7, QFont.Bold))
            painter.drawText(rect, Qt.AlignCenter, "M" if nombre == "muted" else "S")

    def _draw_clip(self, painter: QPainter, clip, y: float, color: QColor,
                   track_kind: str = "video", height: float = TRACK_HEIGHT) -> None:
        rect = QRectF(self.x_for(clip.start), y + 3,
                      clip.duration * self.pixels_per_second, height - 6)
        if rect.right() < HEADER_WIDTH or rect.left() > self.width():
            return

        chosen, por_enlace = self._is_selected(clip)
        borde, tinta = _tints(color)
        if chosen:
            borde = SELECTED
        elif por_enlace:
            borde = LINKED_SELECTED
        painter.setPen(QPen(borde, 1.5 if chosen or por_enlace else 1))
        painter.setBrush(color.lighter(135) if chosen or por_enlace else color)
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)

        if track_kind == "audio" and rect.width() > 8:
            self._draw_wave(painter, clip, rect)
        elif (track_kind == "video" and height >= HEIGHT_THUMBS and rect.width() > 24
              and self.thumb_mode != THUMB_NONE and type(clip) is Clip):
            self._draw_thumbs(painter, clip, rect)

        self._draw_fades(painter, clip, rect)
        self._draw_band(painter, clip, rect, track_kind)     # volumen u opacidad
        self._draw_keyframes(painter, clip, rect)

        self._draw_clip_markers(painter, clip, rect)

        # El archivo ya no está donde se dejó: rayado rojo y la palabra
        # «Falta», para que no se confunda con un clip negro a propósito.
        falta = str(getattr(clip, "source", "")) in getattr(self, "missing", ())
        if falta:
            painter.save()
            painter.setClipRect(rect)
            painter.setPen(QPen(MISSING, 1.2))
            paso = 9
            x = rect.left() - rect.height()
            while x < rect.right():
                painter.drawLine(QPointF(x, rect.bottom()), QPointF(x + rect.height(), rect.top()))
                x += paso
            painter.restore()

        if rect.width() > 34:
            painter.setPen(tinta)
            fuente = QFont()
            fuente.setPixelSize(11)
            painter.setFont(fuente)
            # En audio el nombre va arriba y la onda debajo; en lo demás, al centro.
            if track_kind == "audio":
                letrero = QRectF(rect.left() + 10, rect.top() + 1, rect.width() - 18, 14)
            else:
                letrero = rect.adjusted(10, 0, -8, 0)
            painter.drawText(letrero, Qt.AlignLeft | Qt.AlignVCenter,
                             f"Falta · {clip.name}" if falta else clip.name)
            # Enlazado lleva un eslabón junto al nombre: se nota sin ocupar
            # lugar, igual que el subrayado de antes pero sin ensuciar la letra.
            if getattr(clip, "link", "") and rect.width() > 70:
                ancho = min(painter.fontMetrics().horizontalAdvance(clip.name), letrero.width())
                caja = QRectF(letrero.left() + ancho + 6, letrero.center().y() - 5, 10, 10)
                if caja.right() < rect.right() - 6:
                    eslabon = QColor(tinta)
                    eslabon.setAlpha(140)
                    draw_icon(painter, "enlace", caja, eslabon)

        desfase = link_offset(self.sequence, clip)
        if abs(desfase) > 1e-6 and rect.width() > 40:
            cuadros = round(desfase * self.sequence.fps)
            painter.setPen(OFFSET_TAG)
            painter.setFont(QFont("", 7, QFont.Bold))
            painter.drawText(rect.adjusted(6, 1, -6, 0), Qt.AlignLeft | Qt.AlignTop,
                             f"{cuadros:+d}")

        velocidad = getattr(clip, "speed", 1.0)
        if velocidad != 1.0 and rect.width() > 60:
            painter.setPen(SPEED_TAG)
            painter.setFont(QFont("", 7, QFont.Bold))
            etiqueta = "❄" if velocidad == 0 else f"{velocidad:g}×"
            painter.drawText(rect.adjusted(0, 0, -6, 0),
                             Qt.AlignRight | Qt.AlignVCenter, etiqueta)

    def _draw_dissolves(self, painter: QPainter, track, y: float, alto: float = TRACK_HEIGHT) -> None:
        """La transición se dibuja a caballo sobre el corte, con su moño.

        Se pinta después de los clips y no dentro de cada uno porque
        pertenece a los dos: cruza el corte por igual hacia ambos lados.
        """
        for clip in track.clips:
            cruce = getattr(clip, "dissolve", 0.0)
            if cruce <= 0 or track.before(clip) is None:
                continue

            ancho = cruce * self.pixels_per_second
            rect = QRectF(self.x_for(clip.start) - ancho / 2, y + 2,
                          ancho, alto - 4)
            if rect.right() < HEADER_WIDTH or rect.left() > self.width():
                continue

            painter.setPen(QPen(DISSOLVE_EDGE, 1))
            painter.setBrush(DIP_FILLS.get(str(getattr(clip, "transition", "")), DISSOLVE))
            painter.drawRect(rect)

            # El moño: dos diagonales cruzadas, como en cualquier editor.
            painter.setPen(QPen(DISSOLVE_EDGE, 1))
            painter.drawLine(rect.topLeft(), rect.bottomRight())
            painter.drawLine(rect.bottomLeft(), rect.topRight())

    def _draw_clip_markers(self, painter: QPainter, clip, rect: QRectF) -> None:
        """Los marcadores del clip: una muesca de color en la orilla de arriba."""
        for marker in getattr(clip, "markers", ()) or ():
            x = self.x_for(clip.start + marker.time)
            if x < max(HEADER_WIDTH, rect.left()) or x > min(self.width(), rect.right()):
                continue
            muesca = QPainterPath()
            muesca.moveTo(x - 4, rect.top())
            muesca.lineTo(x + 4, rect.top())
            muesca.lineTo(x, rect.top() + 6)
            muesca.closeSubpath()
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(marker.color))
            painter.drawPath(muesca)

    def markers_near(self, x: float, y: float):
        """(marcador, dueño) bajo el cursor: en la regla o dentro de un clip."""
        tolerancia = 5 / self.pixels_per_second
        t = self.time_for(x)
        if y < RULER_HEIGHT + 12:
            marcador = next((m for m in self.sequence.markers
                             if abs(m.time - t) <= tolerancia), None)
            if marcador is not None:
                return marcador, None
        _, item, _ = self._item_at(x, y)
        if item is not None:
            marcador = next((m for m in getattr(item, "markers", ()) or ()
                             if abs(item.start + m.time - t) <= tolerancia), None)
            if marcador is not None:
                return marcador, item
        return None, None

    def event(self, event) -> bool:
        """El nombre y la nota del marcador, al pasar el cursor encima."""
        if event.type() == QEvent.ToolTip:
            pos = event.position() if hasattr(event, "position") else event.pos()
            if pos.x() < HEADER_WIDTH:
                indice = self._track_index_at(pos.y())
                for nombre, rect in (self.header_buttons(indice) if indice is not None else ()):
                    if rect.contains(pos):
                        QToolTip.showText(event.globalPos(), BUTTON_TIPS[nombre], self)
                        return True
            marcador, _ = self.markers_near(pos.x(), pos.y())
            if marcador is not None and (marcador.name or marcador.note):
                texto = marcador.name or "Marcador"
                if marcador.note:
                    texto += "\n" + marcador.note
                QToolTip.showText(event.globalPos(), texto, self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)

    def _draw_keyframes(self, painter: QPainter, clip, rect: QRectF) -> None:
        """Rombos en la orilla de abajo, uno por instante animado.

        Van dentro del clip y no en una pista aparte: así se ve de un vistazo
        qué clips están animados sin tener que desplegar nada.
        """
        tiempos = animate.all_key_times(clip)
        if not tiempos:
            return

        y = rect.bottom() - 4
        painter.setPen(Qt.NoPen)
        painter.setBrush(MARKER)
        for local in tiempos:
            x = self.x_for(clip.start + local)
            if x < max(HEADER_WIDTH, rect.left()) or x > min(self.width(), rect.right()):
                continue
            rombo = QPainterPath()
            rombo.moveTo(x, y - 4)
            rombo.lineTo(x + 4, y)
            rombo.lineTo(x, y + 4)
            rombo.lineTo(x - 4, y)
            rombo.closeSubpath()
            painter.drawPath(rombo)

    def _draw_fades(self, painter: QPainter, clip, rect: QRectF) -> None:
        """Los fundidos se dibujan como cuñas oscuras en las puntas.

        Es la forma en que se leen de un vistazo en cualquier editor: la
        cuña muestra hacia dónde baja la opacidad sin tener que abrir nada.
        """
        entrada = getattr(clip, "fade_in", 0.0)
        salida = getattr(clip, "fade_out", 0.0)
        if entrada <= 0 and salida <= 0:
            return

        painter.save()
        painter.setClipRect(rect)
        painter.setPen(QPen(FADE_EDGE, 1))
        painter.setBrush(FADE)

        if entrada > 0:
            ancho = min(entrada, clip.duration) * self.pixels_per_second
            cuna = QPainterPath()
            cuna.moveTo(rect.left(), rect.top())
            cuna.lineTo(rect.left() + ancho, rect.top())
            cuna.lineTo(rect.left(), rect.bottom())
            cuna.closeSubpath()
            painter.drawPath(cuna)

        if salida > 0:
            ancho = min(salida, clip.duration) * self.pixels_per_second
            cuna = QPainterPath()
            cuna.moveTo(rect.right(), rect.top())
            cuna.lineTo(rect.right() - ancho, rect.top())
            cuna.lineTo(rect.right(), rect.bottom())
            cuna.closeSubpath()
            painter.drawPath(cuna)

        painter.restore()

    def _draw_wave(self, painter: QPainter, clip, rect: QRectF) -> None:
        """Dibuja la onda del clip, recortada a la parte que se ve.

        Cada columna de pixeles toma el mínimo y el máximo de **todos** los
        cubos que le tocan. Con el zoom muy afuera un pixel cubre muchos
        cubos, y tomar solo uno —como antes— se saltaba los golpes que
        cayeran entre columna y columna.

        La onda ya está calculada: hacer zoom solo cambia qué pedazo del
        arreglo se lee, nunca se vuelve a decodificar.
        """
        data = self._wave_for(clip.source)
        if data is None or data.ndim != 2 or data.shape[1] == 0:
            return

        visible = rect.intersected(QRectF(HEADER_WIDTH, rect.top(),
                                          self.width() - HEADER_WIDTH, rect.height()))
        if visible.width() < 2:
            return

        # Con letrero, la onda va debajo del nombre y no encima de él.
        area = rect.adjusted(0, 15, 0, -3) if rect.width() > 34 else rect.adjusted(0, 3, 0, -3)
        middle = area.center().y()
        half = max(1.0, area.height() / 2)
        velocidad = getattr(clip, "speed", 1.0) or 1.0
        entrada = getattr(clip, "in_point", 0.0)
        cubos_por_pixel = velocidad * PEAKS_PER_SECOND / self.pixels_per_second
        total = data.shape[1]

        # Barras de 3 px cada 5 px, como en el diseño. Cada barra toma el pico
        # de todos los cubos de sus 5 pixeles, por la misma razón de arriba.
        paso = 5
        painter.save()
        painter.setClipRect(rect.adjusted(1, 0, -1, 0), Qt.IntersectClip)
        painter.setPen(Qt.NoPen)
        painter.setBrush(WAVE)
        x = rect.left() + int((visible.left() - rect.left()) // paso) * paso
        while x < visible.right():
            # De pixel a tiempo del clip, y de ahí a tiempo del archivo.
            dentro = (x - rect.left()) / self.pixels_per_second
            desde = int((entrada + dentro * velocidad) * PEAKS_PER_SECOND)
            hasta = max(desde + 1, int(desde + cubos_por_pixel * paso))
            desde, hasta = max(0, desde), min(total, hasta)
            if hasta > desde:
                bajo = float(data[0, desde:hasta].min())
                alto = float(data[1, desde:hasta].max())
                pico = max(abs(bajo), abs(alto))
                medio_alto = max(1.0, _wave_level(pico) * half)
                painter.drawRoundedRect(QRectF(x + 1, middle - medio_alto, 3, medio_alto * 2),
                                        1, 1)
            x += paso
        painter.restore()

    def _draw_thumbs(self, painter: QPainter, clip, rect: QRectF) -> None:
        """Miniaturas dentro del clip: al inicio, inicio y fin, o continuas.

        Solo se pintan las que ya están en el caché; las que faltan se piden
        al hilo y el timeline se repinta cuando llegan. Nunca se decodifica aquí.
        """
        zona = rect.adjusted(2, 2, -2, -2)
        visible = zona.intersected(QRectF(HEADER_WIDTH, zona.top(),
                                          self.width() - HEADER_WIDTH, zona.height()))
        if visible.width() < 4 or zona.height() < 12:
            return
        velocidad = getattr(clip, "speed", 1.0) or 0.0
        entrada = getattr(clip, "in_point", 0.0)
        ancho_mini = max(8.0, zona.height() * 16 / 9)
        cuadro = 1.0 / max(1.0, self.sequence.fps)
        fin_fuente = max(entrada, entrada + clip.duration * velocidad - cuadro)
        if self.thumb_mode == THUMB_START:
            ranuras = [(zona.left(), entrada)]
        elif self.thumb_mode == THUMB_ENDS:
            ranuras = [(zona.left(), entrada)]
            if zona.width() >= ancho_mini * 2:
                ranuras.append((zona.right() - ancho_mini, fin_fuente))
        else:
            ranuras = []
            x = zona.left() + int((visible.left() - zona.left()) // ancho_mini) * ancho_mini
            while x < visible.right():
                dentro = (x - rect.left()) / self.pixels_per_second
                ranuras.append((x, min(entrada + dentro * velocidad, fin_fuente)))
                x += ancho_mini
        painter.save()
        painter.setClipRect(zona, Qt.IntersectClip)
        for x, t_fuente in ranuras:
            if x + ancho_mini < visible.left() or x > visible.right():
                continue
            imagen = self.thumbs.get(clip.source, t_fuente)
            if imagen is None:
                continue
            destino = QRectF(x, zona.top(), ancho_mini, zona.height())
            painter.drawImage(destino, imagen)
        painter.restore()
        # Banda oscura detrás del nombre para que se lea sobre la imagen.
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 120))
        painter.drawRect(QRectF(zona.left(), zona.top(), zona.width(), 14))

    def _wave_for(self, source):
        return self.waves.get(source)

    def _draw_range(self, painter: QPainter) -> None:
        """Marcas de entrada y salida: oscurece lo de fuera, resalta lo de dentro."""
        if self.mark_in is None and self.mark_out is None:
            return

        start = self.mark_in if self.mark_in is not None else 0.0
        end = self.mark_out if self.mark_out is not None else self.sequence.duration
        x0, x1 = self.x_for(start), self.x_for(end)
        body = QRectF(0, RULER_HEIGHT, self.width(), self.height() - RULER_HEIGHT)

        painter.setPen(Qt.NoPen)
        painter.setBrush(OUTSIDE)
        if self.mark_in is not None:
            painter.drawRect(QRectF(HEADER_WIDTH, body.top(),
                                    max(0.0, x0 - HEADER_WIDTH), body.height()))
        if self.mark_out is not None:
            painter.drawRect(QRectF(x1, body.top(),
                                    max(0.0, self.width() - x1), body.height()))

        painter.setBrush(RANGE_FILL)
        painter.drawRect(QRectF(x0, 0, max(0.0, x1 - x0), RULER_HEIGHT))

        painter.setPen(QPen(RANGE_EDGE, 1))
        for x, mark in ((x0, self.mark_in), (x1, self.mark_out)):
            if mark is not None:
                painter.drawLine(QPointF(x, 0), QPointF(x, self.height()))

    def _draw_snap(self, painter: QPainter) -> None:
        if self._snap_at is None:
            return
        painter.setPen(QPen(SNAP_LINE, 1, Qt.DashLine))
        x = self.x_for(self._snap_at)
        painter.drawLine(QPointF(x, RULER_HEIGHT), QPointF(x, self.height()))

    def _draw_playhead(self, painter: QPainter) -> None:
        x = self.x_for(self.playhead)
        if x < HEADER_WIDTH:
            return

        painter.setPen(QPen(PLAYHEAD, 1))
        painter.drawLine(QPointF(x, 4), QPointF(x, self.height()))

        painter.setPen(Qt.NoPen)
        painter.setBrush(PLAYHEAD)
        painter.drawRoundedRect(QRectF(x - 4.5, 1, 9, 9), 2, 2)

    # --- imantado ---------------------------------------------------------

    def _snap(self, t: float, ignore=None) -> float:
        ignorados = ignore if isinstance(ignore, list) else [ignore]
        return self._snap_many(t, ignorados)

    def _snap_many(self, t: float, ignorados: list) -> float:
        """Jala el tiempo hacia los puntos de interés que estén muy cerca.

        Sin esto es imposible pegar dos clips sin dejar un hueco de un par
        de milisegundos, que luego se ve como un parpadeo negro.
        """
        if not self.snapping:
            self._snap_at = None
            return self.sequence.snap_to_frame(t)
        candidates = [0.0, self.playhead]
        candidates += [m.time for m in self.sequence.markers]
        for track in self.sequence.tracks:
            for item in track.clips:
                candidates += [item.start + m.time for m in getattr(item, "markers", ()) or ()]
        if self.mark_in is not None:
            candidates.append(self.mark_in)
        if self.mark_out is not None:
            candidates.append(self.mark_out)
        for track in self.sequence.tracks:
            for item in track.clips:
                if not any(item is x for x in ignorados):
                    candidates += [item.start, item.end]

        tolerance = SNAP_PIXELS / self.pixels_per_second
        best = min(candidates, key=lambda c: abs(c - t))
        if abs(best - t) <= tolerance:
            self._snap_at = best
            return best

        self._snap_at = None
        return self.sequence.snap_to_frame(t)

    # --- interacción ------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.LeftButton:
            return

        pos = event.position()
        if pos.x() < HEADER_WIDTH:
            self._press_header(pos)
            return

        if pos.y() < RULER_HEIGHT:
            self._scrubbing = True
            self._scrub(pos.x())
            return

        if self.tool == TOOL_HAND:
            self._drag = {"zone": TOOL_HAND, "grab_x": pos.x(), "scroll": self.scroll_x,
                          "moved": False, "item": None}
            self.setCursor(Qt.ClosedHandCursor)
            return
        if self.tool == TOOL_ZOOM:
            factor = 1 / 1.6 if event.modifiers() & Qt.AltModifier else 1.6
            self.set_zoom(self.pixels_per_second * factor, pos.x())
            return

        index, item, zone = self._item_at(pos.x(), pos.y())

        if self.tool == TOOL_TRACK_FWD and index is not None:
            self._press_track_forward(index, pos, event)
            return

        # Lo de una pista bloqueada ni se selecciona: el clic mueve el
        # playhead, igual que en un hueco. Si en vez de soltar se arrastra,
        # es un rectángulo de selección.
        if item is None or self.sequence.tracks[index].locked:
            sumar = bool(event.modifiers() & Qt.ControlModifier)
            if not sumar:
                self.select(None)
            self._marquee = {"origin": QPointF(pos), "current": QPointF(pos), "add": sumar,
                             "active": False,
                             "before": [x for x in [self.selected, *self.extra] if x is not None]}
            return

        if self._band_press(index, item, zone, pos, event):     # banda de volumen u opacidad
            return

        if self.tool == TOOL_RAZOR:
            # Con Mayús corta todas las pistas, como la cuchilla de Premiere.
            todas = bool(event.modifiers() & Qt.ShiftModifier)
            self.cut_requested.emit(None if todas else item, self.time_for(pos.x()))
            return

        if event.modifiers() & Qt.ControlModifier:
            self.toggle_extra(item)
            return

        ya_estaba = item is self.selected or any(item is x for x in self.extra)
        if not ya_estaba:
            self.select(item)
        elif item is not self.selected:
            # Clic sobre uno de los que ya estaban: pasa a ser el principal
            # sin perder la selección múltiple, para poder arrastrar todos.
            resto = [x for x in [self.selected, *self.extra] if x is not item]
            self.selected, self.extra = item, resto
            self.selection_changed.emit(item)
        self.ignore_link = bool(event.modifiers() & Qt.AltModifier)
        self.update()

        if self.tool in EDGE_TOOLS and zone in ("inicio", "fin"):
            if self._press_edge_tool(index, item, zone, pos):
                return
        elif self.tool in EDGE_TOOLS:
            return          # con estas herramientas el cuerpo solo selecciona
        if self.tool == TOOL_SLIDE:
            self._drag = {"item": item, "track": index, "zone": TOOL_SLIDE,
                          "grab": self.time_for(pos.x()), "foto": self._snapshot(),
                          "socios": self._linked_partners(item), "moved": False}
            return

        if self.tool == TOOL_SLIP:
            if isinstance(item, Clip):
                self._drag = {
                    "item": item,
                    "track": index,
                    "zone": "slip",
                    "grab": self.time_for(pos.x()),
                    "in_point": item.in_point,
                    "partners": [(p, p.in_point) for p in self._partners(item)
                                 if isinstance(p, Clip)],
                    "moved": False,
                }
            return

        self._drag = {
            "item": item,
            "track": index,
            "zone": zone,
            "grab": self.time_for(pos.x()),
            "start": item.start,
            "duration": item.duration,
            "in_point": getattr(item, "in_point", None),
            "partners": [(p, p.start, p.duration, getattr(p, "in_point", None))
                         for p in self._partners(item)],
            "moved": False,
        }
        if zone == "inicio":
            # Recortar la cabeza se recalcula desde el estado de antes en cada
            # movimiento del mouse: los keyframes se recorren, y recorrerlos
            # sobre lo ya recorrido los iría arrastrando.
            from vortex_studio.model.commands import head_state
            self._drag["heads"] = {id(x): head_state(x)
                                   for x in [item, *self._partners(item)]}

    # --- herramientas de Premiere -------------------------------------------

    def _snapshot(self) -> list:
        """Todo lo que un recorte de Premiere puede cambiar, de todos los clips.

        Estas ediciones recorren lo de después y tocan a los vecinos, así que
        en cada movimiento del mouse se vuelve a partir de aquí: aplicarlas
        sobre lo ya aplicado las iría acumulando.
        """
        from vortex_studio.model.commands import head_state
        return [(clip, head_state(clip), getattr(clip, "speed", None))
                for track in self.sequence.tracks for clip in track.clips]

    def _restore_snapshot(self, foto: list) -> None:
        from vortex_studio.model.commands import restore_head
        for clip, estado, velocidad in foto:
            restore_head(clip, estado)
            if velocidad is not None:
                clip.speed = velocidad
        for track in self.sequence.tracks:
            track.clips.sort(key=lambda c: c.start)

    def _linked_partners(self, item, edge: str | None = None) -> list:
        """Los enlazados de `item` que se editan con él (y comparten ese borde)."""
        if self.ignore_link or not self.linked_selection:
            return []
        salida = []
        for otro in self.sequence.linked(item):
            pista = self.sequence.track_of(otro)
            if otro is item or pista is None or pista.locked:
                continue
            if edge == "fin" and abs(otro.end - item.end) > 1e-4:
                continue
            if edge == "inicio" and abs(otro.start - item.start) > 1e-4:
                continue
            salida.append(otro)
        return salida

    def _press_edge_tool(self, index: int, item, zone: str, pos) -> bool:
        """Ripple, rolling o velocidad sobre un borde. False = recorte normal."""
        from vortex_studio.model import trims

        drag = {"item": item, "track": index, "zone": self.tool, "edge": zone,
                "foto": self._snapshot(), "socios": self._linked_partners(item, zone),
                "moved": False}
        if self.tool == TOOL_ROLL:
            pista = self.sequence.tracks[index]
            antes, despues = trims.neighbors(pista, item)
            izquierdo, derecho = (item, despues) if zone == "fin" else (antes, item)
            if izquierdo is None or derecho is None:
                return False        # sin vecino, rodar es recortar
            pares = []
            for otro in self._linked_partners(izquierdo, "fin"):
                pista_otro = self.sequence.track_of(otro)
                _, siguiente = trims.neighbors(pista_otro, otro)
                if siguiente is not None:
                    pares.append((otro, siguiente))
            drag.update(left=izquierdo, right=derecho, pairs=pares)
        self._drag = drag
        return True

    def _press_track_forward(self, index: int, pos, event) -> None:
        """Selección de pista hacia adelante (`A`): todo lo que sigue al clic."""
        from vortex_studio.model import trims

        t = self.time_for(pos.x())
        pista = self.sequence.tracks[index] if event.modifiers() & Qt.ShiftModifier else None
        elegidos = trims.select_forward(self.sequence, t, pista)
        if not elegidos:
            self.select(None)
            return
        principal = elegidos[0]
        self.selected, self.extra = principal, elegidos[1:]
        self.ignore_link = False
        self.selection_changed.emit(principal)
        self.update()
        self._drag = {
            "item": principal,
            "track": self.sequence.tracks.index(self.sequence.track_of(principal)),
            "zone": "cuerpo",
            "fixed_track": True,
            "grab": t,
            "start": principal.start,
            "duration": principal.duration,
            "in_point": getattr(principal, "in_point", None),
            "partners": [(p, p.start, p.duration, getattr(p, "in_point", None))
                         for p in elegidos[1:]],
            "moved": False,
        }

    def _edge_tool_drag(self, pos) -> None:
        from vortex_studio.model import trims

        drag = self._drag
        item = drag["item"]
        self._restore_snapshot(drag["foto"])
        zone = drag["zone"]
        if zone == TOOL_SLIDE:
            delta = self.time_for(pos.x()) - drag["grab"]
            trims.slide(self.sequence, item, delta, drag["socios"], self.source_duration)
            return
        ignorar = [item, *drag["socios"]]
        if zone == TOOL_ROLL:
            ignorar = [drag["left"], drag["right"], *(x for par in drag["pairs"] for x in par)]
        t = self._snap_many(self.time_for(pos.x()), ignorar)
        if zone == TOOL_RIPPLE:
            trims.ripple_trim(self.sequence, item, drag["edge"], t, drag["socios"],
                              self.source_duration)
        elif zone == TOOL_ROLL:
            trims.roll_edit(self.sequence, drag["left"], drag["right"], t, drag["pairs"],
                            self.source_duration)
        elif zone == TOOL_STRETCH:
            trims.rate_stretch(self.sequence, item, drag["edge"], t, drag["socios"])

    def marquee_rect(self) -> QRectF | None:
        """El rectángulo, recortado a lo que se ve del tiempo.

        Con el botón apretado el mouse sigue mandando posiciones aunque salga
        del widget. Sin recortar, pasarse encima de las cabeceras —o de la
        orilla derecha— con la vista corrida seleccionaba clips escondidos sin
        que se viera, y Suprimir se los llevaba.
        """
        if not self._marquee or not self._marquee["active"]:
            return None
        caja = QRectF(self._marquee["origin"], self._marquee["current"]).normalized()
        izquierda = max(caja.left(), float(HEADER_WIDTH))
        arriba = max(caja.top(), float(RULER_HEIGHT))
        derecha = max(izquierda, min(caja.right(), float(self.width())))
        abajo = max(arriba, min(caja.bottom(), float(self.height())))
        return QRectF(QPointF(izquierda, arriba), QPointF(derecha, abajo))

    def _select_marquee(self) -> None:
        """Selecciona lo que toque el rectángulo, en vivo mientras se arrastra.

        Toca = se enciman en el tiempo y en la pista; no hace falta encerrar el
        clip completo, que con clips largos sería imposible. Las pistas
        bloqueadas no cuentan.
        """
        caja = self.marquee_rect()
        if caja is None:
            return
        desde, hasta = self.time_for(caja.left()), self.time_for(caja.right())
        tocados = []
        for indice, pista in enumerate(self.sequence.tracks):
            arriba = self._track_top(indice)
            if pista.locked or arriba > caja.bottom() or arriba + self.track_height(indice) < caja.top():
                continue
            tocados += [c for c in pista.clips if c.start < hasta and c.end > desde]
        if self._marquee["add"]:
            base = self._marquee["before"]
            tocados = base + [c for c in tocados if not any(c is b for b in base)]
        tocados.sort(key=lambda c: c.start)
        principal = tocados[0] if tocados else None
        self.extra = tocados[1:]
        self.ignore_link = False
        if principal is not self.selected:
            self.selected = principal
            self.selection_changed.emit(principal)

    def _draw_marquee(self, painter: QPainter) -> None:
        caja = self.marquee_rect()
        if caja is None:
            return
        painter.setPen(QPen(MARQUEE_EDGE, 1))
        painter.setBrush(MARQUEE_FILL)
        painter.drawRect(caja)

    def _partners(self, item) -> list:
        """Lo que se arrastra junto con `item`: el resto de la selección y
        sus enlazados, menos lo que esté en pistas bloqueadas."""
        grupo = self.selected_items()
        if not any(item is x for x in grupo):
            grupo = [item]
        salida = []
        for otro in grupo:
            if otro is item:
                continue
            pista = self.sequence.track_of(otro)
            if pista is not None and not pista.locked:
                salida.append(otro)
        return salida

    def resize_edge_at(self, y: float) -> int | None:
        """El índice de la pista cuyo borde inferior está en `y` (para cambiarle el alto)."""
        for index in range(len(self.sequence.tracks)):
            borde = self._track_top(index) + self.track_height(index) + TRACK_GAP / 2
            if abs(y - borde) <= 3.5 and y >= RULER_HEIGHT:
                return index
        return None

    def _press_header(self, pos) -> None:
        borde = self.resize_edge_at(pos.y())
        if borde is not None:
            self._drag = {"zone": "alto", "track": borde, "grab_y": pos.y(),
                          "alto": self.track_height(borde), "moved": False, "item": None}
            self.setCursor(Qt.SizeVerCursor)
            return
        index = self._track_index_at(pos.y())
        if index is None:
            return
        if self.target_rect(index).adjusted(-2, -2, 2, 2).contains(pos):
            track = self.sequence.tracks[index]
            track.target = not getattr(track, "target", True)
            self.update()
            self.track_toggled.emit(track, "target")
            return
        for nombre, rect in self.header_buttons(index):
            if rect.adjusted(-2, -2, 2, 2).contains(pos):
                track = self.sequence.tracks[index]
                setattr(track, nombre, not getattr(track, nombre))
                self.update()
                self.track_toggled.emit(track, nombre)
                return

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()

        if self._band_move(pos):
            return

        if self._marquee is not None:
            self._marquee["current"] = QPointF(pos)
            origen = self._marquee["origin"]
            if not self._marquee["active"] and (abs(pos.x() - origen.x())
                                                 + abs(pos.y() - origen.y())) >= MARQUEE_START:
                self._marquee["active"] = True
            if self._marquee["active"]:
                self._select_marquee()
                self.update()
            return

        if self._scrubbing:
            self._scrub(pos.x())
            return

        if self._drag is None:
            self._update_cursor(pos)
            return

        self._drag["moved"] = True
        zone = self._drag["zone"]
        if zone == "alto":
            pista = self.sequence.tracks[self._drag["track"]]
            pista.height = clamp_height(self._drag["alto"] + pos.y() - self._drag["grab_y"])
            self.update()
            return
        if zone == TOOL_HAND:
            self.user_scrolled(self._drag["scroll"] - (pos.x() - self._drag["grab_x"]))
            return
        if zone in (*EDGE_TOOLS, TOOL_SLIDE):
            self._edge_tool_drag(pos)
            self.live_edit.emit()
            self.update()
            return
        if zone == "slip":
            self._slip_drag(pos)
            self.live_edit.emit()       # el preview tiene que seguir al arrastre
        elif zone == "cuerpo":
            self._move_drag(pos)
        else:
            self._trim_drag(pos, zone)
        self.update()

    def _slip_drag(self, pos) -> None:
        """Arrastrar a la derecha mueve el contenido a la derecha.

        Es decir, se ve material de **antes**: el punto de entrada baja.
        Así funciona en Premiere, y se siente como agarrar la película por
        dentro del clip y correrla.
        """
        drag = self._drag
        clip = drag["item"]
        corrido = self.time_for(pos.x()) - drag["grab"]
        clip.in_point = drag["in_point"]
        duracion = self.source_duration(clip) if self.source_duration else None
        aplicado = slip_clip(clip, -corrido * max(clip.speed, 0.0), duracion)
        for otro, entrada in drag.get("partners", ()):
            otro.in_point = entrada
            slip_clip(otro, aplicado, duracion)

    def _move_drag(self, pos) -> None:
        drag = self._drag
        item = drag["item"]

        delta = self.time_for(pos.x()) - drag["grab"]
        socios = drag.get("partners", ())
        ignorados = [item, *(p[0] for p in socios)]
        item.start = max(0.0, self._snap_many(drag["start"] + delta, ignorados))

        # Los compañeros se mueven lo mismo que el principal, y nadie pasa
        # de cero: si uno toparía, se frena el grupo entero.
        corrido = item.start - drag["start"]
        if socios:
            corrido = max(corrido, -min(inicio for _, inicio, _, _ in socios))
            item.start = drag["start"] + corrido
            for otro, inicio, _, _ in socios:
                otro.start = inicio + corrido

        # Cambio de pista: solo a una que acepte este tipo de elemento. Con la
        # selección hacia adelante todo se mueve en el tiempo, no de pista.
        index = self._track_index_at(pos.y())
        if drag.get("fixed_track"):
            index = None
        if index is not None and index != drag["track"]:
            target = self.sequence.tracks[index]
            if accepts(target, item) and not target.locked:
                self.sequence.tracks[drag["track"]].clips.remove(item)
                target.add(item)
                drag["track"] = index

    def _trim_drag(self, pos, zone: str) -> None:
        drag = self._drag
        item = drag["item"]
        minimum = self.sequence.frame_duration
        # Se ignoran también los compañeros enlazados: se recortan junto con
        # este, y el imán se pegaba a ellos dejando el recorte a trinquete.
        ignorar = [item] + [otro for otro, *_ in drag.get("partners", ())]
        edge = self._snap_many(self.time_for(pos.x()), ignorar)

        if zone == "inicio":
            from vortex_studio.model.commands import restore_head, trim_head

            original_end = drag["start"] + drag["duration"]
            new_start = max(0.0, min(edge, original_end - minimum))
            corrido = new_start - drag["start"]
            # En un clip de archivo, recortar por el inicio avanza el punto
            # de entrada: se ve más adelante del original, no se estira. En
            # tiempo de archivo, así que cuenta la velocidad —o el remapeo—,
            # y la animación se recorre para seguir pegada a la imagen.
            restore_head(item, drag["heads"][id(item)])
            trim_head(item, corrido)
            for otro, inicio, duracion, entrada in drag.get("partners", ()):
                # Solo se recorta junto el compañero que empezaba en el mismo
                # lugar: recortar la cabeza de un audio más largo que su video
                # le comería material que nadie pidió quitar.
                if abs(inicio - drag["start"]) > 1e-6:
                    continue
                restore_head(otro, drag["heads"][id(otro)])
                trim_head(otro, min(corrido, duracion - minimum))
        else:
            item.duration = max(minimum, edge - item.start)
            fin_original = drag["start"] + drag["duration"]
            for otro, inicio, duracion, _ in drag.get("partners", ()):
                if abs(inicio + duracion - fin_original) > 1e-6:
                    continue
                otro.duration = max(minimum, item.end - otro.start)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._band_release():
            return
        self._scrubbing = False
        self._snap_at = None

        if self._marquee is not None:
            # El clic se resuelve con el rectángulo todavía puesto, para que
            # `_follow` no pase de página: antes se quitaba primero, y un clic
            # en los últimos pixeles de la derecha corría la vista una página
            # entera, cosa que el mismo clic en la regla no hacía.
            if not self._marquee["active"]:
                origen = self._marquee["origin"]
                self._scrub(origen.x())     # fue un clic en un hueco
                hueco = self.gap_at_point(origen.x(), origen.y())
                if hueco is not None and not self._marquee["add"]:
                    self.select_gap(*hueco)
            self._marquee = None
            self.update()
            return

        if self._drag is not None and self._drag["zone"] == "alto":
            moved = self._drag["moved"]
            self._drag = None
            self.setCursor(Qt.ArrowCursor)
            self.setMinimumHeight(self._min_height())
            self.set_scroll_y(self.scroll_y)
            self.update()
            if moved:
                self.edit_finished.emit("Alto de pista")
            return
        if self._drag is not None and self._drag["zone"] == TOOL_HAND:
            self._drag = None
            self.setCursor(Qt.OpenHandCursor)
            return
        if self._drag is not None and self._drag["zone"] in (*EDGE_TOOLS, TOOL_SLIDE):
            if self._drag["moved"]:
                self.edit_finished.emit({
                    TOOL_RIPPLE: "Recorte de rizo",
                    TOOL_ROLL: "Edición rodante",
                    TOOL_STRETCH: "Ajuste de velocidad",
                    TOOL_SLIDE: "Deslizar clip",
                }[self._drag["zone"]])
            self._drag = None
            self.update()
            return

        if self._drag is not None:
            if self._drag["moved"]:
                track = self.sequence.tracks[self._drag["track"]]
                self._resolve_overlap(track, self._drag["item"])
                track.clips.sort(key=lambda c: c.start)
                # También al recortar, no solo al mover: recortar un par
                # V+A encima de otro dejaba el audio traslapado y desfasado.
                if True:
                    for otro, *_ in self._drag.get("partners", ()):
                        pista = self.sequence.track_of(otro)
                        if pista is not None:
                            self._resolve_overlap(pista, otro)
                label = {"cuerpo": "Mover clip", "slip": "Deslizar contenido"}.get(
                    self._drag["zone"], "Recortar clip")
                self.edit_finished.emit(label)
            self._drag = None
            self.update()

    @staticmethod
    def _resolve_overlap(track, item) -> None:
        """Lo que se suelta encima tapa a lo que ya estaba. Ver `overwrite`."""
        overwrite(track, item)

    def contextMenuEvent(self, event) -> None:
        """Clic derecho: en la cabecera, el menú de pistas; en un hueco, el de huecos."""
        pos = event.pos()
        if pos.x() < HEADER_WIDTH or pos.y() >= RULER_HEIGHT and \
                self._track_index_at(pos.y()) is None:
            indice = self._track_index_at(pos.y())
            pista = self.sequence.tracks[indice] if indice is not None else None
            self.header_menu_requested.emit(pista, event.globalPos())
            event.accept()
            return
        hueco = self.gap_at_point(pos.x(), pos.y())
        if hueco is not None:
            self.select_gap(*hueco)
            self.gap_menu_requested.emit(event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Doble clic en un marcador lo abre para ponerle nombre, nota y color."""
        pos = event.position()
        if pos.x() < HEADER_WIDTH:
            indice = self._track_index_at(pos.y())
            if indice is not None and self.resize_edge_at(pos.y()) is None and not any(
                    r.adjusted(-2, -2, 2, 2).contains(pos) for _, r in self.header_buttons(indice)):
                pista = self.sequence.tracks[indice]
                if self.target_rect(indice).adjusted(-2, -2, 2, 2).contains(pos):
                    # El primer clic del doble clic cambió el destino: se devuelve.
                    pista.target = not getattr(pista, "target", True)
                    self.track_toggled.emit(pista, "target")
                self._drag = None
                self.track_rename_requested.emit(pista)
                return
        marcador, dueno = self.markers_near(pos.x(), pos.y())
        if marcador is not None:
            self._drag = None
            self.marker_activated.emit(marcador, dueno)
            return
        _, item, _ = self._item_at(pos.x(), pos.y())
        if item is not None:
            self._drag = None
            self.clip_activated.emit(item)
            return
        super().mouseDoubleClickEvent(event)

    # --- soltar medios desde el panel ----------------------------------------

    @staticmethod
    def _dropped_paths(datos) -> list[Path]:
        """Los archivos que trae un arrastre: del panel de medios o del gestor de archivos.

        Antes solo se aceptaba lo que venía del panel; soltar un archivo desde
        Dolphin, Nautilus o el explorador no hacía nada.
        """
        if datos.hasFormat(MEDIA_MIME):
            return [Path(linea.strip())
                    for linea in bytes(datos.data(MEDIA_MIME)).decode("utf-8").splitlines()
                    if linea.strip()]
        if datos.hasUrls():
            return [Path(url.toLocalFile()) for url in datos.urls()
                    if url.isLocalFile() and Path(url.toLocalFile()).is_file()]
        return []

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(TRANSITION_MIME):     # transición del panel Efectos
            event.acceptProposedAction()
        elif self._dropped_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(TRANSITION_MIME):
            event.acceptProposedAction()
        elif self._dropped_paths(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        if event.mimeData().hasFormat(TRANSITION_MIME):
            soltada = decode_drag(bytes(event.mimeData().data(TRANSITION_MIME)))
            indice = self._track_index_at(event.position().y())
            if soltada is not None and indice is not None:
                self.transition_dropped.emit(soltada[0], soltada[1], soltada[2],
                                             self.time_for(event.position().x()), indice)
                event.acceptProposedAction()
            else:
                event.ignore()
            return
        rutas = self._dropped_paths(event.mimeData())
        if not rutas:
            event.ignore()
            return
        pos = event.position()
        indice = self._track_index_at(pos.y())
        tiempo = self._snap(self.time_for(pos.x()))
        self._snap_at = None
        for ruta in rutas:
            self.media_dropped.emit(ruta, tiempo, -1 if indice is None else indice)
        event.acceptProposedAction()

    def _update_cursor(self, pos) -> None:
        if pos.x() < HEADER_WIDTH and self.resize_edge_at(pos.y()) is not None:
            self.setCursor(Qt.SizeVerCursor)
            return
        if self.tool in (TOOL_RAZOR, TOOL_SLIP):
            return
        if self.tool == TOOL_HAND:
            self.setCursor(Qt.OpenHandCursor)
            return
        if self.tool == TOOL_ZOOM:
            self.setCursor(Qt.CrossCursor)
            return
        if self._band_cursor(pos):
            return
        _, item, zone = self._item_at(pos.x(), pos.y())
        if item is None:
            self.setCursor(Qt.ArrowCursor)
        elif self.tool in EDGE_TOOLS:
            if zone in ("inicio", "fin"):
                self.setCursor(Qt.SplitHCursor if self.tool != TOOL_STRETCH else Qt.SizeHorCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
        elif self.tool == TOOL_SLIDE:
            self.setCursor(Qt.SizeHorCursor)
        elif self.tool == TOOL_TRACK_FWD:
            self.setCursor(Qt.ArrowCursor)
        elif zone in ("inicio", "fin"):
            self.setCursor(Qt.SizeHorCursor)
        else:
            self.setCursor(Qt.OpenHandCursor)

    def _scrub(self, x: float) -> None:
        t = self.sequence.snap_to_frame(self.time_for(x))
        self.set_playhead(t)
        self.playhead_moved.emit(t)

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Ctrl + rueda hace zoom manteniendo fijo el tiempo bajo el cursor.

        La rueda sola —o con Shift, o el gesto de lado de un touchpad— corre
        el tiempo a los lados, como en Premiere y Resolve.
        """
        delta = event.angleDelta()
        if event.modifiers() & Qt.AltModifier:
            # Alt + rueda: pistas arriba y abajo cuando no caben.
            self.set_scroll_y(self.scroll_y - (delta.y() or delta.x()) / 120.0 * 40)
            event.accept()
            return
        if event.modifiers() & Qt.ControlModifier:
            if delta.y() == 0:
                return
            factor = 1.15 if delta.y() > 0 else 1 / 1.15
            self.set_zoom(self.pixels_per_second * factor, event.position().x())
            event.accept()
            return

        pasos = delta.x() if delta.x() else delta.y()
        if pasos == 0:
            return
        # Un clic de rueda (120) corre una décima de la vista.
        self.user_scrolled(self.scroll_x - pasos / 120.0 * self.view_width() * 0.1)
        event.accept()


class TimelineScrollBar(QScrollBar):
    """La barra de abajo del timeline, amarrada a su vista en los dos sentidos.

    Va aparte del widget —y no con un QScrollArea alrededor— porque las
    cabeceras de pista no se desplazan: solo el tiempo.
    """

    def __init__(self, timeline: TimelineWidget, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Horizontal, parent)
        self._timeline = timeline
        self._syncing = False
        self.setToolTip("Recorrer el timeline  ·  rueda del mouse; Ctrl + rueda para el zoom")
        timeline.view_changed.connect(self.sync)
        self.valueChanged.connect(self._moved)
        self.sliderPressed.connect(self._held)
        self.sliderReleased.connect(self._held)
        self.sync()

    def _held(self) -> None:
        # Mientras uno la tiene agarrada, el play no pasa de página: `sync`
        # movía la barra debajo del mouse y la vista brincaba entre los dos.
        self._timeline.scroll_held = self.isSliderDown()

    def sync(self) -> None:
        tl = self._timeline
        self._syncing = True
        try:
            self.setRange(0, int(round(tl.max_scroll())))
            self.setPageStep(max(1, int(tl.view_width())))
            self.setSingleStep(max(1, int(tl.view_width() * 0.05)))
            self.setValue(int(round(tl.scroll_x)))
        finally:
            self._syncing = False

    def _moved(self, value: int) -> None:
        if not self._syncing:
            self._timeline.user_scrolled(value)

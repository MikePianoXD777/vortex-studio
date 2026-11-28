"""El panel de medios: lo importado, con miniatura, y un buscador.

Hasta la 0.3 importar un archivo lo ponía directo en el timeline y ahí se
acababa: no había dónde ver qué se había traído, ni forma de poner otra vez
el mismo video sin volver a buscarlo en el disco. Aquí vive todo lo que el
proyecto conoce —el caché de sondeos del proyecto—, con su miniatura, y de
aquí se arrastra al timeline o se agrega con doble clic en el playhead.

Con el diseño de la beta se ve como biblioteca: pestañas Medios, Audio y
Texto, tarjetas con la duración encima de la miniatura y una tarjeta punteada
para importar al final de la cuadrícula.

Como el panel Proyecto de Premiere, los medios se acomodan en carpetas
anidadas (`model/bins.py`, guardadas en el proyecto), con etiquetas de color,
en vista de íconos (con deslizador de tamaño) o de lista con columnas. Todo
cambio de carpetas avisa con `organize_changed` y la ventana lo mete al
historial.

Las miniaturas se sacan en hilos del pool de Qt y se guardan en disco: el
panel nunca decodifica.
"""

from __future__ import annotations

import unicodedata
from collections import deque
from pathlib import Path

from PySide6.QtCore import (
    QMimeData,
    QObject,
    QPointF,
    QRect,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QIcon,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from vortex_studio.media.thumbnails import extract, thumbnail_path
from vortex_studio.model.bins import LABELS, ROOT, Organizer, label_color, label_name
from vortex_studio.model.media import AUDIO, IMAGE, VIDEO
from vortex_studio.ui import theme
from vortex_studio.ui.compositor import frame_to_image
from vortex_studio.ui.timeline import MEDIA_MIME
from vortex_studio.ui.imagenes import load_image
from vortex_studio.ui.widgets import FlowLayout, draw_icon, make_icon, style_dock

ICON = QSize(128, 72)
CARD = QSize(90, 54)           # la miniatura; dos por fila en un panel de 250 px
GRID = QSize(CARD.width() + 8, CARD.height() + 30)
KINDS = {"Todo": None, "Video": VIDEO, "Audio": AUDIO, "Imágenes": IMAGE}
PATH_ROLE = Qt.UserRole
KIND_ROLE = Qt.UserRole + 1
DURATION_ROLE = Qt.UserRole + 2
THUMB_ROLE = Qt.UserRole + 3
FOLDER_ROLE = Qt.UserRole + 4      # el id de la carpeta (en las carpetas y en «..»)
UP_ROLE = Qt.UserRole + 5          # True en el elemento «..» que sube un nivel
LABEL_ROLE = Qt.UserRole + 6       # índice de la etiqueta de color
COUNT_ROLE = Qt.UserRole + 7       # cuántas cosas trae una carpeta
KIND_FOLDER = "carpeta"
FOLDER_MIME = "application/x-vortex-carpeta"
VIEW_ICONS, VIEW_LIST = "iconos", "lista"
COLUMNS = ("Nombre", "Duración", "Resolución", "FPS", "Etiqueta")

# Las pestañas del diseño y el filtro de tipo que ponen.
TAB_MEDIA, TAB_AUDIO, TAB_TEXT = 0, 1, 2
TEXT_CARDS = ("Subtítulo", "Centro", "Arriba centro")    # posiciones de `ANCHORS`

MIN_CARD, MAX_CARD = 60, 190    # el deslizador de tamaño (ancho de la miniatura)

TREE_STYLE = f"""
QTreeWidget {{ background: transparent; border: none; outline: none; color: {theme.TEXTO};
    font-size: 12px; }}
QTreeWidget::item {{ padding: 2px 0; }}
QTreeWidget::item:selected {{ background: {theme.PILDORA}; color: {theme.TEXTO}; }}
QTreeWidget::item:hover:!selected {{ background: {theme.PILDORA_HOVER}; }}
QHeaderView::section {{ background: transparent; color: {theme.TENUE}; border: none;
    border-bottom: 1px solid {theme.BORDE}; padding: 4px 4px; font-size: 11px; }}
QLineEdit {{ padding: 1px 4px; }}
"""

BIN_STYLE = f"""
QLineEdit {{
    background: {theme.CAMPO}; color: {theme.TEXTO}; border: 1px solid {theme.BORDE};
    border-radius: 8px; padding: 6px 8px; font-size: 12px;
}}
QLineEdit:focus {{ border-color: {theme.BORDE_FUERTE}; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QPushButton, QToolButton#carpeta {{
    background: transparent; color: {theme.TENUE}; border: 1px solid {theme.BORDE};
    border-radius: 7px; padding: 3px 10px; font-size: 11px;
}}
QPushButton:hover {{ color: {theme.TEXTO}; background: {theme.PILDORA_HOVER}; }}
QPushButton:disabled {{ color: {theme.APAGADO}; }}
"""

TEXT_CARD_STYLE = f"""
QToolButton {{
    background: {theme.CAMPO}; color: {theme.TENUE}; border: 1px solid {theme.BORDE};
    border-radius: 8px; font-size: 11px; padding: 6px;
}}
QToolButton:hover {{ color: {theme.TEXTO}; border-color: {theme.BORDE_FUERTE}; }}
"""


def _plain(texto: str) -> str:
    """Sin acentos y en minúsculas: buscar «cancion» encuentra «Canción»."""
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower())
                   if unicodedata.category(c) != "Mn")


def _duration(segundos: float) -> str:
    segundos = max(0, int(round(segundos)))
    return f"{segundos // 60}:{segundos % 60:02d}"


def _mono(pixels: int) -> QFont:
    fuente = QFont()
    fuente.setFamilies(theme.MONO_FAMILIAS)
    fuente.setPixelSize(pixels)
    return fuente


_PLACEHOLDERS: dict[str, QPixmap] = {}


def placeholder(kind: str) -> QPixmap:
    """El cuadro que se ve mientras llega la miniatura, o siempre en un audio.

    Se dibuja una vez por tipo: con cientos de medios dibujarlo en cada uno
    costaba más que todo lo demás junto.
    """
    if kind not in _PLACEHOLDERS:
        _PLACEHOLDERS[kind] = _draw_placeholder(kind)
    return _PLACEHOLDERS[kind]


def _draw_placeholder(kind: str) -> QPixmap:
    pixmap = QPixmap(ICON)
    pixmap.fill(QColor(theme.CAMPO))
    painter = QPainter(pixmap)
    painter.setPen(QColor("#6f9b84" if kind == AUDIO else theme.MUY_TENUE))
    painter.setFont(QFont("", 22))
    painter.drawText(pixmap.rect(), Qt.AlignCenter,
                     {AUDIO: "♪", IMAGE: "▣"}.get(kind, "▶"))
    painter.end()
    return pixmap


class _Aviso(QObject):
    listo = Signal(object, object)       # ruta, QImage


class _Miniatura(QRunnable):
    def __init__(self, path: Path, kind: str, aviso: _Aviso) -> None:
        super().__init__()
        self.path, self.kind, self.aviso = path, kind, aviso

    @Slot()
    def run(self) -> None:
        imagen = None
        guardada = thumbnail_path(self.path)
        try:
            if guardada is not None and guardada.exists():
                imagen = load_image(guardada)
            elif self.kind == IMAGE:
                imagen = load_image(self.path).scaledToWidth(192, Qt.SmoothTransformation)
            else:
                frame = extract(self.path)
                if frame is not None:
                    imagen = frame_to_image(frame).copy()     # dueña de sus bytes
            if imagen is not None and not imagen.isNull() and guardada is not None \
                    and not guardada.exists():
                guardada.parent.mkdir(parents=True, exist_ok=True)
                imagen.save(str(guardada))
        except Exception:
            imagen = None
        try:
            self.aviso.listo.emit(self.path, imagen)
        except RuntimeError:
            pass        # el panel ya se cerró


def _mono_label_dot(painter: QPainter, centro, color: str, radio: float = 4.0) -> None:
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(centro, radio, radio)


def _folder_path(caja: QRectF) -> QPainterPath:
    """La silueta de una carpeta: pestaña arriba a la izquierda y cuerpo redondeado."""
    ruta = QPainterPath()
    ancho, alto = caja.width(), caja.height()
    pestana = ancho * 0.36
    ruta.addRoundedRect(QRectF(caja.left(), caja.top() + alto * 0.10, pestana, alto * 0.22), 4, 4)
    ruta.addRoundedRect(QRectF(caja.left(), caja.top() + alto * 0.22, ancho, alto * 0.78), 6, 6)
    return ruta.simplified()


def _label_of(index) -> int:
    return int(index.data(LABEL_ROLE) or 0)


class _CardDelegate(QStyledItemDelegate):
    """Dibuja cada medio como tarjeta: miniatura redondeada, duración y nombre.

    Las carpetas se dibujan como carpeta, y el «..» como una flecha para subir.
    El tamaño de la tarjeta lo manda la lista (el deslizador de tamaño).
    """

    def _card(self) -> QSize:
        return getattr(self.parent(), "card_size", CARD)

    def sizeHint(self, option, index) -> QSize:
        card = self._card()
        return QSize(card.width() + 8, card.height() + 30)

    def updateEditorGeometry(self, editor, option, index) -> None:
        card = self._card()
        celda = option.rect
        editor.setGeometry(celda.x() + 2, celda.y() + card.height() + 6, celda.width() - 4, 22)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)

        card = self._card()
        celda = option.rect
        miniatura = QRectF(celda.x() + (celda.width() - card.width()) / 2, celda.y() + 4,
                           card.width(), card.height())
        forma = QPainterPath()
        forma.addRoundedRect(miniatura, 8, 8)
        painter.fillPath(forma, QColor(theme.CAMPO))

        kind = index.data(KIND_ROLE)
        icono = index.data(Qt.DecorationRole)
        etiqueta = _label_of(index)
        seleccionado = bool(option.state & QStyle.State_Selected)
        es_carpeta = kind == KIND_FOLDER

        if es_carpeta:
            self._paint_folder(painter, miniatura, index, etiqueta)
        elif index.data(THUMB_ROLE) and isinstance(icono, QIcon):
            pixmap = icono.pixmap(ICON)
            escalado = pixmap.scaled(miniatura.size().toSize(), Qt.KeepAspectRatioByExpanding,
                                     Qt.SmoothTransformation)
            origen = QRectF((escalado.width() - miniatura.width()) / 2,
                            (escalado.height() - miniatura.height()) / 2,
                            miniatura.width(), miniatura.height())
            painter.setClipPath(forma)
            painter.drawPixmap(miniatura, escalado, origen)
            painter.setClipping(False)
        else:
            lado = 16
            caja = QRectF(miniatura.center().x() - lado / 2, miniatura.center().y() - lado / 2,
                          lado, lado)
            draw_icon(painter, "volumen" if kind == AUDIO else "play", caja,
                      QColor("#6f9b84" if kind == AUDIO else theme.TEXTO))

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(theme.ACENTO if seleccionado else theme.BORDE),
                            1.5 if seleccionado else 1))
        painter.drawPath(forma)

        # La etiqueta de color de los medios: una barra en la base de la tarjeta.
        if etiqueta and not es_carpeta and label_color(etiqueta):
            barra = QRectF(miniatura.left() + 6, miniatura.bottom() - 4, miniatura.width() - 12, 3)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(label_color(etiqueta)))
            painter.drawRoundedRect(barra, 1.5, 1.5)

        duracion = index.data(DURATION_ROLE)
        texto_chip = None
        if es_carpeta and index.data(COUNT_ROLE) is not None:
            texto_chip = str(index.data(COUNT_ROLE))
        elif duracion:
            texto_chip = _duration(duracion)
        if texto_chip:
            painter.setFont(_mono(9))
            ancho = painter.fontMetrics().horizontalAdvance(texto_chip) + 8
            chip = QRectF(miniatura.right() - ancho - 4, miniatura.bottom() - 19, ancho, 13)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 150))
            painter.drawRoundedRect(chip, 4, 4)
            painter.setPen(QColor(theme.TEXTO))
            painter.drawText(chip, Qt.AlignCenter, texto_chip)

        fuente = QFont()
        fuente.setPixelSize(11)
        painter.setFont(fuente)
        nombre = QRectF(miniatura.left(), miniatura.bottom() + 4, miniatura.width(), 16)
        sangria = 0.0
        if es_carpeta and etiqueta and label_color(etiqueta):
            _mono_label_dot(painter, QPointF(nombre.left() + 4, nombre.center().y()),
                            label_color(etiqueta), 3.5)
            sangria = 11.0
        nombre.adjust(sangria, 0, 0, 0)
        texto = painter.fontMetrics().elidedText(index.data(Qt.DisplayRole) or "",
                                                 Qt.ElideMiddle, int(nombre.width()))
        painter.setPen(QColor(theme.TEXTO if seleccionado else theme.TENUE))
        painter.drawText(nombre, Qt.AlignLeft | Qt.AlignVCenter, texto)
        painter.restore()

    def _paint_folder(self, painter, miniatura: QRectF, index, etiqueta: int) -> None:
        caja = miniatura.adjusted(miniatura.width() * 0.22, miniatura.height() * 0.14,
                                  -miniatura.width() * 0.22, -miniatura.height() * 0.14)
        color = QColor(label_color(etiqueta) or theme.MUY_TENUE)
        if index.data(UP_ROLE):
            painter.setPen(QPen(QColor(theme.TENUE), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.setBrush(Qt.NoBrush)
            c = miniatura.center()
            lado = min(miniatura.width(), miniatura.height()) * 0.18
            ruta = QPainterPath()
            ruta.moveTo(c.x() + lado, c.y() - lado * 1.2)
            ruta.lineTo(c.x() - lado, c.y())
            ruta.lineTo(c.x() + lado, c.y() + lado * 1.2)
            painter.drawPath(ruta)
            return
        painter.setPen(QPen(color.lighter(130), 1))
        painter.setBrush(color)
        painter.drawPath(_folder_path(caja))


class _MimeMixin:
    """Lo que comparten la vista de íconos y la de lista: qué lleva un arrastre
    y qué pasa al soltar sobre una carpeta (o sobre el fondo = la carpeta actual)."""

    def _item_media(self, item):
        return item.data(PATH_ROLE) if item.data(KIND_ROLE) != KIND_FOLDER else None

    def _item_folder(self, item):
        if item.data(KIND_ROLE) == KIND_FOLDER and not item.data(UP_ROLE):
            return item.data(FOLDER_ROLE)
        return None

    def _make_mime(self, items) -> QMimeData:
        datos = QMimeData()
        rutas = [str(self._item_media(i)) for i in items if self._item_media(i)]
        carpetas = [self._item_folder(i) for i in items if self._item_folder(i)]
        if rutas:
            datos.setData(MEDIA_MIME, "\n".join(rutas).encode("utf-8"))
            datos.setText("\n".join(rutas))
        if carpetas:
            datos.setData(FOLDER_MIME, "\n".join(carpetas).encode("utf-8"))
        return datos

    def _drop_target(self, item) -> str:
        """La carpeta donde cae un arrastre soltado sobre `item` (None = el fondo)."""
        if item is None:
            return self.default_folder()
        if item.data(KIND_ROLE) == KIND_FOLDER:
            return item.data(FOLDER_ROLE) or ROOT      # «..» guarda el id del padre
        return self.folder_of_item(item)

    def _accepts(self, event) -> bool:
        datos = event.mimeData()
        return event.source() is self and (datos.hasFormat(MEDIA_MIME) or datos.hasFormat(FOLDER_MIME))

    def _do_drop(self, event, item) -> None:
        if not self._accepts(event):
            event.ignore()
            return
        datos = event.mimeData()
        rutas = bytes(datos.data(MEDIA_MIME)).decode("utf-8").split("\n") \
            if datos.hasFormat(MEDIA_MIME) else []
        carpetas = bytes(datos.data(FOLDER_MIME)).decode("utf-8").split("\n") \
            if datos.hasFormat(FOLDER_MIME) else []
        event.acceptProposedAction()
        self.drop_requested.emit(self._drop_target(item), [r for r in rutas if r],
                                 [c for c in carpetas if c])


class _BinList(_MimeMixin, QListWidget):
    """La lista de medios. Arrastrar lleva las rutas al timeline.

    La tarjeta de importar no es un elemento de la lista: se dibuja en la
    celda que sigue al último medio visible. Así `count()` sigue contando
    solo lo importado, y buscar o filtrar no la esconde.
    """

    import_clicked = Signal()
    drop_requested = Signal(str, list, list)

    def __init__(self) -> None:
        super().__init__()
        self.card_size = CARD
        self.default_folder = lambda: ROOT
        self.folder_of_item = lambda item: ROOT
        self.last_double_in_label = False

    def mimeData(self, items):
        return self._make_mime(items)

    def mimeTypes(self):
        return [MEDIA_MIME, FOLDER_MIME]

    def dragEnterEvent(self, event) -> None:
        event.acceptProposedAction() if self._accepts(event) else event.ignore()

    def dragMoveEvent(self, event) -> None:
        event.acceptProposedAction() if self._accepts(event) else event.ignore()

    def dropEvent(self, event) -> None:
        self._do_drop(event, self.itemAt(event.position().toPoint()))

    def mouseDoubleClickEvent(self, event) -> None:
        item = self.itemAt(event.position().toPoint())
        self.last_double_in_label = bool(
            item is not None and event.position().y()
            > self.visualItemRect(item).y() + self.card_size.height() + 6)
        super().mouseDoubleClickEvent(event)

    def import_rect(self) -> QRect:
        """Dónde va la tarjeta punteada, en coordenadas del viewport."""
        visibles = [self.visualItemRect(self.item(i)) for i in range(self.count())
                    if not self.item(i).isHidden()]
        paso = self.gridSize()
        if not visibles:
            celda = QRect(0, 0, paso.width(), paso.height())
        else:
            ultima = visibles[-1]
            celda = QRect(ultima.x() + paso.width(), ultima.y(), paso.width(), paso.height())
            if celda.right() > self.viewport().width():
                celda = QRect(visibles[0].x(), ultima.y() + paso.height(),
                              paso.width(), paso.height())
        card = self.card_size
        return QRect(celda.x() + (celda.width() - card.width()) // 2, celda.y() + 4,
                     card.width(), card.height())

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.Antialiasing)
        caja = QRectF(self.import_rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(theme.BORDE_FUERTE), 1, Qt.DashLine))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(caja, 8, 8)
        lado = 14
        draw_icon(painter, "mas", QRectF(caja.center().x() - lado / 2,
                                         caja.center().y() - lado / 2, lado, lado),
                  QColor(theme.TENUE))
        fuente = QFont()
        fuente.setPixelSize(11)
        painter.setFont(fuente)
        painter.setPen(QColor(theme.MUY_TENUE))
        painter.drawText(QRectF(caja.left(), caja.bottom() + 4, caja.width(), 16),
                         Qt.AlignLeft | Qt.AlignVCenter, "Importar")
        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and \
                self.import_rect().contains(event.position().toPoint()):
            self.import_clicked.emit()
            return
        super().mousePressEvent(event)


class _BinTree(_MimeMixin, QTreeWidget):
    """La vista de lista: carpetas que se abren y columnas ordenables."""

    drop_requested = Signal(str, list, list)

    def __init__(self) -> None:
        super().__init__()
        self.default_folder = lambda: ROOT
        self.folder_of_item = lambda item: ROOT

    def mimeData(self, items):
        return self._make_mime(items)

    def mimeTypes(self):
        return [MEDIA_MIME, FOLDER_MIME]

    def dragEnterEvent(self, event) -> None:
        event.acceptProposedAction() if self._accepts(event) else event.ignore()

    def dragMoveEvent(self, event) -> None:
        event.acceptProposedAction() if self._accepts(event) else event.ignore()

    def dropEvent(self, event) -> None:
        self._do_drop(event, self.itemAt(event.position().toPoint()))



def _res(info) -> str:
    return f"{info.width}×{info.height}" if info.kind != AUDIO and info.width else "—"


class MediaBin(QDockWidget):
    import_requested = Signal()
    insert_requested = Signal(object)       # ruta
    # Doble clic: abrir en el monitor de origen, como en Premiere.
    open_requested = Signal(object)         # ruta
    title_requested = Signal(str)           # posición del texto
    subtitles_requested = Signal()
    # Algo de las carpetas o etiquetas cambió: la ventana lo mete al historial.
    organize_changed = Signal(str)          # nombre del cambio

    def __init__(self) -> None:
        super().__init__("Medios")
        self.setObjectName("panel_de_medios")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable
                         | QDockWidget.DockWidgetClosable)

        self._thumbs: dict[Path, QImage] = {}
        self._working: set[Path] = set()
        self._aviso = _Aviso()
        self._aviso.listo.connect(self._thumbnail_ready)
        self._pool = QThreadPool.globalInstance()
        self._proxies: set[Path] = set()
        self._library: dict = {}
        self.organizer = Organizer()
        self._folder = ROOT                 # la carpeta que se ve en la vista de íconos
        self._expanded: set[str] = set()    # carpetas abiertas en la vista de lista
        self._sort = (0, True)              # columna y si va ascendente
        self._building = False
        self._view = VIEW_ICONS
        # Cada medio y carpeta tiene su ítem fijo en las dos vistas; buscar y
        # navegar solo los esconden o muestran (no reconstruyen nada).
        self._list_items: dict[Path, QListWidgetItem] = {}
        self._tree_media: dict[Path, QTreeWidgetItem] = {}
        self._list_folders: dict[str, QListWidgetItem] = {}
        self._tree_folders: dict[str, QTreeWidgetItem] = {}
        self._up_item = None
        self._plain: dict[Path, str] = {}
        self._was_filtering = False
        self._counts = None
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(150)
        self._filter_timer.timeout.connect(self._apply_filter_now)
        self.confirm_delete = self._ask_delete    # las pruebas lo cambian

        # --- pestañas ---
        self.tabs = QWidget()
        self.tabs.setStyleSheet(theme.PILL_STYLE)
        fila = QHBoxLayout(self.tabs)
        fila.setContentsMargins(0, 0, 0, 0)
        fila.setSpacing(2)
        self._tab_group = QButtonGroup(self)
        for indice, texto in ((TAB_MEDIA, "Medios"), (TAB_AUDIO, "Audio"), (TAB_TEXT, "Texto")):
            boton = QToolButton()
            boton.setText(texto)
            boton.setCheckable(True)
            boton.setCursor(Qt.PointingHandCursor)
            boton.setFocusPolicy(Qt.NoFocus)
            self._tab_group.addButton(boton, indice)
            fila.addWidget(boton)
        fila.addStretch(1)
        self._tab_group.button(TAB_MEDIA).setChecked(True)
        self._tab_group.idClicked.connect(self._tab_chosen)

        # --- medios ---
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(make_icon("buscar", theme.MUY_TENUE, 14),
                              QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self._filter_later)

        # El filtro por tipo sigue existiendo, escondido: las pestañas lo
        # mueven, y Video e Imágenes se pueden seguir pidiendo por código.
        self.kind = QComboBox()
        self.kind.addItems(KINDS)
        self.kind.currentTextChanged.connect(self._apply_filter_now)
        self.kind.currentTextChanged.connect(self._sync_tabs)
        self.kind.hide()

        # Barra de la vista: lista o íconos, tamaño y carpeta nueva.
        self.view_bar = QWidget()
        self.view_bar.setStyleSheet(theme.PILL_STYLE)
        barra = QHBoxLayout(self.view_bar)
        barra.setContentsMargins(0, 0, 0, 0)
        barra.setSpacing(2)
        self._view_group = QButtonGroup(self)
        self.view_buttons: dict[str, QToolButton] = {}
        for clave, texto, ayuda in ((VIEW_LIST, "Lista", "Ver en lista, con columnas"),
                                    (VIEW_ICONS, "Íconos", "Ver miniaturas grandes")):
            boton = QToolButton()
            boton.setText(texto)
            boton.setToolTip(ayuda)
            boton.setCheckable(True)
            boton.setCursor(Qt.PointingHandCursor)
            boton.setFocusPolicy(Qt.NoFocus)
            boton.clicked.connect(lambda _=False, c=clave: self.set_view_mode(c))
            self._view_group.addButton(boton)
            self.view_buttons[clave] = boton
            barra.addWidget(boton)
        self.view_buttons[VIEW_ICONS].setChecked(True)
        self.size_slider = QSlider(Qt.Horizontal)
        self.size_slider.setRange(MIN_CARD, MAX_CARD)
        self.size_slider.setValue(CARD.width())
        # Se encoge hasta 40 px antes que ensanchar el panel (y la ventana).
        self.size_slider.setMinimumWidth(40)
        self.size_slider.setMaximumWidth(84)
        self.size_slider.setToolTip("Tamaño de las miniaturas")
        self.size_slider.setFocusPolicy(Qt.NoFocus)
        self.size_slider.setStyleSheet(theme.SLIDER_STYLE)
        self.size_slider.valueChanged.connect(self.set_icon_size)
        self.folder_button = QToolButton()
        self.folder_button.setObjectName("carpeta")
        self.folder_button.setText("+ Carpeta")
        self.folder_button.setToolTip("Nueva carpeta  ·  Ctrl+B")
        self.folder_button.setCursor(Qt.PointingHandCursor)
        self.folder_button.setFocusPolicy(Qt.NoFocus)
        self.folder_button.clicked.connect(lambda: self.new_folder_interactive())
        barra.addStretch(1)
        barra.addWidget(self.size_slider)
        barra.addWidget(self.folder_button)

        # La ruta de migas: Proyecto › Carpeta › Subcarpeta.
        self.crumbs = QWidget()
        self.crumbs.setStyleSheet(theme.PILL_STYLE)
        self._crumb_row = QHBoxLayout(self.crumbs)
        self._crumb_row.setContentsMargins(0, 0, 0, 0)
        self._crumb_row.setSpacing(0)

        self.list = _BinList()
        self.list.setViewMode(QListView.IconMode)
        self.list.setIconSize(ICON)
        self.list.setGridSize(GRID)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setWordWrap(True)
        self.list.setSelectionMode(QListWidget.ExtendedSelection)
        self.list.setDragEnabled(True)
        self.list.setAcceptDrops(True)
        self.list.setDragDropMode(QAbstractItemView.DragDrop)
        self.list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.list.setItemDelegate(_CardDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.default_folder = lambda: self._folder
        self.list.folder_of_item = lambda item: self.organizer.folder_of(item.data(PATH_ROLE))
        self.list.itemDoubleClicked.connect(self._activated)
        self.list.import_clicked.connect(self.import_requested.emit)
        self.list.drop_requested.connect(self._dropped)
        self.list.customContextMenuRequested.connect(
            lambda pos: self._context_menu(self.list, pos))
        self.list.itemChanged.connect(self._item_edited)

        self.tree = _BinTree()
        self.tree.setColumnCount(len(COLUMNS))
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(14)
        self.tree.setIconSize(QSize(40, 22))
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setDragEnabled(True)
        self.tree.setAcceptDrops(True)
        self.tree.setDragDropMode(QAbstractItemView.DragDrop)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.setStyleSheet(TREE_STYLE)
        cabecera = self.tree.header()
        cabecera.setSectionsClickable(True)
        cabecera.setSortIndicatorShown(True)
        cabecera.setStretchLastSection(False)
        cabecera.setMinimumSectionSize(30)
        # El nombre tiene su ancho (se puede arrastrar) y las demás columnas se
        # ajustan a lo que traen; en un panel angosto se desplaza de lado.
        cabecera.setSectionResizeMode(0, cabecera.ResizeMode.Interactive)
        cabecera.resizeSection(0, 230)
        for columna in range(1, len(COLUMNS)):
            cabecera.setSectionResizeMode(columna, cabecera.ResizeMode.ResizeToContents)
        cabecera.sectionClicked.connect(self._header_clicked)
        self.tree.default_folder = lambda: ROOT
        self.tree.folder_of_item = lambda item: self.organizer.folder_of(item.data(0, PATH_ROLE)) \
            if item.data(0, PATH_ROLE) else ROOT
        self.tree.itemDoubleClicked.connect(self._tree_activated)
        self.tree.itemExpanded.connect(lambda item: self._tree_toggled(item, True))
        self.tree.itemCollapsed.connect(lambda item: self._tree_toggled(item, False))
        self.tree.drop_requested.connect(self._dropped)
        self.tree.customContextMenuRequested.connect(
            lambda pos: self._context_menu(self.tree, pos))
        self.tree.itemChanged.connect(self._tree_item_edited)

        self.views = QStackedWidget()
        self.views.addWidget(self.list)
        self.views.addWidget(self.tree)

        pagina_medios = QWidget()
        caja = QVBoxLayout(pagina_medios)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.setSpacing(8)
        caja.addWidget(self.search)
        caja.addWidget(self.view_bar)
        caja.addWidget(self.crumbs)
        caja.addWidget(self.kind)
        caja.addWidget(self.views, 1)

        # --- texto ---
        pagina_texto = QWidget()
        flujo = FlowLayout(pagina_texto, spacing=8)
        flujo.setContentsMargins(0, 0, 0, 0)
        self.text_cards: dict[str, QToolButton] = {}
        for posicion in TEXT_CARDS:
            tarjeta = self._text_card("Aa", posicion)
            tarjeta.clicked.connect(lambda _=False, p=posicion: self.title_requested.emit(p))
            self.text_cards[posicion] = tarjeta
            flujo.addWidget(tarjeta)
        subtitulos = self._text_card("SRT", "Subtítulos…")
        subtitulos.setToolTip("Importar subtítulos SRT o VTT")
        subtitulos.clicked.connect(self.subtitles_requested.emit)
        self.text_cards["subtitulos"] = subtitulos
        flujo.addWidget(subtitulos)

        self.pages = QStackedWidget()
        self.pages.addWidget(pagina_medios)
        self.pages.addWidget(pagina_texto)

        # --- pie ---
        self._count = QLabel()
        self._count.setStyleSheet(
            f"color:{theme.MUY_TENUE}; font-family:{theme.MONO}; font-size:11px;")
        self._count.setWordWrap(True)
        self.insert_button = QPushButton("Agregar")
        self.insert_button.setToolTip("Agregar lo seleccionado en el playhead. "
                                      "También puedes arrastrarlo.")
        self.insert_button.setCursor(Qt.PointingHandCursor)
        self.insert_button.clicked.connect(self._insert_selected)
        # Sin esto el botón quedaba prendido sin nada seleccionado y no hacía nada.
        self.list.itemSelectionChanged.connect(self._selection_changed)
        self.tree.itemSelectionChanged.connect(self._selection_changed)
        self.insert_button.setEnabled(False)

        pie = QHBoxLayout()
        pie.setSpacing(6)
        pie.addWidget(self._count, 1)
        pie.addWidget(self.insert_button)

        cuerpo = QWidget()
        cuerpo.setStyleSheet(BIN_STYLE)
        layout = QVBoxLayout(cuerpo)
        layout.setContentsMargins(14, 4, 14, 12)
        layout.setSpacing(12)
        layout.addWidget(self.tabs)
        layout.addWidget(self.pages, 1)
        layout.addLayout(pie)
        self.setWidget(cuerpo)
        style_dock(self)

        # F2 renombra la carpeta seleccionada, como en Premiere.
        self._rename_key = QShortcut(QKeySequence(Qt.Key_F2), cuerpo)
        self._rename_key.setContext(Qt.WidgetWithChildrenShortcut)
        self._rename_key.activated.connect(self.rename_selected)
        self._rebuild_crumbs()
        self._update_count()

    def _text_card(self, muestra: str, nombre: str) -> QToolButton:
        tarjeta = QToolButton()
        tarjeta.setText(f"{muestra}\n{nombre}")
        tarjeta.setFixedSize(CARD.width(), CARD.height() + 10)
        tarjeta.setStyleSheet(TEXT_CARD_STYLE)
        tarjeta.setCursor(Qt.PointingHandCursor)
        tarjeta.setFocusPolicy(Qt.NoFocus)
        tarjeta.setToolTip(f"Agregar un texto ({nombre.lower()}) en el playhead")
        return tarjeta

    # --- pestañas -----------------------------------------------------------

    def _tab_chosen(self, indice: int) -> None:
        if indice == TAB_TEXT:
            self.pages.setCurrentIndex(1)
        else:
            self.pages.setCurrentIndex(0)
            self.kind.setCurrentText("Audio" if indice == TAB_AUDIO else "Todo")
        self._update_count()

    def _sync_tabs(self, texto: str) -> None:
        if self.pages.currentIndex() == 1:
            return
        indice = {"Todo": TAB_MEDIA, "Audio": TAB_AUDIO}.get(texto)
        self._tab_group.setExclusive(False)
        for boton in self._tab_group.buttons():
            boton.setChecked(self._tab_group.id(boton) == indice)
        self._tab_group.setExclusive(True)

    def tab_button(self, indice: int) -> QToolButton:
        return self._tab_group.button(indice)

    # --- contenido --------------------------------------------------------

    def set_organizer(self, organizer: Organizer) -> None:
        """Las carpetas y etiquetas del proyecto. Se llama al abrir y al deshacer."""
        self.organizer = organizer
        if self._folder and self._folder not in organizer.folders:
            self._folder = ROOT
        self._expanded &= set(organizer.folders)
        self._rebuild()

    def set_library(self, library: dict) -> None:
        """Muestra lo que conoce el proyecto, en orden de nombre."""
        self._library = library
        self._rebuild()

    def _sorted_media(self) -> list:
        return sorted(self._library.values(), key=lambda i: Path(i.path).name.lower())

    def _rebuild(self) -> None:
        """Reconstruye las dos vistas (cambió la biblioteca, las carpetas o el orden)."""
        self._filter_timer.stop()
        elegidas = set(self.selected_paths())
        self._building = True
        self.list.setUpdatesEnabled(False)
        self.tree.setUpdatesEnabled(False)
        try:
            self._plain = {Path(i.path): _plain(Path(i.path).name)
                           for i in self._library.values()}
            self._fill_icons(elegidas)
            self._fill_tree(elegidas)
            self._visibility()
        finally:
            self._building = False
            self.list.setUpdatesEnabled(True)
            self.tree.setUpdatesEnabled(True)
        self._rebuild_crumbs()
        self._update_count()
        self.list.viewport().update()

    # -- filtros --

    def _filtering(self) -> bool:
        """¿Hay búsqueda o un tipo elegido? Entonces se ve plano, sin carpetas."""
        return bool(self.search.text().strip()) or KINDS.get(self.kind.currentText()) is not None

    def _matches(self, info) -> bool:
        texto = _plain(self.search.text().strip())
        clase = KINDS.get(self.kind.currentText())
        return (not texto or texto in self._plain.get(Path(info.path), "")) and \
            (clase is None or info.kind == clase)

    def _matching(self) -> list:
        texto = _plain(self.search.text().strip())
        clase = KINDS.get(self.kind.currentText())
        return [i for i in self._sorted_media()
                if (not texto or texto in self._plain.get(Path(i.path), ""))
                and (clase is None or i.kind == clase)]

    def _filter_later(self, *_) -> None:
        """Cada tecla espera 150 ms: escribir rápido no hace trabajo de más."""
        self._filter_timer.start()

    def _flush_filter(self) -> None:
        if self._filter_timer.isActive():
            self._apply_filter_now()

    def _apply_filter_now(self, *_) -> None:
        self._filter_timer.stop()
        antes = self._was_filtering
        self.list.setUpdatesEnabled(False)
        self.tree.setUpdatesEnabled(False)
        try:
            self._visibility()
        finally:
            self.list.setUpdatesEnabled(True)
            self.tree.setUpdatesEnabled(True)
        if self._filtering() != antes:
            self._rebuild_crumbs()
        self._update_count()
        self.list.viewport().update()

    def _visibility(self) -> None:
        """Muestra u oculta los ítems según la búsqueda, el tipo y la carpeta actual."""
        org = self.organizer
        plano = self._filtering()
        coinciden = {Path(i.path) for i in self._matching()} if plano else None
        # Vista de íconos.
        for path, item in self._list_items.items():
            if plano:
                item.setHidden(path not in coinciden)
            else:
                item.setHidden(org.folder_of(path) != self._folder)
        for ident, item in self._list_folders.items():
            carpeta = org.folders.get(ident)
            item.setHidden(plano or carpeta is None or carpeta.parent != self._folder)
        if self._up_item is not None:
            self._up_item.setHidden(plano)
        # Vista de lista: carpetas sin coincidencias se esconden y se abren.
        con_coincidencia: set[str] = set()
        for path, item in self._tree_media.items():
            visible = not plano or path in coinciden
            item.setHidden(not visible)
            if visible and plano:
                ident = org.folder_of(path)
                while ident and ident in org.folders and ident not in con_coincidencia:
                    con_coincidencia.add(ident)
                    ident = org.folders[ident].parent
        building, self._building = self._building, True
        try:
            for ident, item in self._tree_folders.items():
                item.setHidden(plano and ident not in con_coincidencia)
                item.setExpanded(ident in con_coincidencia if plano else ident in self._expanded)
        finally:
            self._building = building
        self._was_filtering = plano

    # -- íconos --

    def _fill_icons(self, elegidas: set) -> None:
        self.list.clear()
        self._list_items, self._list_folders, self._up_item = {}, {}, None
        org = self.organizer
        for carpeta in sorted(org.folders.values(), key=lambda f: f.name.lower()):
            self._list_folders[carpeta.id] = self._add_folder_item(carpeta)
        for info in self._sorted_media():
            self._add(info, Path(info.path) in elegidas)
        self._sync_up_item()

    def _sync_up_item(self) -> None:
        """El «..» existe solo dentro de una carpeta, y apunta al padre de la actual."""
        carpeta = self.organizer.folders.get(self._folder)
        if carpeta is None and self._up_item is not None:
            self.list.takeItem(self.list.row(self._up_item))
            self._up_item = None
        elif carpeta is not None:
            if self._up_item is None:
                self._up_item = self._add_folder_item(_FolderUp(carpeta.parent), al_inicio=True)
            self._up_item.setData(FOLDER_ROLE, carpeta.parent)

    def _add_folder_item(self, carpeta, al_inicio: bool = False) -> QListWidgetItem:
        arriba = isinstance(carpeta, _FolderUp)
        item = QListWidgetItem("..  Subir" if arriba else carpeta.name)
        item.setData(KIND_ROLE, KIND_FOLDER)
        item.setData(FOLDER_ROLE, carpeta.parent_id if arriba else carpeta.id)
        item.setData(UP_ROLE, arriba)
        if not arriba:
            item.setData(LABEL_ROLE, self.organizer.folder_label(carpeta.id))
            item.setData(COUNT_ROLE, self._folder_count(carpeta.id))
            item.setFlags(item.flags() | Qt.ItemIsEditable)
            item.setToolTip(f"Carpeta «{carpeta.name}»  ·  doble clic para abrir, "
                            f"F2 para renombrar")
        else:
            item.setFlags(item.flags() & ~Qt.ItemIsEditable & ~Qt.ItemIsSelectable)
            item.setToolTip("Subir a la carpeta de arriba (también recibe lo que sueltes aquí)")
        item.setSizeHint(self.list.gridSize())
        if al_inicio:
            self.list.insertItem(0, item)
        else:
            self.list.addItem(item)
        return item

    def _folder_count(self, folder_id: str) -> int:
        org = self.organizer
        if self._counts is None or self._counts[0] is not org:
            cuenta: dict[str, int] = {}
            for carpeta in org.folders.values():
                cuenta[carpeta.parent] = cuenta.get(carpeta.parent, 0) + 1
            for info in self._library.values():
                dentro = org.folder_of(info.path)
                cuenta[dentro] = cuenta.get(dentro, 0) + 1
            self._counts = (org, cuenta)
        return self._counts[1].get(folder_id, 0)

    def _add(self, info, selected: bool) -> None:
        path = Path(info.path)
        item = QListWidgetItem(path.name)
        item.setData(PATH_ROLE, str(path))
        item.setData(KIND_ROLE, info.kind)
        item.setData(LABEL_ROLE, self.organizer.label_of(path))
        if info.kind != IMAGE:
            item.setData(DURATION_ROLE, float(getattr(info, "duration", 0.0) or 0.0))
        item.setToolTip(self._describe(info))
        item.setSizeHint(self.list.gridSize())
        imagen = self._thumbs.get(path)
        item.setIcon(QIcon(QPixmap.fromImage(imagen)) if imagen is not None
                     else _placeholder_icon(info.kind))
        item.setData(THUMB_ROLE, imagen is not None)
        self.list.addItem(item)
        self._list_items[path] = item
        item.setSelected(selected)
        if imagen is None and info.kind != AUDIO and path not in self._working \
                and path.exists():
            self._working.add(path)
            self._pool.start(_Miniatura(path, info.kind, self._aviso))

    # -- lista --

    def _sort_key(self, info):
        columna = self._sort[0]
        if columna == 1:
            return float(getattr(info, "duration", 0.0) or 0.0)
        if columna == 2:
            return (info.width or 0) * (info.height or 0)
        if columna == 3:
            return float(getattr(info, "fps", 0.0) or 0.0)
        if columna == 4:
            return self.organizer.label_of(info.path)
        return Path(info.path).name.lower()

    def _fill_tree(self, elegidas: set) -> None:
        self.tree.clear()
        self._tree_media, self._tree_folders = {}, {}
        org = self.organizer
        por_carpeta: dict[str, list] = {}
        for info in sorted(self._library.values(), key=self._sort_key, reverse=not self._sort[1]):
            por_carpeta.setdefault(org.folder_of(info.path), []).append(info)

        def llenar(padre_item, carpeta_id: str) -> None:
            destino = padre_item or self.tree.invisibleRootItem()
            carpetas = list(org.children(carpeta_id))
            if self._sort[0] == 0 and not self._sort[1]:
                carpetas.reverse()
            for carpeta in carpetas:
                item = self._tree_folder_item(carpeta)
                destino.addChild(item)
                self._tree_folders[carpeta.id] = item
                llenar(item, carpeta.id)
            for info in por_carpeta.get(carpeta_id, []):
                item = self._tree_media_item(info)
                destino.addChild(item)
                self._tree_media[Path(info.path)] = item
                if Path(info.path) in elegidas:
                    item.setSelected(True)

        llenar(None, ROOT)
        cab = self.tree.header()
        cab.setSortIndicator(self._sort[0], Qt.AscendingOrder if self._sort[1]
                             else Qt.DescendingOrder)

    def _tree_folder_item(self, carpeta) -> QTreeWidgetItem:
        item = QTreeWidgetItem([carpeta.name, "", "", "", ""])
        item.setData(0, KIND_ROLE, KIND_FOLDER)
        item.setData(0, FOLDER_ROLE, carpeta.id)
        item.setFlags(item.flags() | Qt.ItemIsEditable)
        etiqueta = self.organizer.folder_label(carpeta.id)
        item.setData(0, LABEL_ROLE, etiqueta)
        item.setIcon(0, _swatch(label_color(etiqueta) or theme.MUY_TENUE, folder=True))
        self._tree_label_cell(item, etiqueta)
        return item

    def _tree_label_cell(self, item, etiqueta: int) -> None:
        if etiqueta:
            item.setText(4, label_name(etiqueta))
            item.setIcon(4, _swatch(label_color(etiqueta)))

    def _tree_media_item(self, info) -> QTreeWidgetItem:
        path = Path(info.path)
        duracion = float(getattr(info, "duration", 0.0) or 0.0)
        item = QTreeWidgetItem([
            path.name, _duration(duracion) if info.kind != IMAGE else "—", _res(info),
            f"{info.fps:g}" if info.kind == VIDEO and info.fps else "—", ""])
        item.setData(0, PATH_ROLE, str(path))
        item.setData(0, KIND_ROLE, info.kind)
        item.setToolTip(0, self._describe(info))
        etiqueta = self.organizer.label_of(path)
        item.setData(0, LABEL_ROLE, etiqueta)
        self._tree_label_cell(item, etiqueta)
        imagen = self._thumbs.get(path)
        item.setIcon(0, QIcon(QPixmap.fromImage(imagen)) if imagen is not None
                     else _placeholder_icon(info.kind))
        return item

    def _tree_toggled(self, item, abierto: bool) -> None:
        if self._building or item.data(0, KIND_ROLE) != KIND_FOLDER:
            return
        (self._expanded.add if abierto else self._expanded.discard)(item.data(0, FOLDER_ROLE))

    def _header_clicked(self, columna: int) -> None:
        """Clic en una columna: ordena por ella; otro clic invierte el orden."""
        self._sort = (columna, not self._sort[1] if columna == self._sort[0] else True)
        self._rebuild()

    def sort_by(self, columna: int, ascendente: bool = True) -> None:
        self._sort = (columna, ascendente)
        self._rebuild()

    def _describe(self, info) -> str:
        partes = [Path(info.path).name]
        if info.kind == VIDEO:
            partes.append(f"{info.width}×{info.height}  ·  {info.fps:g} fps  ·  "
                          f"{_duration(info.duration)}")
            partes.append(f"{info.video_codec}" + (f" + {info.audio_codec}"
                                                    if info.audio_codec else "  ·  sin audio"))
        elif info.kind == AUDIO:
            partes.append(f"{_duration(info.duration)}  ·  {info.audio_codec}  ·  "
                          f"{info.channels} canal{'es' if info.channels != 1 else ''}")
        else:
            partes.append(f"{info.width}×{info.height}")
        if Path(info.path) in self._proxies:
            partes.append("Con proxy de 540p")
        if not Path(info.path).exists():
            partes.append("⚠ El archivo no está en su lugar")
        return "\n".join(partes)

    def set_proxies(self, originales) -> None:
        self._proxies = {Path(p) for p in originales}

    def _thumbnail_ready(self, path, imagen) -> None:
        path = Path(path)
        self._working.discard(path)
        if imagen is None or imagen.isNull():
            return
        self._thumbs[path] = imagen
        icono = QIcon(QPixmap.fromImage(imagen))
        self._building = True
        try:
            item = self._list_items.get(path)
            if item is not None:
                item.setIcon(icono)
                item.setData(THUMB_ROLE, True)
            fila = self._tree_media.get(path)
            if fila is not None:
                fila.setIcon(0, icono)
        finally:
            self._building = False

    def _tree_items(self):
        pendientes = deque(self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount()))
        while pendientes:
            item = pendientes.popleft()
            yield item
            pendientes.extendleft(reversed([item.child(i) for i in range(item.childCount())]))

    def wait_thumbnails(self, timeout_ms: int = 30000) -> bool:
        """Solo para las pruebas."""
        return self._pool.waitForDone(timeout_ms)

    # --- vista ------------------------------------------------------------

    @property
    def view_mode(self) -> str:
        return self._view

    def set_view_mode(self, modo: str) -> None:
        if modo not in (VIEW_ICONS, VIEW_LIST):
            return
        self._view = modo
        self.views.setCurrentIndex(0 if modo == VIEW_ICONS else 1)
        self.view_buttons[modo].setChecked(True)
        self.crumbs.setVisible(modo == VIEW_ICONS)
        self._update_count()

    def set_icon_size(self, ancho: int) -> None:
        """El deslizador: el ancho de la miniatura; el alto sale en 16:9."""
        ancho = max(MIN_CARD, min(MAX_CARD, int(ancho)))
        card = QSize(ancho, round(ancho * 9 / 16))
        self.list.card_size = card
        self.list.setGridSize(QSize(card.width() + 8, card.height() + 30))
        for i in range(self.list.count()):
            self.list.item(i).setSizeHint(self.list.gridSize())
        self.tree.setIconSize(QSize(max(32, ancho // 2), max(18, round(ancho // 2 * 9 / 16))))
        if self.size_slider.value() != ancho:
            self.size_slider.setValue(ancho)
        self.list.scheduleDelayedItemsLayout()
        self.list.viewport().update()

    @property
    def icon_size(self) -> int:
        return self.list.card_size.width()

    # --- carpetas ----------------------------------------------------------

    @property
    def current_folder(self) -> str:
        return self._folder

    def open_folder(self, folder_id: str) -> None:
        self._folder = folder_id if folder_id in self.organizer.folders else ROOT
        self._sync_up_item()
        self._apply_filter_now()
        self._rebuild_crumbs()

    def _rebuild_crumbs(self) -> None:
        while self._crumb_row.count():
            item = self._crumb_row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        ruta = [("Proyecto", ROOT)] + [(f.name, f.id) for f in self.organizer.path_of(self._folder)]
        if self._filtering():
            ruta = [("Resultados de la búsqueda", None)]
        for n, (nombre, ident) in enumerate(ruta):
            if n:
                flecha = QLabel("›")
                flecha.setStyleSheet(f"color:{theme.MUY_TENUE}; padding: 0 2px;")
                self._crumb_row.addWidget(flecha)
            boton = QToolButton()
            boton.setText(nombre)
            boton.setFocusPolicy(Qt.NoFocus)
            boton.setCursor(Qt.PointingHandCursor)
            boton.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
            if n == len(ruta) - 1:
                boton.setStyleSheet(f"QToolButton {{ color: {theme.TEXTO}; font-weight: 600; }}")
            if ident is not None:
                boton.clicked.connect(lambda _=False, i=ident: self.open_folder(i))
            self._crumb_row.addWidget(boton)
        self._crumb_row.addStretch(1)

    def _commit_change(self, etiqueta: str) -> None:
        self._rebuild()
        self.organize_changed.emit(etiqueta)

    def new_folder(self, name: str = "Carpeta nueva", parent: str | None = None) -> str:
        """Crea una carpeta (dentro de `parent`, o de donde estás) y devuelve su id."""
        if parent is None:
            parent = self._target_parent()
        carpeta = self.organizer.new_folder(parent, name)
        if parent and self._view == VIEW_LIST:
            self._expanded.add(parent)
        self._commit_change("Nueva carpeta")
        return carpeta.id

    def _target_parent(self) -> str:
        """Dónde cae una carpeta nueva: la actual, o la seleccionada en la lista."""
        if self._view == VIEW_ICONS:
            return self._folder
        for item in self.tree.selectedItems():
            if item.data(0, KIND_ROLE) == KIND_FOLDER:
                return item.data(0, FOLDER_ROLE)
            return self.organizer.folder_of(item.data(0, PATH_ROLE))
        return ROOT

    def new_folder_interactive(self) -> str:
        """Ctrl+B y el botón: la carpeta nace con el nombre listo para escribir."""
        if self.pages.currentIndex() == 1:
            self.tab_button(TAB_MEDIA).click()
        if self._filtering():
            self.search.clear()
            self.kind.setCurrentText("Todo")
        ident = self.new_folder()
        self.edit_folder_name(ident)
        return ident

    def edit_folder_name(self, folder_id: str) -> None:
        if self._view == VIEW_ICONS:
            for i in range(self.list.count()):
                item = self.list.item(i)
                if item.data(KIND_ROLE) == KIND_FOLDER and item.data(FOLDER_ROLE) == folder_id \
                        and not item.data(UP_ROLE):
                    self.list.setCurrentItem(item)
                    self.list.editItem(item)
                    return
        else:
            for item in self._tree_items():
                if item.data(0, KIND_ROLE) == KIND_FOLDER and item.data(0, FOLDER_ROLE) == folder_id:
                    self.tree.setCurrentItem(item)
                    self.tree.editItem(item, 0)
                    return

    def rename_selected(self) -> None:
        """F2: renombra la carpeta seleccionada."""
        ids = self.selected_folders()
        if ids:
            self.edit_folder_name(ids[0])

    def rename_folder(self, folder_id: str, name: str) -> bool:
        if not self.organizer.rename(folder_id, name):
            self._rebuild()          # nombre vacío o igual: se regresa el texto de antes
            return False
        self._commit_change("Renombrar carpeta")
        return True

    def _item_edited(self, item) -> None:
        if self._building or item.data(KIND_ROLE) != KIND_FOLDER or item.data(UP_ROLE):
            return
        self.rename_folder(item.data(FOLDER_ROLE), item.text())

    def _tree_item_edited(self, item, columna: int) -> None:
        if self._building or columna != 0 or item.data(0, KIND_ROLE) != KIND_FOLDER:
            return
        self.rename_folder(item.data(0, FOLDER_ROLE), item.text(0))

    def _ask_delete(self, carpeta, cuantos: int) -> bool:
        detalle = (f"Sus {cuantos} elementos suben a la carpeta de arriba; no se borra "
                   f"ningún archivo." if cuantos else "Está vacía.")
        respuesta = QMessageBox.question(
            self, "Borrar carpeta", f"¿Borrar la carpeta «{carpeta.name}»?\n{detalle}",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        return respuesta == QMessageBox.Yes

    def delete_folder(self, folder_id: str, confirm: bool = True) -> bool:
        """Borra la carpeta: lo que tenía sube a su padre. Pide confirmación."""
        carpeta = self.organizer.folders.get(folder_id)
        if carpeta is None:
            return False
        if confirm and not self.confirm_delete(carpeta, self._folder_count(folder_id)):
            return False
        # Si estás parado dentro de lo que se borra, subes a su padre.
        dentro = self._folder == folder_id or folder_id in {
            f.id for f in self.organizer.path_of(self._folder)}
        self.organizer.delete(folder_id)
        if dentro:
            self._folder = carpeta.parent
        self._expanded.discard(folder_id)
        self._commit_change("Borrar carpeta")
        return True

    def move_media(self, paths, folder_id: str) -> int:
        movidos = self.organizer.move_media([Path(p) for p in paths], folder_id)
        if movidos:
            self._commit_change("Mover a una carpeta")
        return movidos

    def move_folder(self, folder_id: str, parent: str) -> bool:
        if not self.organizer.move_folder(folder_id, parent):
            return False
        self._commit_change("Mover carpeta")
        return True

    def _dropped(self, destino: str, rutas: list, carpetas: list) -> None:
        cambios = 0
        if rutas:
            cambios += self.organizer.move_media([Path(r) for r in rutas], destino)
        for ident in carpetas:
            cambios += int(self.organizer.move_folder(ident, destino))
        if cambios:
            self._commit_change("Mover a una carpeta")

    def set_label(self, paths, indice: int, folders=()) -> int:
        """Pone la etiqueta de color a medios (y carpetas). 0 la quita."""
        cambios = self.organizer.set_label([Path(p) for p in paths], indice)
        cambios += self.organizer.set_folder_label(folders, indice)
        if cambios:
            self._commit_change("Etiqueta de color")
        return cambios

    # --- selección ----------------------------------------------------------

    def selected_paths(self) -> list[Path]:
        if self._view == VIEW_ICONS:
            return [self.path_of(i) for i in self.list.selectedItems() if i.data(PATH_ROLE)]
        return [Path(i.data(0, PATH_ROLE)) for i in self.tree.selectedItems()
                if i.data(0, PATH_ROLE)]

    def selected_folders(self) -> list[str]:
        if self._view == VIEW_ICONS:
            return [i.data(FOLDER_ROLE) for i in self.list.selectedItems()
                    if i.data(KIND_ROLE) == KIND_FOLDER and not i.data(UP_ROLE)]
        return [i.data(0, FOLDER_ROLE) for i in self.tree.selectedItems()
                if i.data(0, KIND_ROLE) == KIND_FOLDER]

    def _selection_changed(self) -> None:
        self.insert_button.setEnabled(bool(self.selected_paths()))

    def _activated(self, item) -> None:
        """Doble clic en la vista de íconos."""
        if item.data(KIND_ROLE) == KIND_FOLDER:
            if item.data(UP_ROLE):
                self.open_folder(item.data(FOLDER_ROLE))
            elif self.list.last_double_in_label:
                self.edit_folder_name(item.data(FOLDER_ROLE))      # doble clic en el nombre
            else:
                self.open_folder(item.data(FOLDER_ROLE))
            return
        self.open_requested.emit(Path(item.data(PATH_ROLE)))

    def _tree_activated(self, item, columna: int) -> None:
        if item.data(0, KIND_ROLE) == KIND_FOLDER:
            if columna == 0:
                self.tree.editItem(item, 0)
            return
        self.open_requested.emit(Path(item.data(0, PATH_ROLE)))

    # --- clic derecho -------------------------------------------------------

    def _context_menu(self, vista, pos) -> None:
        menu = self.build_context_menu(vista, pos)
        menu.exec(vista.viewport().mapToGlobal(pos))

    def build_context_menu(self, vista, pos=None) -> QMenu:
        """El menú del clic derecho. Separado de `exec` para poder probarlo."""
        menu = QMenu(self)
        if pos is not None:
            item = vista.itemAt(pos)
            if item is not None and not item.isSelected():
                vista.clearSelection()
                item.setSelected(True)
        rutas, carpetas = self.selected_paths(), self.selected_folders()
        nueva = menu.addAction("Nueva carpeta")
        nueva.triggered.connect(lambda: self.new_folder_interactive())
        if carpetas:
            menu.addAction("Renombrar\tF2").triggered.connect(self.rename_selected)
            menu.addAction("Borrar carpeta").triggered.connect(
                lambda: [self.delete_folder(c) for c in carpetas])
        if rutas:
            menu.addSeparator()
            menu.addAction("Abrir en el monitor de origen").triggered.connect(
                lambda: self.open_requested.emit(rutas[0]))
            menu.addAction("Insertar en el playhead").triggered.connect(self._insert_selected)
        if rutas or carpetas:
            menu.addSeparator()
            mover = menu.addMenu("Mover a")
            destinos = [("Proyecto (raíz)", ROOT)] + [
                (" › ".join(f.name for f in self.organizer.path_of(c.id)), c.id)
                for c in sorted(self.organizer.folders.values(),
                                key=lambda c: " ".join(x.name.lower()
                                                       for x in self.organizer.path_of(c.id)))]
            prohibidos = set(carpetas)
            for ident in carpetas:
                prohibidos |= self.organizer.descendants(ident)
            for nombre, destino in destinos:
                if destino in prohibidos:
                    continue
                mover.addAction(nombre).triggered.connect(
                    lambda _=False, d=destino: self._dropped(d, [str(r) for r in rutas], carpetas))
            etiquetas = menu.addMenu("Etiqueta de color")
            for indice, (nombre, color) in enumerate(LABELS):
                accion = etiquetas.addAction(_swatch(color) if color else QIcon(), nombre)
                accion.triggered.connect(
                    lambda _=False, i=indice: self.set_label(rutas, i, carpetas))
        return menu

    # --- buscar -----------------------------------------------------------

    def visible_paths(self) -> list[Path]:
        self._flush_filter()
        if self._view == VIEW_LIST:
            return [p for p, i in self._tree_media.items() if not i.isHidden()]
        return [Path(self.list.item(i).data(PATH_ROLE)) for i in range(self.list.count())
                if self.list.item(i).data(PATH_ROLE) and not self.list.item(i).isHidden()]

    def folder_names(self) -> list[str]:
        """Los nombres de las carpetas que se ven ahora en la vista de íconos."""
        self._flush_filter()
        return [i.text() for i in self._list_folders.values() if not i.isHidden()]

    def _update_count(self) -> None:
        self._counts = None
        total = len(self._library)
        visibles = len(self._matching())
        if total == 0:
            self._count.setText("Importa videos, audios o imágenes para empezar.")
        elif visibles == total:
            carpetas = len(self.organizer.folders)
            extra = f"  ·  {carpetas} carpeta{'s' if carpetas != 1 else ''}" if carpetas else ""
            self._count.setText(f"{total} archivo{'s' if total != 1 else ''}{extra}")
        else:
            self._count.setText(f"{visibles} de {total}")
        self.insert_button.setEnabled(bool(self.selected_paths()))
        self.insert_button.setVisible(total > 0 and self.pages.currentIndex() == 0)

    @staticmethod
    def path_of(item) -> Path:
        return Path(item.data(PATH_ROLE))

    def _insert_selected(self) -> None:
        for path in self.selected_paths():
            self.insert_requested.emit(path)

    def mime_for(self, paths) -> QMimeData:
        """Los datos que lleva un arrastre. Separado para poder probarlo."""
        items = [self.list.item(i) for i in range(self.list.count())
                 if self.list.item(i).data(PATH_ROLE)
                 and Path(self.list.item(i).data(PATH_ROLE)) in {Path(p) for p in paths}]
        return self.list.mimeData(items)


_PLACEHOLDER_ICONS: dict[str, QIcon] = {}


def _placeholder_icon(kind: str) -> QIcon:
    if kind not in _PLACEHOLDER_ICONS:
        _PLACEHOLDER_ICONS[kind] = QIcon(placeholder(kind))
    return _PLACEHOLDER_ICONS[kind]


class _FolderUp:
    """El elemento «..» de la vista de íconos: sube a `parent_id`."""

    def __init__(self, parent_id: str) -> None:
        self.parent_id = parent_id
        self.name = ".."


def _swatch(color: str, folder: bool = False) -> QIcon:
    """Un cuadrito de color (o una carpetita) para las columnas y los menús."""
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color or theme.MUY_TENUE))
    if folder:
        painter.drawPath(_folder_path(QRectF(1, 1, 14, 14)))
    else:
        painter.drawRoundedRect(QRectF(2, 2, 12, 12), 3, 3)
    painter.end()
    return QIcon(pixmap)

"""Los paneles propios del modo Diseño: plantillas, «Animar», los ajustes de
la composición y el editor de curvas.

Lo de poner texto, formas, imágenes y dibujar son los paneles de Vortex Photo
tal cual (`ui/photo/panels.py`); aquí solo va lo que tiene que ver con el
tiempo.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from vortex_studio.design import io as design_io
from vortex_studio.design import link, presets, templates
from vortex_studio.design import model as dm
from vortex_studio.design.model import Composition
from vortex_studio.design.render import CompRenderer
from vortex_studio.model import keyframes as kf
from vortex_studio.photo.document import KIND_TEXT
from vortex_studio.ui import theme
from vortex_studio.ui.keyframe_editor import CurveGraph
from vortex_studio.ui.photo.controls import ColorButton, PSlider, Segmented, heading, muted
from vortex_studio.ui.photo.panels import _subtitle, scrolled

THUMB_W, THUMB_H = 124, 70

SIZES = (("Horizontal 1080p", 1920, 1080), ("Vertical (Reels, TikTok)", 1080, 1920),
         ("Cuadrado", 1080, 1080), ("4K", 3840, 2160), ("720p", 1280, 720))

# Las miniaturas de las plantillas no cambian: se dibujan una vez por sesión.
_thumbs: dict[str, QPixmap] = {}
_thumb_renderer: CompRenderer | None = None


def comp_thumbnail(comp: Composition, key: str | None = None, width: int = THUMB_W,
                   height: int = THUMB_H) -> QPixmap:
    """La composición a media vida sobre una tarjeta oscura."""
    global _thumb_renderer
    if key and key in _thumbs:
        return _thumbs[key]
    if _thumb_renderer is None:
        _thumb_renderer = CompRenderer(link.STORE, max_cache_bytes=24 * 1024 * 1024)
    lienzo = QImage(width * 2, height * 2, QImage.Format_ARGB32_Premultiplied)
    lienzo.fill(QColor("#1b1b1f"))
    try:
        img = _thumb_renderer.thumbnail(comp, max(width, height) * 2)
    except Exception:
        img = None
    if img is not None and not img.isNull():
        p = QPainter(lienzo)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        escala = min(lienzo.width() / img.width(), lienzo.height() / img.height())
        w, h = img.width() * escala, img.height() * escala
        p.drawImage(QRectF((lienzo.width() - w) / 2, (lienzo.height() - h) / 2, w, h), img)
        p.end()
    pix = QPixmap.fromImage(lienzo)
    pix.setDevicePixelRatio(2.0)
    if key:
        _thumbs[key] = pix
    return pix


class TemplateCard(QToolButton):
    """Miniatura con el nombre debajo."""

    def __init__(self, comp: Composition, pix: QPixmap) -> None:
        super().__init__()
        self.comp = comp
        self._pix = pix
        self._hover = False
        self.setFixedSize(THUMB_W + 8, THUMB_H + 30)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setToolTip(f"{comp.name}\n{comp.note}" if comp.note else comp.name)
        self.setAccessibleName(comp.name)

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        caja = QRectF(4, 4, THUMB_W, THUMB_H)
        from PySide6.QtGui import QPainterPath, QPen
        recorte = QPainterPath()
        recorte.addRoundedRect(caja, 8, 8)
        p.save()
        p.setClipPath(recorte)
        p.drawPixmap(caja.toRect(), self._pix)
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.ACENTO if self._hover else theme.BORDE_FUERTE), 1.2))
        p.drawRoundedRect(caja, 8, 8)
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(theme.TEXTO if self._hover else theme.TENUE))
        nombre = p.fontMetrics().elidedText(self.comp.name, Qt.ElideRight, THUMB_W)
        p.drawText(QRectF(4, THUMB_H + 7, THUMB_W, 18), Qt.AlignLeft | Qt.AlignVCenter, nombre)
        p.end()


class TemplatesPanel(QWidget):
    """«Examinar»: las plantillas de fábrica por categoría y las propias."""

    chosen = Signal(object)          # una Composition nueva, lista para el proyecto

    def __init__(self, title: str = "Plantillas", hint: str = "") -> None:
        super().__init__()
        self.cards: list[TemplateCard] = []
        self._built = False
        self._inner = QWidget()
        self._lay = QVBoxLayout(self._inner)
        self._lay.setContentsMargins(14, 14, 10, 14)
        self._lay.setSpacing(6)
        self._title, self._hint = title, hint
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.addWidget(scrolled(self._inner))

    def showEvent(self, e) -> None:
        # Las miniaturas se dibujan hasta que alguien abre el panel.
        if not self._built:
            self.rebuild()
        super().showEvent(e)

    def rebuild(self) -> None:
        self._built = True
        while self._lay.count():
            item = self._lay.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout() is not None:
                while item.layout().count():
                    w = item.layout().takeAt(0).widget()
                    if w is not None:
                        w.hide()
                        w.deleteLater()
        self.cards = []
        if self._title:
            self._lay.addWidget(heading(self._title))
        if self._hint:
            self._lay.addWidget(muted(self._hint))
        grupos: dict[str, list] = {c: [] for c in templates.CATEGORIES}
        for comp in templates.builtin():
            grupos.setdefault(comp.category or "Otros", []).append((comp, "f:" + comp.name))
        propias = [(comp, None) for _ruta, comp in design_io.user_templates()]
        if propias:
            grupos = {"Mis plantillas": propias, **grupos}
        for categoria, lista in grupos.items():
            if not lista:
                continue
            self._lay.addWidget(_subtitle(categoria))
            rejilla = QGridLayout()
            rejilla.setSpacing(4)
            rejilla.setContentsMargins(0, 0, 0, 0)
            for i, (comp, clave) in enumerate(lista):
                tarjeta = TemplateCard(comp, comp_thumbnail(comp, clave))
                tarjeta.clicked.connect(lambda _=False, c=comp: self.chosen.emit(templates.instantiate(c)))
                rejilla.addWidget(tarjeta, i // 2, i % 2, Qt.AlignLeft)
                self.cards.append(tarjeta)
            self._lay.addLayout(rejilla)
        self._lay.addStretch(1)


class AnimatePanel(QWidget):
    """Animaciones de un clic sobre la capa elegida."""

    def __init__(self, session) -> None:
        super().__init__()
        self.s = session
        self._sync = False
        inner = QWidget()
        # Botones angostos: caben dos por fila en el panel de 292 px.
        inner.setStyleSheet("QPushButton { padding: 6px 4px; min-width: 0px; }")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(14, 14, 16, 14)
        lay.setSpacing(8)
        lay.addWidget(heading("Animar"))
        self.hint = muted("Elige una capa y dale una entrada. Se ve al instante; "
                          "todo se puede afinar después con keyframes.")
        lay.addWidget(self.hint)

        lay.addWidget(_subtitle("Entrada"))
        self.in_buttons: dict[str, QPushButton] = {}
        lay.addLayout(self._grid([("Ninguna", "", "")] + list(presets.GALLERY), self.in_buttons,
                                 lambda nombre, unidad: self._entrada(nombre, unidad)))
        self.in_time = PSlider("Duración", 0.1, 3.0, 0.6, div=10.0, suffix=" s")
        self.in_time.committed.connect(lambda v: self._tiempo("anim_in_time", v, "Duración de la entrada"))
        lay.addWidget(self.in_time)

        self.text_title = _subtitle("Texto, por partes")
        lay.addWidget(self.text_title)
        self.unit = Segmented([("", "Todo"), ("char", "Letras"), ("word", "Palabras"), ("line", "Líneas")])
        self.unit.changed.connect(self._unidad)
        lay.addWidget(self.unit)
        self.text_buttons: dict[str, QPushButton] = {}
        self.text_grid = QWidget()
        tg = QVBoxLayout(self.text_grid)
        tg.setContentsMargins(0, 0, 0, 0)
        tg.addLayout(self._grid(list(presets.TEXT_GALLERY), self.text_buttons,
                                lambda nombre, unidad: self._entrada(nombre, unidad), columnas=1))
        lay.addWidget(self.text_grid)

        lay.addWidget(_subtitle("Salida"))
        self.out_buttons: dict[str, QPushButton] = {}
        salidas = [("Ninguna", "", "")] + [g for g in presets.GALLERY if g[1] in presets.OUT_PRESETS]
        lay.addLayout(self._grid(salidas, self.out_buttons,
                                 lambda nombre, _u: self.s.apply_preset(nombre, out=True)))
        self.out_time = PSlider("Duración", 0.1, 3.0, 0.4, div=10.0, suffix=" s")
        self.out_time.committed.connect(lambda v: self._tiempo("anim_out_time", v, "Duración de la salida"))
        lay.addWidget(self.out_time)

        lay.addWidget(_subtitle("Más"))
        self.btn_counter = QPushButton("Contador de números")
        self.btn_counter.setToolTip("El texto cuenta desde 0 hasta el número que tiene escrito")
        self.btn_counter.clicked.connect(lambda: self.s.apply_counter())
        lay.addWidget(self.btn_counter)
        self.btn_bake = QPushButton("Convertir en keyframes")
        self.btn_bake.setToolTip("Pasa la entrada y la salida a keyframes para editarlas a mano")
        self.btn_bake.clicked.connect(lambda: self.s.bake_presets())
        lay.addWidget(self.btn_bake)
        self.motion_blur = QCheckBox("Desenfoque de movimiento")
        self.motion_blur.setToolTip("Lo que se mueve rápido deja estela, como en una cámara de verdad")
        self.motion_blur.toggled.connect(self._blur)
        lay.addWidget(self.motion_blur)
        lay.addStretch(1)
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.addWidget(scrolled(inner))
        session.selection_changed.connect(self.refresh)
        session.committed.connect(lambda _l: self.refresh())
        session.document_replaced.connect(self.refresh)
        self.refresh()

    def _grid(self, opciones, destino: dict, accion, columnas: int = 2) -> QGridLayout:
        rejilla = QGridLayout()
        rejilla.setSpacing(4)
        for i, (visible, nombre, unidad) in enumerate(opciones):
            b = QPushButton(visible)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.PointingHandCursor)
            p = presets.PRESETS.get(nombre)
            if p is not None and p.hint:
                b.setToolTip(p.hint)
            b.clicked.connect(lambda _=False, n=nombre, u=unidad: accion(n, u))
            rejilla.addWidget(b, i // columnas, i % columnas)
            destino[f"{nombre}|{unidad}"] = b
        return rejilla

    def _entrada(self, nombre: str, unidad: str) -> None:
        self.s.apply_preset(nombre, unidad)
        self.refresh()

    def _unidad(self, unidad) -> None:
        if self._sync:
            return
        capas = [c for c in self.s.selected_clayers() if c.kind == KIND_TEXT and c.anim_in]
        if capas:
            self.s.apply_preset(capas[0].anim_in, unidad or "")

    def _tiempo(self, campo: str, valor: float, etiqueta: str) -> None:
        if self._sync:
            return
        capas = self.s.selected_clayers()
        if capas:
            self.s.change(etiqueta, lambda: [setattr(c, campo, max(0.05, float(valor))) for c in capas])

    def _blur(self, on: bool) -> None:
        if not self._sync and on != self.s.comp.motion_blur:
            self.s.change("Desenfoque de movimiento", lambda: setattr(self.s.comp, "motion_blur", on))

    def refresh(self) -> None:
        self._sync = True
        capas = self.s.selected_clayers()
        cl = capas[0] if capas else None
        texto = cl is not None and cl.kind == KIND_TEXT
        for clave, b in {**self.in_buttons, **self.text_buttons}.items():
            nombre, unidad = clave.split("|")
            b.setEnabled(cl is not None)
            b.setChecked(cl is not None and cl.anim_in == nombre
                         and (cl.anim_unit if texto else "") == unidad)
        for clave, b in self.out_buttons.items():
            b.setEnabled(cl is not None)
            b.setChecked(cl is not None and cl.anim_out == clave.split("|")[0])
        for w in (self.text_title, self.unit, self.text_grid):
            w.setVisible(texto)
        self.unit.set_value(cl.anim_unit if texto else "")
        self.in_time.setEnabled(bool(cl and cl.anim_in))
        self.out_time.setEnabled(bool(cl and cl.anim_out))
        if cl is not None:
            self.in_time.set_value(cl.anim_in_time)
            self.out_time.set_value(cl.anim_out_time)
        self.btn_counter.setEnabled(texto)
        self.btn_bake.setEnabled(bool(cl and (cl.anim_in or cl.anim_out)))
        self.motion_blur.setChecked(self.s.comp.motion_blur)
        self._sync = False


class CompDialog(QDialog):
    """Ajustes de la composición: nombre, tamaño, cuadros por segundo, duración y fondo."""

    def __init__(self, comp: Composition, parent=None, title: str = "Ajustes de la composición") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setStyleSheet(theme.WINDOW_STYLE)
        self.setMinimumWidth(380)
        form = QFormLayout()
        form.setSpacing(10)
        self.name = QLineEdit(comp.name)
        form.addRow("Nombre", self.name)
        self.size = QComboBox()
        for nombre, w, h in SIZES:
            self.size.addItem(f"{nombre}  ·  {w} × {h}", (w, h))
        self.size.addItem("Personalizado", None)
        self.size.currentIndexChanged.connect(self._preset)
        form.addRow("Tamaño", self.size)
        self.width = QSpinBox()
        self.height = QSpinBox()
        for caja, valor in ((self.width, comp.width), (self.height, comp.height)):
            caja.setRange(16, 8192)
            caja.setSuffix(" px")
            caja.setValue(int(valor))
            caja.valueChanged.connect(self._custom)
        fila = QHBoxLayout()
        fila.addWidget(self.width)
        fila.addWidget(QLabel("×"))
        fila.addWidget(self.height)
        form.addRow("", fila)
        self.fps = QComboBox()
        for f in (24, 25, 30, 50, 60):
            self.fps.addItem(f"{f} fps", float(f))
        indice = self.fps.findData(float(round(comp.fps)))
        self.fps.setCurrentIndex(indice if indice >= 0 else 2)
        form.addRow("Cuadros", self.fps)
        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.2, 600.0)
        self.duration.setDecimals(2)
        self.duration.setSingleStep(0.5)
        self.duration.setSuffix(" s")
        self.duration.setValue(comp.duration)
        form.addRow("Duración", self.duration)
        self.transparent = QCheckBox("Transparente (para ponerlo sobre el video)")
        self.transparent.setChecked(comp.background is None)
        self.background = ColorButton(comp.background or "#101014", "Color del fondo")
        self.transparent.toggled.connect(lambda on: self.background.setEnabled(not on))
        self.background.setEnabled(comp.background is not None)
        fila = QHBoxLayout()
        fila.addWidget(self.transparent, 1)
        fila.addWidget(self.background)
        form.addRow("Fondo", fila)
        botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        botones.button(QDialogButtonBox.Ok).setText("Aceptar")
        botones.button(QDialogButtonBox.Ok).setObjectName("primario")
        botones.button(QDialogButtonBox.Cancel).setText("Cancelar")
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 16)
        lay.addLayout(form)
        lay.addSpacing(8)
        lay.addWidget(botones)
        self._custom()

    def _preset(self) -> None:
        medida = self.size.currentData()
        if medida:
            for caja, v in ((self.width, medida[0]), (self.height, medida[1])):
                caja.blockSignals(True)
                caja.setValue(v)
                caja.blockSignals(False)

    def _custom(self) -> None:
        actual = (self.width.value(), self.height.value())
        indice = next((i for i, (_n, w, h) in enumerate(SIZES) if (w, h) == actual), len(SIZES))
        self.size.blockSignals(True)
        self.size.setCurrentIndex(indice)
        self.size.blockSignals(False)

    def values(self) -> dict:
        color = getattr(self.background, "color", None)
        color = color() if callable(color) else color
        return {"name": self.name.text().strip() or "Composición",
                "width": self.width.value(), "height": self.height.value(),
                "fps": float(self.fps.currentData()), "duration": float(self.duration.value()),
                "background": None if self.transparent.isChecked() else (color or "#101014")}

    def apply_to(self, comp: Composition) -> None:
        for campo, valor in self.values().items():
            setattr(comp, campo, valor)


class _CurveTarget:
    """Lo que `CurveGraph` (el editor de curvas del editor de video) cree que
    es un clip: los keyframes de **una** ruta de la capa. La ruta lleva un
    prefijo para que no la confunda con un parámetro de clip («x», «scale»…)."""

    def __init__(self, cl, ruta: str) -> None:
        self.cl = cl
        self.ruta = ruta
        self.path = "d:" + ruta
        self.anim = {self.path: [list(k) for k in cl.anim.get(ruta, [])]}
        self.duration = max(0.04, cl.out - cl.offset)

    def write_back(self) -> None:
        puntos = self.anim.get(self.path) or []
        if puntos:
            self.cl.anim[self.ruta] = [list(k) for k in puntos]


RUTA_NOMBRE = {"x": "X", "y": "Y", "w": "Ancho", "h": "Alto", "r": "Rojo", "g": "Verde",
               "b": "Azul", "a": "Alfa"}


class CurveDialog(QDialog):
    """El editor de curvas de una propiedad: los mismos puntos y manijas bezier
    que el del editor de video."""

    def __init__(self, session, cl, prop: dm.Prop, parent=None) -> None:
        super().__init__(parent)
        self.s, self.cl, self.prop = session, cl, prop
        self.setWindowTitle(f"Curva · {cl.name} · {prop.label}")
        self.setStyleSheet(theme.WINDOW_STYLE)
        self.resize(760, 420)
        self.graph = CurveGraph()
        self.target: _CurveTarget | None = None
        self.paths = QComboBox()
        for ruta in prop.paths:
            self.paths.addItem(RUTA_NOMBRE.get(ruta.split(".")[-1], prop.label), ruta)
        self.paths.setVisible(len(prop.paths) > 1)
        self.paths.currentIndexChanged.connect(self._load)
        barra = QHBoxLayout()
        barra.addWidget(self.paths)
        barra.addStretch(1)
        for interp in kf.INTERPOLATIONS:
            b = QPushButton(interp)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, i=interp: self._interp(i))
            barra.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.addLayout(barra)
        lay.addWidget(self.graph, 1)
        lay.addWidget(muted("Doble clic en la curva pone un keyframe. Elige uno y dale «Bezier» "
                            "para sacar sus manijas."))
        self.graph.edited.connect(lambda: self._write(None))
        self.graph.released.connect(self._write)
        self._load()

    def _load(self) -> None:
        ruta = self.paths.currentData()
        if not self.cl.anim.get(ruta):
            # Sin keyframes no hay curva: se prende el cronómetro aquí mismo.
            dm.add_key(self.cl, self.prop.id, self.s.local(self.cl))
            self.s.change("Animar " + self.prop.label.lower())
        self.target = _CurveTarget(self.cl, ruta)
        self.graph.set_data(self.target, self.target.path, self.s.local(self.cl))

    def _write(self, etiqueta: str | None) -> None:
        if self.target is None:
            return
        self.target.write_back()
        self.s.change(etiqueta or "Curva", commit=etiqueta is not None)

    def _interp(self, interp: str) -> None:
        if self.graph.set_interpolation(interp):
            self._write(f"Interpolación {interp.lower()}")

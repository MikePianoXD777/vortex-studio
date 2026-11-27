"""«Controles de efectos»: el panel de Premiere, con cronómetro y mini línea de tiempo.

Del clip elegido muestra Movimiento (posición, escala, rotación, punto de
anclaje), Opacidad (con modo de fusión), Remapeo de tiempo si el clip lo
tiene, Volumen (en dB, en clips de audio) y los efectos que ya trae (color,
máscara, llave de croma, perspectiva). Cada grupo se pliega y tiene su botón
para restablecer.

Cada propiedad animable lleva:

- el **cronómetro**: prendido, hay un keyframe en el playhead y la propiedad
  se anima; apagado, pregunta si se borran los keyframes;
- las flechas **◀ ◆ ▶**: keyframe anterior, poner o quitar uno aquí, y el
  siguiente.

A la derecha, una **mini línea de tiempo** del clip con los rombos de cada
propiedad. Los rombos se arrastran en el tiempo y la línea tiene su propio
playhead, sincronizado con el de la secuencia.

No hay modelo nuevo: todo se lee y se escribe con `model/animate.py` (la
misma ruta de siempre: `transform.x`, `gain`…), así que lo que se anima aquí
se ve igual en el editor de keyframes, en las bandas del timeline, en el
preview y en la exportación.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from vortex_studio.model import animate, levels
from vortex_studio.model import keyframes as kf
from vortex_studio.model.blend import BLENDS, NORMAL
from vortex_studio.model.transform import NEUTRAL
from vortex_studio.ui import theme
from vortex_studio.ui.panels import PANEL_STYLE

ROW_H = 28
HEAD_H = 30
RULER_H = 22
LEFT_W = 372
KEY_GRAB = 7.0
PAD = 14

# Un grupo de efectos solo aparece si algo en él se salió de su valor neutro.
EFFECT_GROUPS = (
    ("color", "Color", "Color"),
    ("mascara", "Máscara", "Máscara"),
    ("croma", "Llave de croma", "Efectos"),
    ("perspectiva", "Perspectiva", "3D y distorsión"),
)


# --- descripción de las propiedades -------------------------------------------------

@dataclass
class Prop:
    path: str                    # ruta de `animate` («transform.x», «gain»…) o el campo suelto
    label: str
    group: str
    lo: float = 0.0
    hi: float = 100.0
    decimals: int = 1
    suffix: str = ""
    kind: str = "num"            # «num», «blend» o «tiempo»
    animatable: bool = True
    to_ui: Callable[[float], float] = field(default=lambda v: v, repr=False)
    from_ui: Callable[[float], float] = field(default=lambda v: v, repr=False)

    @property
    def is_transform(self) -> bool:
        return self.path.startswith("transform.")

    def default(self, clip) -> float | None:
        """El valor neutro en unidades del modelo, o None si no se conoce."""
        if self.path == "gain":
            return 1.0
        if self.is_transform:
            campo = self.path.split(".", 1)[1]
            return NEUTRAL.get(campo, 0.0)
        if self.path in ("anchor_x", "anchor_y"):
            return 0.0
        try:
            dueno, campo = animate._owner(clip, self.path)
            return float(getattr(type(dueno)(), campo))
        except Exception:
            return None


def _porcentaje(path, label, group, lo, hi, **kw) -> Prop:
    return Prop(path, label, group, lo, hi, 1, " %", to_ui=lambda v: v * 100.0,
                from_ui=lambda v: v / 100.0, **kw)


MOVIMIENTO = (
    _porcentaje("transform.x", "Posición X", "movimiento", -200, 200),
    _porcentaje("transform.y", "Posición Y", "movimiento", -200, 200),
    _porcentaje("transform.scale", "Escala", "movimiento", 1, 500),
    Prop("transform.rotation", "Rotación", "movimiento", -180, 180, 1, " °"),
    _porcentaje("anchor_x", "Anclaje X", "movimiento", -50, 50, animatable=False),
    _porcentaje("anchor_y", "Anclaje Y", "movimiento", -50, 50, animatable=False),
)
OPACIDAD = (
    _porcentaje("transform.opacity", "Opacidad", "opacidad", 0, 100),
    Prop("blend", "Modo de fusión", "opacidad", kind="blend", animatable=False),
)
TIEMPO = (Prop("time", "Tiempo del material", "tiempo", 0, 3600, 2, " s", kind="tiempo"),)
VOLUMEN = (Prop("gain", "Nivel", "volumen", levels.DB_MIN, levels.DB_MAX, 1, " dB",
                to_ui=lambda v: levels.gain_to_db(v) if v > 1e-6 else levels.DB_MIN,
                from_ui=levels.db_to_gain),)


def _is_remapped(clip) -> bool:
    return bool((getattr(clip, "anim", None) or {}).get(animate.TIME))


def effect_props(clip, disponibles=None) -> list[tuple[str, str, list[Prop]]]:
    """Los grupos de efectos con algo fuera de su valor neutro o animado.

    `disponibles` es `animate.params_for(clip)`, que es lo caro y no cambia
    mientras sea el mismo clip: el panel lo guarda y lo pasa aquí.
    """
    animados = set(animate.animated_paths(clip))
    salida = []
    if disponibles is None:
        disponibles = animate.params_for(clip)
    for gid, titulo, grupo in EFFECT_GROUPS:
        filas = []
        for p in disponibles:
            if p.group != grupo:
                continue
            fila = Prop(p.path, p.label, gid, p.minimum, p.maximum,
                        2 if (p.maximum - p.minimum) <= 10 else 1)
            neutro = fila.default(clip)
            if p.path in animados or (neutro is not None and abs(
                    animate.base_value(clip, p.path) - neutro) > 1e-6):
                filas.append(fila)
        if filas:
            salida.append((gid, titulo, filas))
    return salida


def groups_for(clip, audio: bool, disponibles=None) -> list[tuple[str, str, list[Prop]]]:
    if audio:
        grupos = [("volumen", "Volumen", list(VOLUMEN))]
    else:
        grupos = [("movimiento", "Movimiento", list(MOVIMIENTO)),
                  ("opacidad", "Opacidad", list(OPACIDAD))]
        if _is_remapped(clip):
            grupos.append(("tiempo", "Remapeo de tiempo", list(TIEMPO)))
        grupos += effect_props(clip, disponibles)
    return grupos


# --- leer y escribir (sin interfaz: lo usan el panel y las pruebas) ---------------------

def read_raw(clip, prop: Prop, local: float) -> float:
    if prop.path in ("anchor_x", "anchor_y"):
        return float(getattr(clip.transform, prop.path))
    return animate.value_at(clip, prop.path, local)


def write_raw(clip, prop: Prop, raw: float, local: float, tolerance: float = 1e-3,
              locked: bool = False) -> None:
    """Un valor nuevo: si la propiedad está animada, es un keyframe en el playhead.

    En una pista bloqueada no escribe nada, como el resto del editor.
    """
    if locked:
        return
    if prop.path in ("anchor_x", "anchor_y"):
        setattr(clip.transform, prop.path, float(raw))
        return
    raw = max(min(raw, animate.PARAMS[prop.path].maximum), animate.PARAMS[prop.path].minimum) \
        if prop.path in animate.PARAMS else raw
    if animate.is_animated(clip, prop.path):
        animate.set_keys_for(clip, prop.path, kf.set_key(
            animate.keys_for(clip, prop.path), round(local, 4), raw))
    else:
        animate.set_base(clip, prop.path, raw)


def key_here(clip, prop: Prop, local: float, tolerance: float):
    return kf.key_near(animate.keys_for(clip, prop.path), local, tolerance)


def restore(clip, props: list[Prop]) -> None:
    """Vuelve cada propiedad al neutro y le quita los keyframes."""
    for prop in props:
        if prop.kind == "blend":
            clip.blend = NORMAL
            continue
        if prop.kind == "tiempo":
            continue
        neutro = prop.default(clip)
        if prop.path in ("anchor_x", "anchor_y"):
            setattr(clip.transform, prop.path, 0.0)
            continue
        animate.set_keys_for(clip, prop.path, [])
        if neutro is not None:
            animate.set_base(clip, prop.path, neutro)


# --- la interfaz ------------------------------------------------------------------------

class Stopwatch(QAbstractButton):
    """El cronómetro: un relojito que se ilumina cuando la propiedad está animada."""

    def __init__(self) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setFixedSize(22, 22)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setToolTip("Cronómetro: anima esta propiedad con keyframes")

    def sizeHint(self) -> QSize:
        return QSize(22, 22)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        activo = self.isChecked()
        color = QColor("#e8c15a") if activo else QColor(theme.TENUE if self.isEnabled()
                                                        else theme.APAGADO)
        if self.underMouse() and not activo:
            color = QColor(theme.TEXTO)
        p.setPen(QPen(color, 1.5))
        p.setBrush(Qt.NoBrush)
        c = QPointF(11, 12)
        p.drawEllipse(c, 6, 6)
        p.drawLine(QPointF(11, 3.5), QPointF(11, 5.5))          # el botoncito de arriba
        p.drawLine(QPointF(9.5, 3), QPointF(12.5, 3))
        p.drawLine(c, QPointF(11, 8.5))                          # las manecillas
        p.drawLine(c, QPointF(13.5, 13.5))


class ScrubLabel(QLabel):
    """La etiqueta que se arrastra de lado a lado para cambiar el valor, como en Premiere."""

    dragged = Signal(float)         # cuánto se movió desde que se agarró, en pixeles
    finished = Signal()
    started = Signal()

    def __init__(self, text: str, scrub: bool) -> None:
        super().__init__(text)
        self._scrub = scrub
        self._x0 = None
        if scrub:
            self.setCursor(Qt.SizeHorCursor)
            self.setToolTip("Arrastra a los lados para cambiar el valor")

    def mousePressEvent(self, event) -> None:
        if self._scrub and event.button() == Qt.LeftButton:
            self._x0 = event.position().x()
            self.started.emit()

    def mouseMoveEvent(self, event) -> None:
        if self._x0 is not None:
            self.dragged.emit(event.position().x() - self._x0)

    def mouseReleaseEvent(self, _event) -> None:
        if self._x0 is not None:
            self._x0 = None
            self.finished.emit()


class PropRow(QWidget):
    """Una fila: etiqueta, cronómetro, ◀ ◆ ▶ y el valor."""

    def __init__(self, panel: "EffectControlsDock", prop: Prop) -> None:
        super().__init__()
        self.prop = prop
        self.panel = panel
        self.setFixedHeight(ROW_H)
        animable = prop.animatable and prop.kind != "blend"

        self.label = ScrubLabel(prop.label, prop.kind == "num")
        self.label.setStyleSheet(f"color:{theme.TENUE}; font-size:12px;")
        self.label.setMinimumWidth(110)

        self.stopwatch = Stopwatch()
        self.stopwatch.setEnabled(animable and prop.kind != "tiempo")
        self.stopwatch.clicked.connect(lambda on: panel._stopwatch_clicked(prop, on))

        def flecha(texto: str, tip: str) -> QToolButton:
            b = QToolButton()
            b.setText(texto)
            b.setToolTip(tip)
            b.setFixedSize(22, 22)
            b.setFocusPolicy(Qt.NoFocus)
            b.setAutoRaise(True)
            b.setEnabled(animable)
            b.setStyleSheet(f"QToolButton {{ color:{theme.TENUE}; border:none; font-size:11px; }}"
                            f"QToolButton:hover {{ color:{theme.TEXTO}; }}"
                            f"QToolButton:disabled {{ color:{theme.APAGADO}; }}")
            return b

        self.prev = flecha("◀", "Keyframe anterior")
        self.here = flecha("◆", "Poner o quitar un keyframe aquí")
        self.next = flecha("▶", "Keyframe siguiente")
        self.prev.clicked.connect(lambda: panel.step_key(prop.path, -1))
        self.next.clicked.connect(lambda: panel.step_key(prop.path, +1))
        self.here.clicked.connect(lambda: panel.toggle_key_here(prop.path))

        self.spin: QDoubleSpinBox | None = None
        self.combo: QComboBox | None = None
        self.readout: QLabel | None = None
        if prop.kind == "num":
            self.spin = QDoubleSpinBox()
            self.spin.setRange(prop.lo, prop.hi)
            self.spin.setDecimals(prop.decimals)
            self.spin.setSuffix(prop.suffix)
            self.spin.setKeyboardTracking(False)
            self.spin.setButtonSymbols(QDoubleSpinBox.NoButtons)
            self.spin.setAlignment(Qt.AlignRight)
            self.spin.setFixedWidth(86)
            self.spin.setStyleSheet(
                f"QDoubleSpinBox {{ background:{theme.CAMPO}; border:1px solid {theme.BORDE};"
                f" border-radius:6px; padding:2px 6px; color:{theme.TEXTO};"
                f" font-family:{theme.MONO}; font-size:11px; }}"
                # Sin flechas, Qt 6.12 igual les guarda lugar y el texto se queda en 1 px.
                "QDoubleSpinBox::up-button, QDoubleSpinBox::down-button"
                " { subcontrol-origin: border; width:0px; height:0px; image:none; border:none; }")
            self.spin.valueChanged.connect(lambda v: panel._spin_changed(prop, v))
            valor = self.spin
        elif prop.kind == "blend":
            self.combo = QComboBox()
            self.combo.addItems(BLENDS)
            self.combo.setFixedWidth(150)
            self.combo.currentTextChanged.connect(panel._blend_changed)
            valor = self.combo
        else:
            self.readout = QLabel("")
            self.readout.setStyleSheet(f"color:{theme.TEXTO}; font-family:monospace;")
            valor = self.readout

        self.label.started.connect(lambda: panel._scrub_started(prop))
        self.label.dragged.connect(lambda dx: panel._scrub_dragged(prop, dx))
        self.label.finished.connect(lambda: panel._scrub_finished(prop))

        lay = QHBoxLayout(self)
        lay.setContentsMargins(22, 0, 8, 0)
        lay.setSpacing(2)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.stopwatch)
        lay.addWidget(self.prev)
        lay.addWidget(self.here)
        lay.addWidget(self.next)
        lay.addSpacing(4)
        lay.addWidget(valor)


    def set_here(self, hay: bool) -> None:
        """El rombo se llena y se ilumina cuando hay un keyframe justo en el playhead."""
        if getattr(self, "_hay", None) is hay:
            return                      # cambiar la hoja de estilo en cada cuadro cuesta
        self._hay = hay
        self.here.setText("◆" if hay else "◇")
        self.here.setStyleSheet(
            f"QToolButton {{ color:{'#e8c15a' if hay else theme.TENUE}; border:none;"
            f" font-size:11px; }} QToolButton:hover {{ color:{theme.TEXTO}; }}"
            f" QToolButton:disabled {{ color:{theme.APAGADO}; }}")


class GroupHeader(QWidget):
    """La cabecera plegable de un grupo, con su botón de restablecer."""

    def __init__(self, panel: "EffectControlsDock", gid: str, title: str,
                 reset: bool) -> None:
        super().__init__()
        self.gid = gid
        self.setFixedHeight(HEAD_H)
        self.toggle = QPushButton()
        self.toggle.setFlat(True)
        self.toggle.setStyleSheet(
            f"QPushButton {{ color:{theme.TEXTO}; border:none; background:transparent;"
            " font-weight:600; font-size:12px; text-align:left; padding:0 0 0 6px; }")
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.setFocusPolicy(Qt.NoFocus)
        self.title = title
        self.toggle.clicked.connect(lambda: panel.set_collapsed(gid, not panel.is_collapsed(gid)))
        self.reset = QToolButton()
        self.reset.setText("↺")
        self.reset.setToolTip("Restablecer este grupo")
        self.reset.setFocusPolicy(Qt.NoFocus)
        self.reset.setStyleSheet(f"QToolButton {{ color:{theme.TENUE}; border:none; font-size:14px; }}"
                                 f"QToolButton:hover {{ color:{theme.TEXTO}; }}")
        self.reset.setVisible(reset)
        self.reset.clicked.connect(lambda: panel.reset_group(gid))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.addWidget(self.toggle, 1)
        lay.addWidget(self.reset)

    def set_open(self, abierto: bool) -> None:
        self.toggle.setText(f"{'▾' if abierto else '▸'}  {self.title}")


class MiniTimeline(QWidget):
    """Los rombos de cada propiedad a lo largo del clip, con su propio playhead."""

    edited = Signal()            # a medio arrastre
    released = Signal(str)       # al soltar, con la etiqueta del historial
    scrubbed = Signal(float)     # tiempo local al que se llevó el playhead

    def __init__(self) -> None:
        super().__init__()
        self.clip = None
        self.local = 0.0
        self.rows: list[tuple[str, Prop | None, int]] = []     # («grupo»|«prop», prop, alto)
        self._drag: dict | None = None
        self._scrub = False
        self.locked = False          # pista bloqueada: se ve y se mueve el playhead, nada más
        self._shown = None
        self.setMouseTracking(True)
        self.setMinimumWidth(220)

    def set_data(self, clip, local: float, rows) -> None:
        """Solo repinta si cambió el tiempo, el clip o algún keyframe."""
        foto = None
        if clip is not None:
            foto = (id(clip), round(local, 5), round(clip.duration, 5), self.locked,
                    tuple((tipo, getattr(prop, "path", None), h) if tipo == "prop"
                          else (tipo, tuple(q.path for q in prop or ()), h)
                          for tipo, prop, h in rows),
                    tuple(repr(animate.keys_for(clip, q.path))
                          for tipo, prop, _ in rows
                          for q in ((prop,) if tipo == "prop" else prop or ())
                          if animate.is_animated(clip, q.path)))
            if foto == self._shown:
                self.clip = clip
                return
        self._shown = foto
        self.clip, self.local, self.rows = clip, local, rows
        self.setFixedHeight(RULER_H + sum(h for *_, h in rows))
        self.update()

    # --- geometría ---------------------------------------------------------------

    def _span(self) -> tuple[float, float]:
        return float(PAD), float(max(PAD + 10, self.width() - PAD))

    def x_for(self, t: float) -> float:
        a, b = self._span()
        dur = max(1e-3, self.clip.duration if self.clip else 1.0)
        return a + (b - a) * max(0.0, min(1.0, t / dur))

    def time_for(self, x: float) -> float:
        a, b = self._span()
        dur = self.clip.duration if self.clip else 1.0
        return max(0.0, min(dur, (x - a) / max(1.0, b - a) * dur))

    def _outside(self, t: float) -> bool:
        return self.clip is not None and (t < -1e-6 or t > self.clip.duration + 1e-6)

    def row_y(self, index: int) -> float:
        return RULER_H + sum(h for *_, h in self.rows[:index])

    def key_pos(self, path: str, t: float) -> QPointF | None:
        """Dónde cae el rombo de esa propiedad (para probar y para agarrarlo)."""
        for i, (tipo, prop, h) in enumerate(self.rows):
            if tipo == "prop" and prop.path == path:
                return QPointF(self.x_for(t), self.row_y(i) + h / 2)
        return None

    # --- dibujo ------------------------------------------------------------------

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.TARJETA))
        if self.clip is None:
            return
        a, b = self._span()
        fuente = QFont("monospace")
        fuente.setPixelSize(10)
        p.setFont(fuente)
        # regla
        dur = self.clip.duration
        paso = next((s for s in (0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 300) if dur / s <= 8), 600)
        p.setPen(QColor(theme.MUY_TENUE))
        t = 0.0
        while t <= dur + 1e-6:
            x = self.x_for(t)
            p.drawLine(QPointF(x, RULER_H - 6), QPointF(x, RULER_H - 1))
            p.drawText(QRectF(x + 3, 0, 48, RULER_H - 4), Qt.AlignLeft | Qt.AlignVCenter,
                       f"{t:g}s")
            t += paso
        # riel del clip
        for i, (tipo, prop, h) in enumerate(self.rows):
            y = self.row_y(i)
            if tipo == "grupo":
                p.fillRect(QRectF(0, y, self.width(), h), QColor(255, 255, 255, 10))
            else:
                p.setPen(QPen(QColor(theme.BORDE), 1))
                p.drawLine(QPointF(a, y + h - 0.5), QPointF(b, y + h - 0.5))
        # rombos
        for i, (tipo, prop, h) in enumerate(self.rows):
            if tipo != "prop":
                continue
            cy = self.row_y(i) + h / 2
            for k in animate.keys_for(self.clip, prop.path):
                activo = (self._drag is not None and self._drag["path"] == prop.path
                          and abs(self._drag["t"] - kf.time_of(k)) < 1e-3)
                self._diamond(p, self.x_for(kf.time_of(k)), cy, activo,
                              fuera=self._outside(kf.time_of(k)))
        # el resumen en la fila de cada grupo: un rombo apagado por cada instante
        # con keyframe de alguna de sus propiedades, aunque el grupo esté plegado.
        for i, (tipo, props, h) in enumerate(self.rows):
            if tipo != "grupo":
                continue
            tiempos = set()
            for prop in props or ():
                tiempos.update(round(kf.time_of(k), 4)
                               for k in animate.keys_for(self.clip, prop.path))
            for t in tiempos:
                self._diamond(p, self.x_for(t), self.row_y(i) + h / 2, False, apagado=True,
                              fuera=self._outside(t))
        # playhead propio
        x = self.x_for(self.local)
        p.setPen(QPen(QColor(theme.PLAYHEAD), 1.2))
        p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        cabeza = QPainterPath()
        cabeza.moveTo(x - 5, 0)
        cabeza.lineTo(x + 5, 0)
        cabeza.lineTo(x, 8)
        cabeza.closeSubpath()
        p.fillPath(cabeza, QColor(theme.PLAYHEAD))

    @staticmethod
    def _diamond(p: QPainter, x: float, y: float, activo: bool, apagado: bool = False,
                 fuera: bool = False) -> None:
        r = 5.0 if not apagado else 3.5
        rombo = QPainterPath()
        rombo.moveTo(x, y - r)
        rombo.lineTo(x + r, y)
        rombo.lineTo(x, y + r)
        rombo.lineTo(x - r, y)
        rombo.closeSubpath()
        color = QColor("#ffffff") if activo else QColor("#e8c15a")
        if apagado:
            color.setAlpha(110)
        if fuera:
            # Un keyframe que cae fuera del clip (se recortó): hueco y en el borde.
            # Sigue influyendo en la curva, así que se ve pero no como los demás.
            p.setPen(QPen(color, 1.4))
            p.setBrush(Qt.NoBrush)
        else:
            p.setPen(QPen(QColor(20, 20, 24), 1))
            p.setBrush(color)
        p.drawPath(rombo)

    # --- ratón -------------------------------------------------------------------

    def _hit(self, pos) -> tuple[str, float] | None:
        for i, (tipo, prop, h) in enumerate(self.rows):
            if tipo != "prop":
                continue
            y = self.row_y(i)
            if not (y <= pos.y() <= y + h):
                continue
            for k in animate.keys_for(self.clip, prop.path):
                if abs(self.x_for(kf.time_of(k)) - pos.x()) <= KEY_GRAB:
                    return prop.path, kf.time_of(k)
        return None

    def mousePressEvent(self, event) -> None:
        if self.clip is None or event.button() != Qt.LeftButton:
            return
        pos = event.position()
        golpe = self._hit(pos) if pos.y() >= RULER_H and not self.locked else None
        if golpe is not None:
            path, t = golpe
            puntos = animate.keys_for(self.clip, path)
            self._drag = {"path": path, "t": t, "moved": False,
                          "valor": next(kf.value_of(k) for k in puntos
                                        if abs(kf.time_of(k) - t) < 1e-3)}
            return
        self._scrub = True
        self.scrubbed.emit(self.time_for(pos.x()))

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None:
            self.drag_key_to(self._drag["path"], self._drag["t"], self.time_for(event.position().x()))
            return
        if self._scrub:
            self.scrubbed.emit(self.time_for(event.position().x()))
            return
        golpe = self._hit(event.position()) if event.position().y() >= RULER_H else None
        self.setCursor(Qt.SizeHorCursor if golpe else Qt.ArrowCursor)

    def mouseReleaseEvent(self, _event) -> None:
        self._scrub = False
        if self._drag is not None:
            moved = self._drag["moved"]
            self._drag = None
            self.update()
            if moved:
                self.released.emit("Mover keyframe")

    def drag_key_to(self, path: str, t_old: float, t_new: float) -> float:
        """Mueve un rombo sin pasar de sus vecinos. Lo usa el ratón y las pruebas."""
        if self.locked:
            return t_old
        puntos = animate.keys_for(self.clip, path)
        tiempos = [kf.time_of(k) for k in puntos]
        i = next((n for n, t in enumerate(tiempos) if abs(t - t_old) < 1e-3), None)
        if i is None:
            return t_old
        bajo = tiempos[i - 1] + 0.01 if i > 0 else 0.0
        alto = tiempos[i + 1] - 0.01 if i + 1 < len(tiempos) else self.clip.duration
        nuevo = round(max(bajo, min(alto, t_new)), 4)
        animate.set_keys_for(self.clip, path, kf.move_key(
            puntos, tiempos[i], nuevo, kf.value_of(puntos[i]), 1e-3))
        if self._drag is not None:
            self._drag["t"] = nuevo
            self._drag["moved"] = self._drag["moved"] or abs(nuevo - t_old) > 1e-6
        self.update()
        self.edited.emit()
        return nuevo


class EffectControlsDock(QDockWidget):
    """El panel «Controles de efectos»."""

    changed = Signal()               # a medio cambio: refrescar el preview
    committed = Signal(str)          # un cambio terminado: va al historial
    seek_requested = Signal(float)   # llevar el playhead de la secuencia (segundos)

    def __init__(self) -> None:
        super().__init__("Controles de efectos")
        self.setObjectName("controles_de_efectos")
        self.clip = None
        self.local = 0.0
        self.audio = False
        self.fps = 30.0
        self._loading = False
        self._stale = False
        self.locked = False                  # clip en una pista bloqueada: solo lectura
        self._params_cache: tuple | None = None    # (clip, params_for): lo caro, por clip
        self._signature = None
        self._collapsed: dict[str, bool] = {
            "color": True, "mascara": True, "croma": True, "perspectiva": True}
        self._rows: dict[str, PropRow] = {}
        self._headers: dict[str, GroupHeader] = {}
        self._groups: list[tuple[str, str, list[Prop]]] = []
        self._scrub_base: dict[str, float] = {}

        self._lock_note = QLabel("🔒 Pista bloqueada")
        self._lock_note.setStyleSheet(f"color:{theme.MUY_TENUE}; font-size:11px;")
        self._lock_note.setAlignment(Qt.AlignRight)
        self._lock_note.hide()
        self._hint = QLabel("Elige un clip en la línea de tiempo.")
        self._hint.setAlignment(Qt.AlignCenter)
        self._hint.setStyleSheet(f"color:{theme.MUY_TENUE};")

        self._left = QWidget()
        self._left_lay = QVBoxLayout(self._left)
        self._left_lay.setContentsMargins(0, RULER_H, 0, 0)
        self._left_lay.setSpacing(0)
        self._left.setFixedWidth(LEFT_W)
        self.mini = MiniTimeline()
        self.mini.edited.connect(self._mini_edited)
        self.mini.released.connect(self.committed.emit)
        self.mini.scrubbed.connect(self._mini_scrubbed)

        cuerpo = QWidget()
        fila = QHBoxLayout(cuerpo)
        fila.setContentsMargins(0, 0, 0, 0)
        fila.setSpacing(0)
        fila.addWidget(self._left, 0, Qt.AlignTop)
        fila.addWidget(self.mini, 1, Qt.AlignTop)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.NoFrame)
        self._scroll.setWidget(cuerpo)
        self._scroll.setMinimumHeight(210)       # que el dock no quede en una rendija

        raiz = QWidget()
        raiz.setStyleSheet(PANEL_STYLE)
        lay = QVBoxLayout(raiz)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(self._hint)
        lay.addWidget(self._lock_note)
        lay.addWidget(self._scroll, 1)
        self.setWidget(raiz)
        self._scroll.hide()

    # --- el clip -----------------------------------------------------------------

    def set_target(self, clip, local: float, audio: bool = False, fps: float = 30.0,
                   locked: bool = False) -> None:
        self._args = (clip, local, audio, fps, locked)
        if not self.isVisible():
            self._stale = True          # se arma al mostrarse: no se gasta en un panel cerrado
            return
        self._apply_target(*self._args)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._stale:
            self._stale = False
            self._apply_target(*self._args)

    def _apply_target(self, clip, local, audio, fps, locked=False) -> None:
        self.clip, self.local, self.audio, self.fps = clip, local, audio, max(1.0, fps)
        self.locked = bool(locked)
        if clip is None or not hasattr(clip, "transform"):
            self.clip = None
            self._signature = None
            self._params_cache = None
            self._lock_note.hide()
            self._clear()
            self._scroll.hide()
            self._hint.show()
            return
        # `params_for` recorre ~70 parámetros: se guarda por clip (y se guarda el
        # propio clip, no su id, para que un id reusado no engañe).
        if self._params_cache is None or self._params_cache[0] is not clip:
            self._params_cache = (clip, animate.params_for(clip))
        grupos = groups_for(clip, audio, self._params_cache[1])
        firma = (id(clip), audio, tuple((g, tuple(p.path for p in ps)) for g, _, ps in grupos))
        if firma != self._signature:
            self._signature = firma
            self._groups = grupos
            self._build()
        self._hint.hide()
        self._lock_note.setVisible(self.locked)
        self._scroll.show()
        self.refresh()

    @property
    def tolerance(self) -> float:
        return 0.5 / self.fps

    def _clear(self) -> None:
        while self._left_lay.count():
            item = self._left_lay.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._rows.clear()
        self._headers.clear()
        self.mini.set_data(None, 0.0, [])

    def _build(self) -> None:
        self._clear()
        for gid, titulo, props in self._groups:
            cab = GroupHeader(self, gid, titulo, reset=gid != "tiempo")
            self._headers[gid] = cab
            self._left_lay.addWidget(cab)
            for prop in props:
                fila = PropRow(self, prop)
                self._rows[prop.path] = fila
                self._left_lay.addWidget(fila)
        self._left_lay.addStretch(1)
        for gid in self._headers:
            self.set_collapsed(gid, self.is_collapsed(gid), rebuild=False)

    # --- plegar --------------------------------------------------------------------

    def is_collapsed(self, gid: str) -> bool:
        return self._collapsed.get(gid, False)

    def set_collapsed(self, gid: str, plegado: bool, rebuild: bool = True) -> None:
        self._collapsed[gid] = plegado
        for g, _, props in self._groups:
            if g == gid:
                for prop in props:
                    self._rows[prop.path].setVisible(not plegado)
        if gid in self._headers:
            self._headers[gid].set_open(not plegado)
        if rebuild:
            self.refresh()

    # --- refrescar -----------------------------------------------------------------

    def refresh(self) -> None:
        """Pone en la interfaz lo que dice el clip, sin disparar cambios.

        Solo toca lo que cambió: escribir un spin que ya tiene ese valor, o el
        que el usuario está tecleando, estorbaba y costaba cada cuadro.
        """
        clip = self.clip
        if clip is None:
            return
        self._loading = True
        try:
            self.mini.locked = self.locked
            filas = []
            for gid, _, props in self._groups:
                filas.append(("grupo", props, HEAD_H))     # plegado o no, resume sus rombos
                self._headers[gid].reset.setEnabled(not self.locked)
                if self.is_collapsed(gid):
                    continue
                for prop in props:
                    fila = self._rows[prop.path]
                    fila.setEnabled(not self.locked)
                    self._refresh_row(fila, prop)
                    filas.append(("prop", prop, ROW_H))
            self.mini.set_data(clip, self.local, filas)
        finally:
            self._loading = False

    def _refresh_row(self, fila: PropRow, prop: Prop) -> None:
        clip = self.clip
        animada = prop.animatable and prop.kind != "blend" and (
            animate.is_animated(clip, prop.path) or prop.kind == "tiempo")
        if fila.stopwatch.isChecked() != bool(animada):
            fila.stopwatch.setChecked(bool(animada))
        hay = animada and key_here(clip, prop, self.local, self.tolerance) is not None
        fila.set_here(bool(hay))
        if prop.kind == "blend":
            actual = clip.blend if clip.blend in BLENDS else NORMAL
            if fila.combo.currentText() != actual:
                fila.combo.blockSignals(True)
                fila.combo.setCurrentText(actual)
                fila.combo.blockSignals(False)
        elif prop.kind == "tiempo":
            fila.readout.setText(f"{animate.value_at(clip, prop.path, self.local):.2f} s")
        else:
            if fila.spin.hasFocus() or fila.spin.lineEdit().hasFocus():
                return                  # el usuario está escribiendo ahí
            nuevo = round(prop.to_ui(read_raw(clip, prop, self.local)), prop.decimals)
            if abs(fila.spin.value() - nuevo) > 0.5 * 10 ** -prop.decimals:
                fila.spin.blockSignals(True)
                fila.spin.setValue(nuevo)
                fila.spin.blockSignals(False)

    def value_of(self, path: str) -> float:
        """El valor que muestra una propiedad, en las unidades de la pantalla."""
        prop = self._prop(path)
        return prop.to_ui(read_raw(self.clip, prop, self.local))

    def _prop(self, path: str) -> Prop:
        for _, _, props in self._groups:
            for p in props:
                if p.path == path:
                    return p
        raise KeyError(path)

    # --- editar --------------------------------------------------------------------

    def edit(self, path: str, ui_value: float, commit: bool = True) -> None:
        """Pone un valor (en unidades de pantalla). Animada, es un keyframe aquí."""
        prop = self._prop(path)
        if self.locked:
            self.refresh()
            return
        write_raw(self.clip, prop, prop.from_ui(ui_value), self.local, locked=self.locked)
        self.refresh()
        if commit:
            self.committed.emit(prop.label)
        else:
            self.changed.emit()

    def _spin_changed(self, prop: Prop, valor: float) -> None:
        if not self._loading and self.clip is not None:
            self.edit(prop.path, valor)

    def _blend_changed(self, texto: str) -> None:
        if self._loading or self.clip is None:
            return
        if self.locked:
            self.refresh()
            return
        self.clip.blend = texto
        self.committed.emit("Modo de fusión")

    def _scrub_started(self, prop: Prop) -> None:
        if self.locked:
            return
        self._scrub_base[prop.path] = self._rows[prop.path].spin.value()

    def _scrub_dragged(self, prop: Prop, dx: float) -> None:
        if self.locked or prop.path not in self._scrub_base:
            return
        paso = max(0.01, (prop.hi - prop.lo) / 400.0)
        v = max(prop.lo, min(prop.hi, self._scrub_base[prop.path] + dx * paso))
        self.edit(prop.path, round(v, prop.decimals), commit=False)

    def _scrub_finished(self, prop: Prop) -> None:
        if self.locked:
            return
        self.committed.emit(prop.label)

    # --- cronómetro y flechas --------------------------------------------------------

    def ask_clear(self, label: str) -> bool:
        """¿Se borran los keyframes al apagar el cronómetro? Las pruebas lo reemplazan."""
        r = QMessageBox.question(
            self, "Apagar el cronómetro",
            f"Se borrarán todos los keyframes de «{label}». ¿Continuar?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return r == QMessageBox.Yes

    def _stopwatch_clicked(self, prop: Prop, encendido: bool) -> None:
        self.set_stopwatch(prop.path, encendido)

    def set_stopwatch(self, path: str, on: bool) -> bool:
        """Prende o apaga el cronómetro. Devuelve si cambió algo."""
        prop = self._prop(path)
        clip = self.clip
        if self.locked:
            self.refresh()
            return False
        animada = animate.is_animated(clip, path)
        if on and not animada:
            animate.add_key(clip, path, round(self.local, 4), read_raw(clip, prop, self.local))
            self.refresh()
            self.committed.emit(f"Cronómetro de {prop.label}")
            return True
        if not on and animada:
            if not self.ask_clear(prop.label):
                self.refresh()               # vuelve a marcar el cronómetro
                return False
            actual = read_raw(clip, prop, self.local)
            animate.set_keys_for(clip, path, [])
            animate.set_base(clip, path, actual)   # se queda como se veía en el playhead
            self.refresh()
            self.committed.emit(f"Quitar animación de {prop.label}")
            return True
        self.refresh()
        return False

    def step_key(self, path: str, direccion: int) -> float | None:
        """Lleva el playhead al keyframe anterior (-1) o siguiente (+1)."""
        tiempos = sorted(kf.time_of(k) for k in animate.keys_for(self.clip, path))
        tol = self.tolerance
        if direccion < 0:
            candidatos = [t for t in tiempos if t < self.local - tol]
            destino = candidatos[-1] if candidatos else None
        else:
            candidatos = [t for t in tiempos if t > self.local + tol]
            destino = candidatos[0] if candidatos else None
        if destino is None:
            return None
        self.seek_requested.emit(self.clip.start + destino)
        return destino

    def toggle_key_here(self, path: str) -> None:
        """◆: quita el keyframe del playhead, o pone uno (y anima la propiedad)."""
        prop = self._prop(path)
        clip = self.clip
        if self.locked:
            return
        if key_here(clip, prop, self.local, self.tolerance) is not None:
            animate.remove_key(clip, path, self.local, self.tolerance)
            self.refresh()
            self.committed.emit(f"Quitar keyframe de {prop.label}")
        else:
            animate.add_key(clip, path, round(self.local, 4), read_raw(clip, prop, self.local))
            self.refresh()
            self.committed.emit(f"Keyframe de {prop.label}")

    # --- restablecer ---------------------------------------------------------------

    def reset_group(self, gid: str) -> None:
        if self.locked:
            return
        for g, titulo, props in self._groups:
            if g == gid:
                restore(self.clip, props)
                self.refresh()
                self.committed.emit(f"Restablecer {titulo.lower()}")
                return

    # --- la mini línea de tiempo ------------------------------------------------------

    def _mini_edited(self) -> None:
        self.refresh()
        self.changed.emit()

    def _mini_scrubbed(self, local: float) -> None:
        self.local = local
        self.mini.local = local
        self.mini.update()
        self.seek_requested.emit(self.clip.start + local)

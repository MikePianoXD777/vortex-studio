"""Las bandas de volumen y de opacidad dibujadas sobre los clips del timeline.

Como la «banda elástica» de Premiere: en los clips de audio una línea de
volumen (dB) y en los de video una de opacidad. En el clip seleccionado:

- arrastrar la línea arriba o abajo cambia el nivel de todo el clip (si ya
  tiene keyframes, los sube o baja todos por igual);
- Ctrl+clic sobre la línea pone un keyframe; Ctrl+clic sobre un punto lo quita;
- los puntos se arrastran en tiempo y en nivel.

No hay datos propios: usa los mismos keyframes que «Controles de efectos»
(`model/levels.py`). `TimelineWidget` solo hereda este mixin y hace cinco
llamadas, en `_draw_clip`, el clic, el movimiento, el soltar y el cursor.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QToolTip

from vortex_studio.model import animate
from vortex_studio.model import keyframes as kf
from vortex_studio.model import levels

_TOOL_SELECT = "seleccion"       # el mismo valor que TOOL_SELECT de `ui/timeline.py`
LINE_GRAB = 3.0                  # a cuántos pixeles de la línea se agarra
POINT_GRAB = 5.0
DECIDE_PX = 3.0                  # cuánto hay que mover para saber si es banda o clip
POINT_RADIUS = 3.0

LINE = QColor(255, 255, 255)
LINE_SHADOW = QColor(0, 0, 0, 110)
POINT_EDGE = QColor(20, 20, 24)

ETIQUETAS = {levels.VOLUME: "volumen", levels.OPACITY: "opacidad"}


def value_to_y(kind: str, value: float, rect: QRectF) -> float:
    """De un nivel a la altura dentro de la banda (arriba es más)."""
    if kind == levels.VOLUME:
        db = levels.gain_to_db(value)
        db = max(levels.DB_MIN, min(levels.DB_MAX, db))
        fraccion = (levels.DB_MAX - db) / (levels.DB_MAX - levels.DB_MIN)
    else:
        fraccion = 1.0 - max(0.0, min(1.0, value))
    return rect.top() + fraccion * rect.height()


def y_to_value(kind: str, y: float, rect: QRectF) -> float:
    fraccion = max(0.0, min(1.0, (y - rect.top()) / max(1.0, rect.height())))
    if kind == levels.VOLUME:
        return levels.db_to_gain(levels.DB_MAX - fraccion * (levels.DB_MAX - levels.DB_MIN))
    return 1.0 - fraccion


def describe(kind: str, value: float) -> str:
    if kind == levels.VOLUME:
        db = levels.gain_to_db(value)
        return "−∞ dB" if db < levels.DB_MIN else f"{db:+.1f} dB"
    return f"{value * 100:.0f} %"


class BandsMixin:
    """Las bandas del timeline. Necesita lo de `TimelineWidget`."""

    _band_drag: dict | None = None

    # --- geometría ------------------------------------------------------------

    def _band_clip_rect(self, index: int, clip) -> QRectF:
        return QRectF(self.x_for(clip.start), self._track_top(index) + 3,
                      clip.duration * self.pixels_per_second, self.height_of_clip())

    @staticmethod
    def height_of_clip() -> float:
        from vortex_studio.ui.timeline import TRACK_HEIGHT
        return TRACK_HEIGHT - 6

    @staticmethod
    def _band_area(rect: QRectF) -> QRectF:
        return rect.adjusted(0, 5, 0, -5)

    def _band_kind_of(self, index: int, clip) -> str | None:
        return levels.band_kind(clip, self.sequence.tracks[index].kind)

    def _band_active(self, index: int, clip) -> bool:
        """Solo el clip elegido, y suelto de la selección múltiple, se edita."""
        pista = self.sequence.tracks[index]
        return (self.tool == _TOOL_SELECT and clip is self.selected and not self.extra
                and not pista.locked and self._band_kind_of(index, clip) is not None)

    # --- dibujo ---------------------------------------------------------------

    def _draw_band(self, painter: QPainter, clip, rect: QRectF, track_kind: str) -> None:
        kind = levels.band_kind(clip, track_kind)
        if kind is None or rect.width() < 12:
            return
        elegido = clip is self.selected
        animada = levels.is_animated(clip, kind)
        # En audio la línea se ve siempre, que es donde se usa a diario. En
        # video, solo si el clip está elegido o ya hace algo: si no, ensuciaría
        # todos los clips con una raya arriba.
        if kind == levels.OPACITY and not (elegido or animada
                                           or levels.value_at(clip, kind, 0.0) < 0.999):
            return
        area = self._band_area(rect)
        izq = max(rect.left(), float(self._band_left_edge()))
        der = min(rect.right(), float(self.width()))
        if der <= izq:
            return

        painter.save()
        painter.setClipRect(rect)
        painter.setRenderHint(QPainter.Antialiasing, True)
        trazo = QPainterPath()
        if animada:
            # Todo el ancho de una vez, en NumPy: una evaluación por cada 3 px
            # en Python se notaba al repintar con varios clips animados.
            xs = np.unique(np.append(np.arange(izq, der, 3.0), der))
            valores = kf.evaluate_many(
                levels.keys(clip, kind), (xs - rect.left()) / self.pixels_per_second,
                animate._default_interp(clip, levels.path_of(kind)))
            ys = area.top() + levels.values_to_fraction(kind, valores) * area.height()
            trazo.addPolygon(QPolygonF([QPointF(float(x), float(y)) for x, y in zip(xs, ys)]))
        else:
            y = value_to_y(kind, levels.value_at(clip, kind, 0.0), area)
            trazo.moveTo(izq, y)
            trazo.lineTo(der, y)

        claro = QColor(LINE)
        claro.setAlpha(235 if elegido else 120)
        painter.setPen(QPen(LINE_SHADOW, 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(trazo)
        painter.setPen(QPen(claro, 1.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(trazo)

        if animada:
            for k in levels.keys(clip, kind):
                x = rect.left() + kf.time_of(k) * self.pixels_per_second
                if x < izq - 4 or x > der + 4:
                    continue
                y = value_to_y(kind, kf.value_of(k), area)
                activo = (self._band_drag is not None and self._band_drag["clip"] is clip
                          and self._band_drag.get("t") is not None
                          and abs(self._band_drag["t"] - kf.time_of(k)) < 1e-3)
                painter.setPen(QPen(POINT_EDGE, 1.0))
                painter.setBrush(QColor("#e8c15a") if activo else LINE)
                radio = POINT_RADIUS + (1.0 if activo else 0.0)
                painter.drawEllipse(QPointF(x, y), radio, radio)
        painter.restore()

    def _band_left_edge(self) -> float:
        from vortex_studio.ui.timeline import HEADER_WIDTH
        return HEADER_WIDTH

    # --- ratón ------------------------------------------------------------------

    def _band_hit(self, index: int, clip, pos) -> tuple[str, float | None]:
        """Qué hay bajo el ratón: («punto», su tiempo), («linea», None) o («», None)."""
        kind = self._band_kind_of(index, clip)
        rect = self._band_clip_rect(index, clip)
        area = self._band_area(rect)
        for k in levels.keys(clip, kind):
            x = rect.left() + kf.time_of(k) * self.pixels_per_second
            y = value_to_y(kind, kf.value_of(k), area)
            if abs(pos.x() - x) <= POINT_GRAB and abs(pos.y() - y) <= POINT_GRAB:
                return "punto", kf.time_of(k)
        local = (pos.x() - rect.left()) / self.pixels_per_second
        y = value_to_y(kind, levels.value_at(clip, kind, local), area)
        if abs(pos.y() - y) <= LINE_GRAB:
            return "linea", None
        return "", None

    def _band_press(self, index: int, clip, zone: str, pos, event) -> bool:
        """Intenta agarrar la banda. Si no la agarra, el clic sigue su camino normal."""
        if zone != "cuerpo" or not self._band_active(index, clip):
            return False
        # Solo se agarra lo que el cursor ya mostraba como banda (flechas de
        # arriba y abajo): así se ve antes del clic y no se le roba el clip a nadie.
        if not self._band_cursor(pos):
            return False
        golpe, t = self._band_hit(index, clip, pos)
        if not golpe:
            return False
        kind = self._band_kind_of(index, clip)
        rect = self._band_clip_rect(index, clip)
        area = self._band_area(rect)
        etiqueta = ETIQUETAS[kind]
        ctrl = bool(event.modifiers() & Qt.ControlModifier)
        base = {"clip": clip, "kind": kind, "area": area, "rect": rect,
                "moved": False, "t": None, "label": ""}

        if golpe == "punto" and ctrl:
            from vortex_studio.model import animate
            animate.remove_key(clip, levels.path_of(kind), t, 1e-3)
            self.edit_finished.emit(f"Quitar keyframe de {etiqueta}")
            self.live_edit.emit()
            self.update()
            return True
        if golpe == "punto":
            self._band_drag = {**base, "mode": "punto", "t": t,
                               "label": f"Mover keyframe de {etiqueta}"}
            return True
        if ctrl:
            local = self.sequence.snap_to_frame(self.time_for(pos.x()) ) - clip.start
            local = max(0.0, min(clip.duration, local))
            levels.add_key(clip, kind, local)
            self._band_drag = {**base, "mode": "punto", "t": round(local, 4),
                               "label": f"Keyframe de {etiqueta}", "moved": True}
            self.live_edit.emit()
            self.update()
            return True
        # Cambiar el nivel de toda la línea solo arranca con un movimiento
        # vertical claro: si el primer movimiento es hacia los lados, el clic
        # era para arrastrar el clip, y esa pulsación sigue su camino normal.
        if levels.is_animated(clip, kind):
            self._band_drag = {**base, "mode": "todo", "y0": pos.y(),
                               "originales": [list(k) for k in levels.keys(clip, kind)],
                               "label": f"Nivel de {etiqueta}"}
        else:
            self._band_drag = {**base, "mode": "nivel", "label": f"Nivel de {etiqueta}"}
        self._band_drag["pending"] = (pos.x(), pos.y())
        return False

    def _band_move(self, pos) -> bool:
        d = self._band_drag
        if d is None:
            return False
        if d.get("pending") is not None:
            x0, y0 = d["pending"]
            dx, dy = abs(pos.x() - x0), abs(pos.y() - y0)
            if max(dx, dy) < DECIDE_PX:
                return True             # todavía no se sabe: ni banda ni clip
            if dx > dy:
                self._band_drag = None  # era arrastrar el clip
                return False
            d["pending"] = None
            self._drag = None           # se cancela el arrastre del clip
        clip, kind, area = d["clip"], d["kind"], d["area"]
        valor = y_to_value(kind, pos.y(), area)
        d["moved"] = True
        if d["mode"] == "nivel":
            levels.set_level(clip, kind, valor)
        elif d["mode"] == "todo":
            inicial = y_to_value(kind, d["y0"], area)
            if kind == levels.VOLUME:
                delta = (levels.gain_to_db(valor) if valor > 0 else levels.DB_MIN) \
                    - (levels.gain_to_db(inicial) if inicial > 0 else levels.DB_MIN)
            else:
                delta = valor - inicial
            levels.offset_all(clip, kind, d["originales"], delta)
        else:
            local = self.sequence.snap_to_frame(self.time_for(pos.x())) - clip.start
            d["t"] = levels.move_key(clip, kind, d["t"], local, valor)
        QToolTip.showText(self.mapToGlobal(pos.toPoint()), describe(kind, valor), self)
        self.live_edit.emit()
        self.update()
        return True

    def _band_release(self) -> bool:
        d = self._band_drag
        if d is None:
            return False
        self._band_drag = None
        if d.get("pending") is not None:
            return False                # fue un clic: lo resuelve el soltar normal
        if d["moved"]:
            self.edit_finished.emit(d["label"])
        self.update()
        return True

    def _band_cursor(self, pos) -> bool:
        """El cursor de «arriba y abajo» sobre la línea; de cuatro flechas sobre un punto."""
        from vortex_studio.ui.timeline import HEADER_WIDTH
        if self.tool != _TOOL_SELECT or pos.x() < HEADER_WIDTH:
            return False
        index = self._track_index_at(pos.y())
        clip = self.selected
        if index is None or clip is None or clip not in self.sequence.tracks[index].clips:
            return False
        if not self._band_active(index, clip):
            return False
        rect = self._band_clip_rect(index, clip)
        if not (rect.left() + 7 < pos.x() < rect.right() - 7):
            return False
        golpe, _ = self._band_hit(index, clip, pos)
        if not golpe:
            return False
        self.setCursor(Qt.SizeAllCursor if golpe == "punto" else Qt.SizeVerCursor)
        return True

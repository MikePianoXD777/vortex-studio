"""La línea de tiempo de capas, como la de After Effects.

Una fila por capa (la de arriba es la que queda encima) con su barra de
entrada y salida; al desplegarla, una fila por propiedad con su **cronómetro**,
su valor (se arrastra de lado para cambiarlo, o doble clic para escribirlo) y
sus keyframes, que se arrastran en el tiempo.

Todo se dibuja a mano en un solo widget: son cientos de marcas pequeñas que
cambian juntas al mover el playhead, y con widgets sueltos se nota el parpadeo.
Las operaciones (mover una barra, recortarla, mover keyframes) son métodos
aparte del mouse para poder probarlas.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QColorDialog, QInputDialog, QMenu, QWidget

from vortex_studio.design import model as dm
from vortex_studio.design import presets
from vortex_studio.model import keyframes as kf
from vortex_studio.photo.document import KIND_ADJUST, KIND_IMAGE, KIND_SHAPE, KIND_TEXT
from vortex_studio.ui import theme
from vortex_studio.ui.design.session import DesignSession

ROW = 28
RULER = 30
LEFT = 348
EDGE = 7                     # px de la orilla de una barra que recortan
KEY = 5.5                    # medio ancho del rombo

# Un tono por tipo de capa, apagado para no competir con el lienzo.
KIND_COLORS = {KIND_TEXT: "#8f83ff", KIND_SHAPE: "#4fb9a6", KIND_IMAGE: "#d9975a",
               KIND_ADJUST: "#9d9da6"}
KIND_MARK = {KIND_TEXT: "T", KIND_SHAPE: "◆", KIND_IMAGE: "▣", KIND_ADJUST: "◐"}


def _mono(px: int) -> QFont:
    f = QFont()
    f.setFamilies(theme.MONO_FAMILIAS)
    f.setPixelSize(px)
    return f


def format_value(prop: dm.Prop, valores) -> str:
    if prop.kind == "color":
        return dm.to_hex(*valores).upper()
    if prop.kind == "xy":
        return f"{valores[0]:.1f}, {valores[1]:.1f}"
    return f"{valores[0]:.{prop.decimals}f}{(' ' + prop.unit) if prop.unit in ('px',) else prop.unit}"


class CompTimeline(QWidget):
    curve_requested = Signal(str, str)        # id de capa, id de propiedad

    def __init__(self, session: DesignSession) -> None:
        super().__init__()
        self.s = session
        self.expanded: set[str] = set()
        self.show_all: set[str] = set()          # capas con «Todas las propiedades»
        self.selected_keys: set[tuple[str, str, float]] = set()   # (capa, propiedad, tiempo local)
        self.pps = 120.0
        self.scroll_t = 0.0
        self.scroll_y = 0
        self._fit = True
        self._drag: dict | None = None
        self._hover: tuple | None = None
        self.setMinimumHeight(150)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)
        session.structure_changed.connect(self._changed)
        session.time_changed.connect(lambda _t: self.update())
        session.selection_changed.connect(self.update)
        session.document_replaced.connect(self._replaced)
        session.live.connect(self.update)

    # --- filas -------------------------------------------------------------

    def rows(self) -> list[tuple]:
        """("layer", capa) o ("prop", capa, propiedad), de arriba hacia abajo."""
        filas = []
        for cl in reversed(self.s.comp.layers):
            filas.append(("layer", cl))
            if cl.id in self.expanded:
                for prop in dm.props_for(cl, cl.id in self.show_all):
                    filas.append(("prop", cl, prop))
        return filas

    def content_height(self) -> int:
        return RULER + len(self.rows()) * ROW + 8

    def row_top(self, index: int) -> float:
        return RULER + index * ROW - self.scroll_y

    def row_at(self, y: float) -> int | None:
        if y < RULER:
            return None
        i = int((y - RULER + self.scroll_y) // ROW)
        return i if 0 <= i < len(self.rows()) else None

    def row_of(self, cl, prop_id: str | None = None) -> int | None:
        for i, fila in enumerate(self.rows()):
            if fila[1] is cl and ((prop_id is None and fila[0] == "layer")
                                  or (fila[0] == "prop" and fila[2].id == prop_id)):
                return i
        return None

    def expand(self, layer_id: str, on: bool = True) -> None:
        (self.expanded.add if on else self.expanded.discard)(layer_id)
        self.update()

    # --- tiempo ↔ pantalla ----------------------------------------------------

    def x_for(self, t: float) -> float:
        return LEFT + 10 + (t - self.scroll_t) * self.pps

    def time_for(self, x: float) -> float:
        return (x - LEFT - 10) / self.pps + self.scroll_t

    def fit(self) -> None:
        self._fit = True
        ancho = max(60.0, self.width() - LEFT - 28)
        self.pps = ancho / max(0.1, self.s.comp.duration)
        self.scroll_t = 0.0
        self.update()

    def zoom(self, factor: float, anchor_x: float | None = None) -> None:
        self._fit = False
        ax = anchor_x if anchor_x is not None else self.x_for(self.s.time)
        t = self.time_for(ax)
        minimo = max(8.0, (self.width() - LEFT - 28) / max(0.1, self.s.comp.duration))
        self.pps = min(2400.0, max(minimo, self.pps * factor))
        self.scroll_t = max(0.0, t - (ax - LEFT - 10) / self.pps)
        self.update()

    def resizeEvent(self, e) -> None:
        if self._fit:
            self.fit()
        super().resizeEvent(e)

    def _changed(self) -> None:
        vivos = {c.id for c in self.s.comp.layers}
        self.expanded &= vivos
        self.selected_keys = {k for k in self.selected_keys if k[0] in vivos}
        if self._fit:
            self.fit()
        self.update()

    def _replaced(self) -> None:
        self.expanded.clear()
        self.selected_keys.clear()
        self.scroll_y = 0
        self.fit()

    # --- operaciones (sin mouse) -----------------------------------------------

    def move_layer(self, cl, delta: float, commit: bool = True) -> None:
        comp = self.s.comp
        delta = comp.snap(delta)
        delta = max(delta, -cl.out + comp.frame)          # que no se pierda por la izquierda

        def mover():
            cl.inp, cl.out, cl.offset = cl.inp + delta, cl.out + delta, cl.offset + delta
        self.s.change("Mover capa en el tiempo", mover, commit=commit)

    def trim_layer(self, cl, inp: float | None = None, out: float | None = None,
                   commit: bool = True) -> None:
        comp = self.s.comp

        def recortar():
            if inp is not None:
                cl.inp = min(comp.snap(inp), cl.out - comp.frame)
            if out is not None:
                cl.out = max(comp.snap(out), cl.inp + comp.frame)
        self.s.change("Recortar capa", recortar, commit=commit)

    def move_keys(self, keys, delta: float, commit: bool = True) -> set:
        """Mueve esos keyframes `delta` segundos. Devuelve dónde quedaron."""
        comp = self.s.comp
        delta = comp.snap(delta)
        nuevos = set()

        def mover():
            # De adelante hacia atrás (o al revés) para no pisarse entre ellos.
            for ident, prop_id, t in sorted(keys, key=lambda k: -k[2] if delta > 0 else k[2]):
                cl = comp.layer(ident)
                if cl is not None:
                    destino = round(t + delta, 4)
                    dm.move_key(cl, prop_id, t, destino)
                    nuevos.add((ident, prop_id, destino))
        self.s.change("Mover keyframes", mover, commit=commit)
        return nuevos

    def delete_selected_keys(self) -> bool:
        if not self.selected_keys:
            return False
        comp = self.s.comp

        def borrar():
            for ident, prop_id, t in self.selected_keys:
                cl = comp.layer(ident)
                if cl is not None:
                    dm.remove_key(cl, prop_id, t)
        self.s.change("Quitar keyframes", borrar)
        self.selected_keys.clear()
        return True

    def set_selected_interp(self, interp: str) -> None:
        comp = self.s.comp

        def poner():
            for ident, prop_id, t in self.selected_keys:
                cl = comp.layer(ident)
                if cl is not None:
                    dm.set_interp(cl, prop_id, t, interp)
        self.s.change(f"Interpolación {interp.lower()}", poner)

    # --- dibujo -------------------------------------------------------------------

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(theme.TARJETA))
        comp, s = self.s.comp, self.s
        filas = self.rows()

        # Zona de la composición (lo de fuera va más oscuro).
        x0, x1 = self.x_for(0.0), self.x_for(comp.duration)
        p.fillRect(QRectF(LEFT, RULER, w - LEFT, h - RULER), QColor(theme.FONDO))
        p.fillRect(QRectF(max(LEFT, x0), RULER, min(w, x1) - max(LEFT, x0), h - RULER),
                   QColor("#0e0e10"))

        p.setClipRect(QRectF(0, RULER, w, h - RULER))
        for i, fila in enumerate(filas):
            y = self.row_top(i)
            if y + ROW < RULER or y > h:
                continue
            cl = fila[1]
            elegida = cl.id in s.selection
            if fila[0] == "layer":
                self._paint_layer_row(p, i, cl, y, w, elegida)
            else:
                self._paint_prop_row(p, cl, fila[2], y, w)
            p.setPen(QPen(QColor(theme.BORDE), 1))
            p.drawLine(QPointF(0, y + ROW - 0.5), QPointF(w, y + ROW - 0.5))
        p.setClipping(False)

        if not filas:
            p.setPen(QColor(theme.MUY_TENUE))
            p.drawText(QRectF(LEFT, RULER, w - LEFT, h - RULER), Qt.AlignCenter,
                       "Agrega texto, formas o imágenes: cada una será una capa aquí.")

        self._paint_ruler(p, w)
        # Separador de las dos mitades.
        p.setPen(QPen(QColor(theme.BORDE_FUERTE), 1))
        p.drawLine(QPointF(LEFT - 0.5, 0), QPointF(LEFT - 0.5, h))

        # Playhead.
        px = self.x_for(s.time)
        if px >= LEFT:
            rojo = QColor(theme.PLAYHEAD)
            p.setPen(QPen(rojo, 1.4))
            p.drawLine(QPointF(px, RULER - 6), QPointF(px, h))
            p.setPen(Qt.NoPen)
            p.setBrush(rojo)
            cabeza = QPainterPath()
            cabeza.addRoundedRect(QRectF(px - 6, 6, 12, 14), 3, 3)
            cabeza.moveTo(px - 6, 18)
            cabeza.lineTo(px, 26)
            cabeza.lineTo(px + 6, 18)
            p.drawPath(cabeza)
        p.end()

    def _paint_ruler(self, p: QPainter, w: int) -> None:
        comp = self.s.comp
        p.fillRect(QRectF(0, 0, w, RULER), QColor(theme.TARJETA))
        p.setPen(QPen(QColor(theme.BORDE), 1))
        p.drawLine(QPointF(0, RULER - 0.5), QPointF(w, RULER - 0.5))
        p.setFont(_mono(10))
        p.setPen(QColor(theme.MUY_TENUE))
        n = len(comp.layers)
        p.drawText(QRectF(14, 0, LEFT - 28, RULER), Qt.AlignVCenter | Qt.AlignLeft,
                   f"{n} capa{'s' if n != 1 else ''}  ·  {comp.width}×{comp.height}  ·  "
                   f"{comp.fps:g} fps")
        p.setClipRect(QRectF(LEFT, 0, w - LEFT, RULER))
        paso = next((c for c in (0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60) if c * self.pps >= 64), 60)
        t = max(0.0, (self.scroll_t // paso) * paso)
        while self.x_for(t) < w:
            x = self.x_for(t)
            p.setPen(QPen(QColor(theme.BORDE_FUERTE), 1))
            p.drawLine(QPointF(x, RULER - 8), QPointF(x, RULER - 1))
            p.setPen(QColor(theme.TENUE))
            if paso >= 1:
                etiqueta = f"{int(t // 60)}:{int(t % 60):02d}"
            else:       # 0.25 necesita dos decimales; si no, «0.2» y «0.8» parecen mal puestos
                etiqueta = f"{int(t // 60)}:{t % 60:0{5 if paso == 0.25 else 4}.{2 if paso == 0.25 else 1}f}"
            p.drawText(QPointF(x + 4, RULER - 11), etiqueta)
            for k in range(1, 4):
                xm = self.x_for(t + paso * k / 4)
                p.setPen(QPen(QColor(theme.BORDE), 1))
                p.drawLine(QPointF(xm, RULER - 4), QPointF(xm, RULER - 1))
            t += paso
        p.setClipping(False)

    def _paint_layer_row(self, p, index: int, cl, y: float, w: int, elegida: bool) -> None:
        capa = cl.layer
        color = QColor(KIND_COLORS.get(cl.kind, theme.TENUE))
        if elegida:
            p.fillRect(QRectF(0, y, LEFT, ROW), QColor(theme.PILDORA))
            p.fillRect(QRectF(LEFT, y, w - LEFT, ROW), QColor(255, 255, 255, 8))
        cy = y + ROW / 2
        # Flecha para desplegar.
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.TENUE))
        if cl.id in self.expanded:
            p.drawPolygon(QPolygonF([QPointF(9, cy - 3), QPointF(17, cy - 3), QPointF(13, cy + 3)]))
        else:
            p.drawPolygon(QPolygonF([QPointF(11, cy - 4), QPointF(16, cy), QPointF(11, cy + 4)]))
        # Ojo y candado.
        ojo = QColor(theme.TEXTO if capa.visible else theme.APAGADO)
        p.setPen(QPen(ojo, 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(33, cy), 6, 4)
        p.setBrush(ojo)
        p.drawEllipse(QPointF(33, cy), 1.8, 1.8)
        if not capa.visible:
            p.drawLine(QPointF(27, cy + 5), QPointF(39, cy - 5))
        candado = QColor(theme.TEXTO if capa.locked else theme.APAGADO)
        p.setPen(QPen(candado, 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(50, cy - 7, 8, 9), 0, 180 * 16)
        p.setBrush(candado if capa.locked else Qt.NoBrush)
        p.drawRoundedRect(QRectF(48.5, cy - 2, 11, 8), 2, 2)
        # Ficha del tipo y nombre.
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(68, cy - 8, 16, 16), 4, 4)
        f = QFont()
        f.setPixelSize(10)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.SOBRE_ACENTO))
        p.drawText(QRectF(68, cy - 8, 16, 16), Qt.AlignCenter, KIND_MARK.get(cl.kind, "•"))
        f = QFont()
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(theme.TEXTO if capa.visible else theme.MUY_TENUE))
        derecha = LEFT - 12
        padre = self.s.comp.layer(cl.parent) if cl.parent else None
        if padre is not None:
            etiqueta = "↳ " + padre.name[:12]
            ancho = p.fontMetrics().horizontalAdvance(etiqueta) + 14
            caja = QRectF(derecha - ancho, cy - 9, ancho, 18)
            p.setPen(QPen(QColor(theme.BORDE_FUERTE), 1))
            p.setBrush(QColor(theme.CAMPO))
            p.drawRoundedRect(caja, 9, 9)
            p.setPen(QColor(theme.TENUE))
            f.setPixelSize(10)
            p.setFont(f)
            p.drawText(caja, Qt.AlignCenter, etiqueta)
            f.setPixelSize(12)
            p.setFont(f)
            derecha -= ancho + 8
            p.setPen(QColor(theme.TEXTO if capa.visible else theme.MUY_TENUE))
        nombre = p.fontMetrics().elidedText(cl.name, Qt.ElideRight, int(derecha - 94))
        p.drawText(QRectF(92, y, derecha - 92, ROW), Qt.AlignVCenter | Qt.AlignLeft, nombre)

        # La barra.
        xa, xb = self.x_for(cl.inp), self.x_for(cl.out)
        if xb < LEFT or xa > w:
            return
        p.save()
        p.setClipRect(QRectF(LEFT, y, w - LEFT, ROW))
        barra = QRectF(xa, y + 4, max(2.0, xb - xa), ROW - 8)
        fondo = QColor(color)
        fondo.setAlpha(210 if elegida else 150)
        p.setPen(QPen(QColor(theme.ACENTO), 1.2) if elegida else Qt.NoPen)
        p.setBrush(fondo)
        p.drawRoundedRect(barra, 5, 5)
        # Entrada y salida de un clic: una cuña más clara con su nombre.
        claro = QColor(255, 255, 255, 70)
        f = QFont()
        f.setPixelSize(9)
        p.setFont(f)
        p_in, p_out = cl.anim_in_time if cl.anim_in else 0.0, cl.anim_out_time if cl.anim_out else 0.0
        if cl.anim_in and p_in > 0:
            xe = min(xb, self.x_for(cl.inp + p_in))
            g = QLinearGradient(xa, 0, xe, 0)
            g.setColorAt(0.0, claro)
            g.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(QRectF(xa, y + 4, xe - xa, ROW - 8), 5, 5)
        if cl.anim_out and p_out > 0:
            xs = max(xa, self.x_for(cl.out - p_out))
            g = QLinearGradient(xs, 0, xb, 0)
            g.setColorAt(0.0, QColor(255, 255, 255, 0))
            g.setColorAt(1.0, claro)
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(QRectF(xs, y + 4, xb - xs, ROW - 8), 5, 5)
        if cl.anim_in and barra.width() > 90:
            p.setPen(QColor(theme.SOBRE_ACENTO))
            unidad = {"char": " · letras", "word": " · palabras", "line": " · renglones"}.get(
                cl.anim_unit if cl.kind == KIND_TEXT else "", "")
            p.drawText(barra.adjusted(8, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       p.fontMetrics().elidedText(cl.anim_in + unidad, Qt.ElideRight,
                                                  int(barra.width() - 16)))
        # Con la capa plegada, sus keyframes se asoman como puntos.
        if cl.id not in self.expanded:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACENTO))
            for t in dm.key_times(cl):
                xk = self.x_for(t + cl.offset)
                p.drawEllipse(QPointF(xk, y + ROW - 7), 1.8, 1.8)
        p.restore()

    def _paint_prop_row(self, p, cl, prop: dm.Prop, y: float, w: int) -> None:
        s = self.s
        local = cl.local(s.time)
        animada = dm.is_animated(cl, prop.id)
        cy = y + ROW / 2
        p.fillRect(QRectF(0, y, LEFT, ROW), QColor("#0d0d0f"))
        # Cronómetro.
        tono = QColor(theme.ACENTO if animada else theme.MUY_TENUE)
        p.setPen(QPen(tono, 1.4))
        p.setBrush(QColor(theme.ACENTO) if animada else Qt.NoBrush)
        p.drawEllipse(QPointF(38, cy + 1), 5.5, 5.5)
        p.drawLine(QPointF(38, cy - 7), QPointF(38, cy - 5))
        p.setPen(QPen(QColor(theme.SOBRE_ACENTO if animada else theme.MUY_TENUE), 1.3))
        p.drawLine(QPointF(38, cy + 1), QPointF(38, cy - 2.5))
        f = QFont()
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(theme.TEXTO if animada else theme.TENUE))
        p.drawText(QRectF(52, y, 150, ROW), Qt.AlignVCenter | Qt.AlignLeft, prop.label)
        # Valor.
        valores = dm.prop_value(cl, prop.id, local)
        caja = self.value_rect(y)
        p.setFont(_mono(11))
        sobre = self._hover == ("value", cl.id, prop.id)
        if prop.kind == "color":
            p.setPen(QPen(QColor(theme.BORDE_FUERTE), 1))
            p.setBrush(QColor(dm.to_hex(*valores[:3])))
            p.drawRoundedRect(QRectF(caja.right() - 86, cy - 7, 14, 14), 3, 3)
        p.setPen(QColor(theme.ACENTO if sobre else "#9fb4ff"))
        p.drawText(caja, Qt.AlignVCenter | Qt.AlignRight, format_value(prop, valores))
        # Navegación de keyframes: ◀ ◆ ▶
        if animada:
            en_key = dm.has_key(cl, prop.id, local)
            bx = LEFT - 44
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.TENUE))
            p.drawPolygon(QPolygonF([QPointF(bx - 4, cy), QPointF(bx + 2, cy - 4), QPointF(bx + 2, cy + 4)]))
            p.drawPolygon(QPolygonF([QPointF(bx + 34, cy), QPointF(bx + 28, cy - 4), QPointF(bx + 28, cy + 4)]))
            p.setBrush(QColor(theme.ACENTO) if en_key else Qt.NoBrush)
            p.setPen(QPen(QColor(theme.ACENTO if en_key else theme.TENUE), 1.3))
            p.drawPolygon(QPolygonF([QPointF(bx + 15, cy - 5), QPointF(bx + 20, cy), QPointF(bx + 15, cy + 5),
                                     QPointF(bx + 10, cy)]))
        # Keyframes.
        p.save()
        p.setClipRect(QRectF(LEFT, y, w - LEFT, ROW))
        tiempos = dm.key_times(cl, prop.id)
        if len(tiempos) > 1:
            p.setPen(QPen(QColor(theme.BORDE_FUERTE), 1))
            p.drawLine(QPointF(self.x_for(tiempos[0] + cl.offset), cy),
                       QPointF(self.x_for(tiempos[-1] + cl.offset), cy))
        for t in tiempos:
            x = self.x_for(t + cl.offset)
            elegido = (cl.id, prop.id, t) in self.selected_keys
            interp = dm.interp_at(cl, prop.id, t)
            p.setPen(QPen(QColor(theme.ACENTO if elegido else theme.FONDO), 1.2))
            p.setBrush(QColor(theme.ACENTO) if elegido else QColor(KIND_COLORS.get(cl.kind, theme.TENUE)))
            if interp == kf.HOLD:
                p.drawRect(QRectF(x - KEY + 1, cy - KEY + 1, KEY * 2 - 2, KEY * 2 - 2))
            elif interp == kf.LINEAR:
                p.drawPolygon(QPolygonF([QPointF(x, cy - KEY), QPointF(x + KEY, cy), QPointF(x, cy + KEY),
                                         QPointF(x - KEY, cy)]))
            else:
                # Suave y bezier: redondo, como el «easy ease» de After Effects.
                p.drawEllipse(QPointF(x, cy), KEY - 0.5, KEY - 0.5)
                if interp == kf.BEZIER:
                    p.setBrush(QColor(theme.FONDO))
                    p.setPen(Qt.NoPen)
                    p.drawEllipse(QPointF(x, cy), 1.6, 1.6)
        p.restore()

    @staticmethod
    def value_rect(y: float) -> QRectF:
        return QRectF(LEFT - 206, y, 150, ROW)

    # --- qué hay bajo el cursor -----------------------------------------------------

    def hit(self, x: float, y: float) -> tuple:
        """("ruler",) · ("twirl"|"eye"|"lock"|"name", capa) · ("bar"|"in"|"out", capa) ·
        ("stopwatch"|"value"|"prev"|"toggle"|"next", capa, prop) · ("key", capa, prop, t) ·
        ("row", capa[, prop]) · ("none",)"""
        if y < RULER:
            return ("ruler",) if x >= LEFT else ("none",)
        i = self.row_at(y)
        if i is None:
            return ("none",)
        fila = self.rows()[i]
        cl = fila[1]
        top = self.row_top(i)
        if fila[0] == "layer":
            if x < LEFT:
                if x < 24:
                    return ("twirl", cl)
                if x < 44:
                    return ("eye", cl)
                if x < 64:
                    return ("lock", cl)
                return ("name", cl)
            xa, xb = self.x_for(cl.inp), self.x_for(cl.out)
            if xa - 3 <= x <= xb + 3 and top + 3 <= y <= top + ROW - 3:
                if x <= xa + EDGE and xb - xa > 3 * EDGE:
                    return ("in", cl)
                if x >= xb - EDGE and xb - xa > 3 * EDGE:
                    return ("out", cl)
                return ("bar", cl)
            return ("row", cl)
        prop = fila[2]
        if x < LEFT:
            if 28 <= x < 50:
                return ("stopwatch", cl, prop)
            if self.value_rect(top).contains(x, y):
                return ("value", cl, prop)
            if dm.is_animated(cl, prop.id) and x >= LEFT - 54:
                bx = LEFT - 44
                return (("prev" if x < bx + 6 else "next" if x > bx + 24 else "toggle"), cl, prop)
            return ("row", cl, prop)
        for t in dm.key_times(cl, prop.id):
            if abs(self.x_for(t + cl.offset) - x) <= KEY + 2:
                return ("key", cl, prop, t)
        return ("row", cl, prop)

    # --- mouse -----------------------------------------------------------------------

    def mousePressEvent(self, e) -> None:
        x, y = e.position().x(), e.position().y()
        s = self.s
        h = self.hit(x, y)
        tipo = h[0]
        if e.button() == Qt.RightButton:
            self._menu(h, e.globalPosition().toPoint())
            return
        if e.button() != Qt.LeftButton:
            return
        if tipo == "ruler" or (tipo in ("row", "none") and x >= LEFT):
            s.pause()
            s.set_time(self.time_for(x))
            self._drag = {"tipo": "scrub"}
            if tipo != "ruler" and self.selected_keys:
                self.selected_keys.clear()
            return
        cl = h[1] if len(h) > 1 else None
        if tipo == "twirl":
            self.expand(cl.id, cl.id not in self.expanded)
        elif tipo == "eye":
            s.change("Mostrar capa" if not cl.layer.visible else "Ocultar capa",
                     lambda: setattr(cl.layer, "visible", not cl.layer.visible))
        elif tipo == "lock":
            s.change("Bloquear capa", lambda: setattr(cl.layer, "locked", not cl.layer.locked))
        elif tipo in ("name", "bar", "in", "out", "row") and cl is not None:
            if e.modifiers() & Qt.ControlModifier:
                s.toggle_selection(cl.id)
            elif cl.id not in s.selection:
                s.select([cl.id])
            if tipo in ("bar", "in", "out") and not cl.layer.locked:
                self._drag = {"tipo": tipo, "cl": cl, "x": x, "inp": cl.inp, "out": cl.out,
                              "offset": cl.offset, "movio": False}
        elif tipo == "stopwatch":
            s.toggle_stopwatch(cl, h[2].id)
        elif tipo == "value":
            prop = h[2]
            self._drag = {"tipo": "value", "cl": cl, "prop": prop, "x": x, "movio": False,
                          "inicio": dm.prop_value(cl, prop.id, cl.local(s.time)),
                          "eje": 1 if (prop.kind == "xy" and x > self.value_rect(0).center().x() + 28) else 0}
        elif tipo == "prev":
            s.jump_key(cl, h[2].id, -1)
        elif tipo == "next":
            s.jump_key(cl, h[2].id, 1)
        elif tipo == "toggle":
            s.toggle_key(cl, h[2].id)
        elif tipo == "key":
            clave = (cl.id, h[2].id, h[3])
            if e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier):
                self.selected_keys ^= {clave}
            elif clave not in self.selected_keys:
                self.selected_keys = {clave}
            self._drag = {"tipo": "keys", "x": x, "origen": set(self.selected_keys),
                          "actual": set(self.selected_keys), "delta": 0.0, "movio": False}
        self.update()

    def mouseMoveEvent(self, e) -> None:
        x, y = e.position().x(), e.position().y()
        d = self._drag
        s = self.s
        if d is None:
            h = self.hit(x, y)
            nuevo = ("value", h[1].id, h[2].id) if h[0] == "value" else None
            if nuevo != self._hover:
                self._hover = nuevo
                self.update()
            self.setCursor({"in": Qt.SizeHorCursor, "out": Qt.SizeHorCursor, "value": Qt.SizeHorCursor,
                            "key": Qt.PointingHandCursor, "stopwatch": Qt.PointingHandCursor}
                           .get(h[0], Qt.ArrowCursor))
            return
        tipo = d["tipo"]
        if tipo == "scrub":
            s.set_time(self.time_for(x))
            return
        dt = (x - d["x"]) / self.pps
        if abs(x - d["x"]) > 2:
            d["movio"] = True
        if not d["movio"]:
            return
        if tipo in ("bar", "in", "out"):
            cl = d["cl"]
            cl.inp, cl.out, cl.offset = d["inp"], d["out"], d["offset"]
            if tipo == "bar":
                self.move_layer(cl, dt, commit=False)
            elif tipo == "in":
                self.trim_layer(cl, inp=max(0.0, d["inp"] + dt), commit=False)
            else:
                self.trim_layer(cl, out=d["out"] + dt, commit=False)
        elif tipo == "value":
            prop, cl = d["prop"], d["cl"]
            paso = prop.step * (10 if e.modifiers() & Qt.ShiftModifier else
                                0.1 if e.modifiers() & Qt.ControlModifier else 1)
            if prop.kind == "color":
                return
            valores = list(d["inicio"])
            valores[d["eje"]] = d["inicio"][d["eje"]] + (x - d["x"]) * paso
            s.set_prop(cl, prop.id, tuple(valores), commit=False)
        elif tipo == "keys":
            delta = self.s.comp.snap(dt)
            if abs(delta - d["delta"]) > 1e-9:
                # Siempre desde donde estaban al empezar: se regresan y se vuelven a mover.
                vuelta = self.move_keys(d["actual"], -d["delta"], commit=False) if d["delta"] else d["actual"]
                d["actual"] = self.move_keys(vuelta, delta, commit=False)
                d["delta"] = delta
                self.selected_keys = set(d["actual"])
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        d, self._drag = self._drag, None
        if d is None or not d.get("movio"):
            return
        etiquetas = {"bar": "Mover capa en el tiempo", "in": "Recortar capa", "out": "Recortar capa",
                     "keys": "Mover keyframes"}
        if d["tipo"] == "value":
            self.s.change(d["prop"].label)
        elif d["tipo"] in etiquetas:
            self.s.change(etiquetas[d["tipo"]])
        self.update()

    def mouseDoubleClickEvent(self, e) -> None:
        x, y = e.position().x(), e.position().y()
        h = self.hit(x, y)
        s = self.s
        if h[0] == "name":
            cl = h[1]
            nombre, ok = QInputDialog.getText(self, "Nombre de la capa", "Nombre:", text=cl.name)
            if ok and nombre.strip():
                s.change("Renombrar capa", lambda: setattr(cl.layer, "name", nombre.strip()))
        elif h[0] == "value":
            self.edit_value(h[1], h[2])
        elif h[0] == "key":
            self.curve_requested.emit(h[1].id, h[2].id)
        elif h[0] == "bar":
            self.expand(h[1].id, h[1].id not in self.expanded)

    def edit_value(self, cl, prop: dm.Prop) -> None:
        """Escribir el valor (doble clic), o elegir el color."""
        s = self.s
        actuales = dm.prop_value(cl, prop.id, cl.local(s.time))
        if prop.kind == "color":
            color = QColorDialog.getColor(QColor(dm.to_hex(*actuales[:3])), self, prop.label)
            if color.isValid():
                s.set_prop(cl, prop.id, (color.red(), color.green(), color.blue(), actuales[3]))
            return
        nuevos = []
        for i, actual in enumerate(actuales):
            titulo = prop.label + ((" · X", " · Y")[i] if prop.kind == "xy" else "")
            v, ok = QInputDialog.getDouble(self, prop.label, titulo, actual, -1e9, 1e9, 2)
            if not ok:
                return
            nuevos.append(v)
        s.set_prop(cl, prop.id, tuple(nuevos))

    def _menu(self, h: tuple, donde) -> None:
        s = self.s
        menu = QMenu(self)
        if h[0] == "key":
            clave = (h[1].id, h[2].id, h[3])
            if clave not in self.selected_keys:
                self.selected_keys = {clave}
            for interp in kf.INTERPOLATIONS:
                menu.addAction(interp).triggered.connect(
                    lambda _=False, i=interp: self.set_selected_interp(i))
            menu.addSeparator()
            menu.addAction("Editar la curva…").triggered.connect(
                lambda: self.curve_requested.emit(h[1].id, h[2].id))
            menu.addAction("Quitar keyframe").triggered.connect(self.delete_selected_keys)
        elif len(h) > 1:
            cl = h[1]
            if cl.id not in s.selection:
                s.select([cl.id])
            if len(h) > 2:
                prop = h[2]
                menu.addAction("Editar la curva…").triggered.connect(
                    lambda: self.curve_requested.emit(cl.id, prop.id))
                menu.addSeparator()
            padres = menu.addMenu("Emparentar con")
            padres.addAction("Ninguna").triggered.connect(lambda: s.set_parent(cl, ""))
            for otra in reversed(s.comp.layers):
                if otra is not cl and not dm.is_child_of(s.comp, otra.id, cl.id):
                    a = padres.addAction(otra.name)
                    a.setCheckable(True)
                    a.setChecked(cl.parent == otra.id)
                    a.triggered.connect(lambda _=False, o=otra.id: s.set_parent(cl, o))
            todas = menu.addAction("Todas las propiedades")
            todas.setCheckable(True)
            todas.setChecked(cl.id in self.show_all)
            todas.triggered.connect(lambda on: self._show_all(cl.id, on))
            solo = menu.addAction("Solo esta capa")
            solo.setCheckable(True)
            solo.setChecked(cl.solo)
            solo.triggered.connect(lambda on: s.change("Solo", lambda: setattr(cl, "solo", on)))
            menu.addSeparator()
            menu.addAction("Empezar aquí  ( [ )").triggered.connect(
                lambda: self.trim_layer(cl, inp=s.time))
            menu.addAction("Terminar aquí  ( ] )").triggered.connect(
                lambda: self.trim_layer(cl, out=s.time + s.comp.frame))
            menu.addAction("Convertir animación en keyframes").triggered.connect(s.bake_presets)
            menu.addSeparator()
            menu.addAction("Duplicar").triggered.connect(s.duplicate_selected)
            menu.addAction("Eliminar").triggered.connect(s.delete_selected)
        if not menu.isEmpty():
            menu.exec(donde)

    def _show_all(self, layer_id: str, on: bool) -> None:
        (self.show_all.add if on else self.show_all.discard)(layer_id)
        self.expanded.add(layer_id)
        self.update()

    def wheelEvent(self, e) -> None:
        dy = e.angleDelta().y()
        if e.modifiers() & Qt.ControlModifier:
            self.zoom(1.2 if dy > 0 else 1 / 1.2, e.position().x())
        elif e.modifiers() & Qt.ShiftModifier:
            self._fit = False
            self.scroll_t = max(0.0, self.scroll_t - dy / 120 * 60 / self.pps)
            self.update()
        else:
            tope = max(0, self.content_height() - self.height())
            self.scroll_y = int(min(tope, max(0, self.scroll_y - dy / 120 * ROW * 2)))
            self.update()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.delete_selected_keys():
            return
        super().keyPressEvent(e)

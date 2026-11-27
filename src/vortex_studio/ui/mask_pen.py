"""La herramienta Pluma: dibujar y editar máscaras libres sobre el monitor.

Es la P de Premiere. El controlador no sabe de ventanas: recibe posiciones
**normalizadas** al cuadro (0 a 1; pueden pasarse un poco) y el tamaño del
cuadro en pixeles —para medir cuánto es «cerca» de un vértice—, y avisa con
dos señales:

- `changed`: algo se movió y hay que repintar (durante un arrastre);
- `committed(texto)`: terminó un gesto y es un paso del historial.

Lo que hace, igual que Premiere:

- clic = vértice de esquina; clic y arrastre = vértice con curva (manejadores);
- clic sobre el primer vértice cierra la forma;
- Alt+clic sobre un vértice: esquina <-> curva;
- Ctrl+clic sobre un tramo: agrega un vértice sin cambiar la forma;
- Supr borra el vértice seleccionado;
- arrastrar mueve vértices, manejadores o, desde adentro, toda la máscara.

Si el trazado está animado (cronómetro prendido), mover algo escribe un
keyframe en el instante de ahora, no cambia la forma de los demás.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen

from vortex_studio.model import mask as M
from vortex_studio.model.mask import IX, IY, OX, OY, VX, VY, MaskPath

HIT = 7.0               # radio de «cerca», en pixeles
SEG_HIT = 5.0
LINE = QColor("#ffe100")        # la línea amarilla fina de Premiere
HANDLE = QColor("#ffffff")
SQUARE = 6.0

# Qué se está arrastrando
IDLE, DRAG_VERTEX, DRAG_HANDLE, DRAG_PATH, DRAG_NEW = range(5)
H_IN, H_OUT = "in", "out"


class MaskPen(QObject):
    changed = Signal()
    committed = Signal(str)
    selection_changed = Signal()
    notice = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.item = None
        self.local = 0.0
        self.active = False          # la herramienta Pluma está elegida
        self.visible = False         # se dibuja la edición (la pluma o un trazado elegido)
        self.path_index = -1
        self.vertex_index = -1
        self._mode = IDLE
        self._handle = H_OUT
        self._moved = False
        self._start = (0.0, 0.0)
        self._orig: list | None = None
        self._label = ""

    # --- a qué apunta ---------------------------------------------------

    def set_target(self, item, local: float) -> None:
        if item is not self.item:
            self.path_index = self.vertex_index = -1
        self.item = item if item is not None and hasattr(item, "mask") else None
        self.local = local
        paths = self.paths
        if self.path_index >= len(paths):
            self.path_index = len(paths) - 1
            self.vertex_index = -1
        self.selection_changed.emit()

    def set_active(self, on: bool) -> None:
        self.active = bool(on) and self.item is not None
        self.selection_changed.emit()

    @property
    def paths(self) -> list:
        return self.item.mask.paths if self.item is not None else []

    @property
    def editing(self) -> bool:
        """¿Los clics sobre el monitor son de la máscara?"""
        return self.item is not None and (self.active or (
            self.visible and 0 <= self.path_index < len(self.paths)))

    @property
    def current(self) -> MaskPath | None:
        if 0 <= self.path_index < len(self.paths):
            return self.paths[self.path_index]
        return None

    @property
    def drawing(self) -> MaskPath | None:
        """El trazado que aún no se cierra, si es el elegido."""
        p = self.current
        return p if p is not None and not p.closed else None

    def select(self, path_index: int, vertex_index: int = -1) -> None:
        self.path_index, self.vertex_index = path_index, vertex_index
        self.selection_changed.emit()
        self.changed.emit()

    def has_vertex_selected(self) -> bool:
        p = self.current
        return (self.editing and p is not None
                and 0 <= self.vertex_index < len(self._points(p)))

    # --- puntos del trazado en este instante -----------------------------

    def _points(self, path: MaskPath) -> list:
        return path.points_at(self.local)

    def _write(self, path: MaskPath, pts: list) -> None:
        path.set_points_at(self.local, pts)

    def _structural(self, path: MaskPath, fn) -> None:
        """Agrega o quita vértices con `fn(puntos)` en **todos** los keyframes.

        Solo si los keyframes tienen distinto número de vértices no se puede, y
        el trazado queda fijo con la forma de ahora: se avisa en la barra.
        """
        if not M.edit_structure(path, self.local, fn):
            self.notice.emit("Los keyframes del trazado no tienen los mismos vértices: "
                             "el trazado dejó de animarse y quedó con la forma de ahora.")

    # --- geometría en pixeles ---------------------------------------------

    @staticmethod
    def _dist(a, b, size) -> float:
        return ((a[0] - b[0]) * size[0]) ** 2 + ((a[1] - b[1]) * size[1]) ** 2

    def _hit_vertex(self, path: MaskPath, pts: list, p, size) -> int:
        for i in range(len(pts) - 1, -1, -1):
            if self._dist((pts[i][VX], pts[i][VY]), p, size) <= HIT * HIT:
                return i
        return -1

    def _hit_handle(self, path: MaskPath, pts: list, p, size):
        i = self.vertex_index
        if not (0 <= i < len(pts)):
            return None
        v = pts[i]
        for nombre, dx, dy in ((H_OUT, v[OX], v[OY]), (H_IN, v[IX], v[IY])):
            if (abs(dx) > 1e-9 or abs(dy) > 1e-9) and self._dist(
                    (v[VX] + dx, v[VY] + dy), p, size) <= HIT * HIT:
                return nombre
        return None

    def _hit_segment(self, path: MaskPath, pts: list, p, size):
        mejor = None
        pasos = 24
        for i in range(path.n_segments(len(pts))):
            seg = path.segment(i, pts)
            prev = M.cubic_point(seg, 0.0)
            for k in range(1, pasos + 1):
                cur = M.cubic_point(seg, k / pasos)
                d, u = _point_segment(p, prev, cur, size)
                if d <= SEG_HIT and (mejor is None or d < mejor[0]):
                    mejor = (d, i, (k - 1 + u) / pasos)
                prev = cur
        return None if mejor is None else (mejor[1], mejor[2])

    # --- ratón -----------------------------------------------------------

    def press(self, nx: float, ny: float, mods, size) -> bool:
        """Devuelve `True` si la máscara se quedó con el clic."""
        if not self.editing:
            return False
        p = (nx, ny)
        alt = bool(mods & Qt.AltModifier)
        ctrl = bool(mods & Qt.ControlModifier)
        self._moved = False
        self._start = p
        orden = ([self.path_index] if self.current is not None else []) + [
            i for i in range(len(self.paths) - 1, -1, -1) if i != self.path_index]

        # 1) Los manejadores del vértice elegido
        trazo = self.current
        if trazo is not None and not alt and not ctrl:
            pts = self._points(trazo)
            h = self._hit_handle(trazo, pts, p, size)
            if h:
                self._begin(DRAG_HANDLE, trazo, pts, "Mover manejador")
                self._handle = h
                return True

        for idx in orden:
            trazo = self.paths[idx]
            pts = self._points(trazo)
            v = self._hit_vertex(trazo, pts, p, size)
            if v >= 0:
                # Cerrar: clic sobre el primer vértice de lo que se está dibujando
                if not trazo.closed and v == 0 and len(pts) >= M.MIN_VERTICES:
                    trazo.closed = True
                    self.select(idx, 0)
                    self.committed.emit("Cerrar máscara")
                    return True
                self.path_index = idx
                if alt:
                    M.toggle_corner(pts, trazo.closed, v)
                    self._write(trazo, pts)
                    self.select(idx, v)
                    self.committed.emit("Cambiar vértice entre esquina y curva")
                    return True
                self.select(idx, v)
                self._begin(DRAG_VERTEX, trazo, pts, "Mover vértice")
                return True
            if ctrl and trazo.n_segments(len(pts)):
                s = self._hit_segment(trazo, pts, p, size)
                if s is not None:
                    nuevo = []
                    self._structural(trazo, lambda q: nuevo.append(
                        M.split_segment(q, trazo.closed, s[0], s[1])))
                    self.select(idx, nuevo[0])
                    self.committed.emit("Agregar vértice")
                    return True

        # 2) La pluma: sumar un vértice (y empezar una máscara nueva si hace falta)
        if self.active:
            trazo = self.drawing
            if trazo is None:
                trazo = MaskPath(name=f"Máscara ({len(self.paths) + 1})")
                self.item.mask.paths.append(trazo)
                self.path_index = len(self.paths) - 1
            self._structural(trazo, lambda q: q.append(M.vertex(nx, ny)))
            pts = self._points(trazo)
            self.vertex_index = len(pts) - 1
            self._begin(DRAG_NEW, trazo, pts, "Agregar vértice")
            self.selection_changed.emit()
            self.changed.emit()
            return True

        # 3) Sin la pluma: arrastrar toda la máscara desde adentro
        for idx in orden:
            trazo = self.paths[idx]
            if trazo.is_active and M.point_in_polygon(
                    nx, ny, M.flatten(trazo, self._points(trazo))):
                self.select(idx, -1)
                self._begin(DRAG_PATH, trazo, self._points(trazo), "Mover máscara")
                return True
        self.select(-1, -1)
        return False

    def _begin(self, mode: int, trazo: MaskPath, pts: list, label: str) -> None:
        self._mode = mode
        self._orig = [list(v) for v in pts]
        self._label = label

    def move(self, nx: float, ny: float, mods=Qt.NoModifier) -> bool:
        trazo = self.current
        if self._mode == IDLE or trazo is None or self._orig is None:
            return False
        dx, dy = nx - self._start[0], ny - self._start[1]
        pts = [list(v) for v in self._orig]
        i = self.vertex_index
        if self._mode == DRAG_VERTEX and 0 <= i < len(pts):
            pts[i][VX] += dx
            pts[i][VY] += dy
        elif self._mode == DRAG_PATH:
            for v in pts:
                v[VX] += dx
                v[VY] += dy
        elif self._mode in (DRAG_HANDLE, DRAG_NEW) and 0 <= i < len(pts):
            v = pts[i]
            if self._mode == DRAG_NEW:
                hx, hy = nx - v[VX], ny - v[VY]
                libre = False
                self._handle = H_OUT
            else:
                hx, hy = (v[OX] + dx, v[OY] + dy) if self._handle == H_OUT else (
                    v[IX] + dx, v[IY] + dy)
                libre = bool(mods & Qt.AltModifier)      # Alt: manejador suelto
            if self._handle == H_OUT:
                v[OX], v[OY] = hx, hy
                if not libre:
                    v[IX], v[IY] = -hx, -hy
            else:
                v[IX], v[IY] = hx, hy
                if not libre:
                    v[OX], v[OY] = -hx, -hy
        else:
            return False
        self._moved = True
        self._write(trazo, pts)
        self.changed.emit()
        return True

    def release(self) -> bool:
        if self._mode == IDLE:
            return False
        mode, self._mode = self._mode, IDLE
        if mode == DRAG_NEW or self._moved:
            self.committed.emit(self._label)
        self._orig = None
        return True

    # --- teclas ------------------------------------------------------------

    def delete_vertex(self) -> bool:
        """Supr: borra el vértice elegido. Si quedan menos de tres, se va la máscara."""
        trazo = self.current
        if not self.has_vertex_selected() or trazo is None:
            return False
        quedan = len(self._points(trazo)) - 1
        if quedan < (M.MIN_VERTICES if trazo.closed else 1):
            del self.paths[self.path_index]
            self.path_index = min(self.path_index, len(self.paths) - 1)
            self.vertex_index = -1
            self.committed.emit("Borrar máscara")
        else:
            quitar = self.vertex_index
            self._structural(trazo, lambda q: q.pop(quitar))
            self.vertex_index = min(self.vertex_index, quedan - 1)
            self.committed.emit("Borrar vértice")
        self.selection_changed.emit()
        return True

    def finish(self) -> bool:
        """Esc o Intro: termina lo que se dibuja. Con 3 vértices o más, cierra la
        forma; con menos, la descarta."""
        trazo = self.drawing
        if trazo is None:
            return False
        if len(trazo.points) >= M.MIN_VERTICES:
            trazo.closed = True
            self.committed.emit("Cerrar máscara")
        else:
            del self.paths[self.path_index]
            self.path_index = len(self.paths) - 1
            self.vertex_index = -1
            self.committed.emit("Descartar trazo")
        self.selection_changed.emit()
        return True

    # --- dibujo sobre el monitor -----------------------------------------

    def paint(self, painter: QPainter, frame: QRectF) -> None:
        """La línea amarilla fina y los cuadritos, encima del cuadro.

        Solo en pantalla: nunca entra al compositor, así que no sale en la
        exportación ni en la captura del cuadro.
        """
        if not self.editing and not (self.visible and self.paths):
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = frame.width(), frame.height()

        def px(x, y):
            return QPointF(frame.left() + x * w, frame.top() + y * h)

        for idx, trazo in enumerate(self.paths):
            pts = self._points(trazo)
            if len(pts) < 1:
                continue
            elegida = idx == self.path_index
            linea = QPen(LINE, 1.0)
            linea.setCosmetic(True)
            painter.setPen(linea)
            painter.setBrush(Qt.NoBrush)
            poli = M.flatten(trazo, pts)
            for a, b in zip(poli, poli[1:] + (poli[:1] if trazo.closed else [])):
                painter.drawLine(px(*a), px(*b))
            for i, v in enumerate(pts):
                c = px(v[VX], v[VY])
                sel = elegida and i == self.vertex_index
                if sel:
                    for dx, dy in ((v[IX], v[IY]), (v[OX], v[OY])):
                        if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                            hp = px(v[VX] + dx, v[VY] + dy)
                            painter.setPen(QPen(LINE, 1.0))
                            painter.drawLine(c, hp)
                            painter.setBrush(HANDLE)
                            painter.drawEllipse(hp, 3.0, 3.0)
                painter.setPen(QPen(QColor("#000000"), 1.0))
                painter.setBrush(LINE if sel else HANDLE)
                painter.drawRect(QRectF(c.x() - SQUARE / 2, c.y() - SQUARE / 2, SQUARE, SQUARE))
        painter.restore()


def _point_segment(p, a, b, size):
    """Distancia en pixeles de `p` al segmento `a`-`b`, y dónde cae (0 a 1)."""
    px, py = p[0] * size[0], p[1] * size[1]
    ax, ay = a[0] * size[0], a[1] * size[1]
    bx, by = b[0] * size[0], b[1] * size[1]
    dx, dy = bx - ax, by - ay
    largo = dx * dx + dy * dy
    u = 0.0 if largo < 1e-12 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / largo))
    cx, cy = ax + u * dx, ay + u * dy
    return ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5, u

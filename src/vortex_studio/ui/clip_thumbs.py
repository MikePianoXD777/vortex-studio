"""Miniaturas de los clips de video dentro del timeline (pistas expandidas).

Igual que la onda (`waveforms.py`): el timeline **pide** y recibe lo que ya
esté; nunca decodifica al pintar. Un hilo aparte saca cada cuadro chico y
avisa para repintar.

El caché es acotado: LRU con tope de memoria (`MAX_BYTES`), y la fila de
pendientes también tiene tope (`MAX_PENDING`): si el usuario hace zoom o corre
la vista, lo viejo se descarta y se vuelve a pedir lo que de verdad se ve en
el siguiente repintado. Un cuadro que no se pudo leer se recuerda como
fallido para no reintentarlo en cada repintado.
"""

from __future__ import annotations

import threading
from collections import OrderedDict, deque
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtGui import QImage

from vortex_studio.media.decoder import HAS_PYAV

try:
    import av
except ImportError:  # pragma: no cover - depende del entorno
    av = None

THUMB_HEIGHT = 72           # alto fijo de lo que se guarda; el timeline lo escala al pintar
MAX_BYTES = 48 * 1024 * 1024
MAX_PENDING = 48
GRID = 0.5                  # los tiempos se redondean a medio segundo para reusar miniaturas


def grid_time(t: float) -> float:
    return round(max(0.0, t) / GRID) * GRID


def extract(path: str | Path, t: float, height: int = THUMB_HEIGHT) -> QImage | None:
    """Un cuadro chico del video en el segundo `t`, o None si no se puede leer."""
    if not HAS_PYAV:
        return None
    try:
        with av.open(str(path)) as contenedor:
            if not contenedor.streams.video:
                return None
            flujo = contenedor.streams.video[0]
            if t > 0:
                contenedor.seek(int(t / flujo.time_base), stream=flujo, backward=True)
            elegido = None
            for cuadro in contenedor.decode(flujo):
                elegido = cuadro
                cuando = float(cuadro.pts * flujo.time_base) if cuadro.pts is not None else 0.0
                if cuando + 1e-3 >= t:
                    break
            if elegido is None:
                return None
            alto = max(2, height - height % 2)
            ancho = max(2, round(alto * elegido.width / max(1, elegido.height)))
            ancho -= ancho % 2
            rgb = elegido.reformat(width=ancho, height=alto, format="rgb24")
            plano = rgb.planes[0]
            imagen = QImage(bytes(plano), rgb.width, rgb.height, plano.line_size,
                            QImage.Format_RGB888)
            return imagen.copy()        # propia: la memoria de `bytes` ya no es de nadie
    except Exception:
        return None


class _Tarea(QRunnable):
    def __init__(self, cache: "ThumbCache") -> None:
        super().__init__()
        self.cache = cache

    @Slot()
    def run(self) -> None:
        self.cache._work()


class ThumbCache(QObject):
    """Guarda las miniaturas ya sacadas y encarga las que falten."""

    ready = Signal()
    _done = Signal()

    def __init__(self, parent: QObject | None = None, max_bytes: int = MAX_BYTES,
                 max_pending: int = MAX_PENDING) -> None:
        super().__init__(parent)
        self.max_bytes = max_bytes
        self.max_pending = max_pending
        self._lock = threading.Lock()
        self._cache: OrderedDict[tuple, QImage | None] = OrderedDict()
        self._bytes = 0
        self._pending: deque[tuple] = deque()
        self._inflight: set[tuple] = set()     # la que el hilo está sacando ahora
        self._running = False
        self.extracted = 0                  # cuántas se sacaron (para las pruebas)
        self.threads: set[int] = set()
        # Un solo hilo propio: las miniaturas nunca le quitan CPU a la decodificación del preview.
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._done.connect(self.ready)      # emitir desde el hilo llega por cola al principal

    @staticmethod
    def key(source, t: float) -> tuple:
        return (str(source), grid_time(t))

    def get(self, source, t: float) -> QImage | None:
        """La miniatura si ya está; si no, la encarga y devuelve None."""
        clave = self.key(source, t)
        with self._lock:
            if clave in self._cache:
                self._cache.move_to_end(clave)
                return self._cache[clave]
            if clave not in self._pending and clave not in self._inflight:
                if len(self._pending) >= self.max_pending:
                    self._pending.popleft()     # lo más viejo ya no se ve: se vuelve a pedir si hace falta
                self._pending.append(clave)
            if not self._running:
                self._running = True
                self._pool.start(_Tarea(self))
        return None

    def _work(self) -> None:
        while True:
            with self._lock:
                if not self._pending:
                    self._running = False
                    return
                clave = self._pending.pop()     # lo último pedido es lo que se ve ahora
                self._inflight.add(clave)
            imagen = extract(Path(clave[0]), clave[1])
            with self._lock:
                self.extracted += 1
                self.threads.add(threading.get_ident())
                self._inflight.discard(clave)
                self._store(clave, imagen)
            self._done.emit()

    def _store(self, clave: tuple, imagen: QImage | None) -> None:
        anterior = self._cache.get(clave)
        if anterior is not None:
            self._bytes -= anterior.sizeInBytes()       # reemplazar no suma dos veces
        self._cache[clave] = imagen
        self._cache.move_to_end(clave)
        if imagen is not None:
            self._bytes += imagen.sizeInBytes()
        while self._bytes > self.max_bytes and len(self._cache) > 1:
            _, viejo = self._cache.popitem(last=False)
            if viejo is not None:
                self._bytes -= viejo.sizeInBytes()

    @property
    def cached_bytes(self) -> int:
        with self._lock:
            return self._bytes

    def shutdown(self, timeout: float = 0.5) -> None:
        """Para cerrar la ventana: vacía lo pendiente y espera, a lo más `timeout` s,
        a la miniatura que el hilo tenga a medias. Lo que no llegó se pierde y ya."""
        with self._lock:
            self._pending.clear()
        self._pool.waitForDone(int(timeout * 1000))

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._pending.clear()
            self._bytes = 0

    def wait(self, timeout_ms: int = 30000) -> bool:
        """Espera a que no quede nada pendiente. Solo para las pruebas."""
        return self._pool.waitForDone(timeout_ms)

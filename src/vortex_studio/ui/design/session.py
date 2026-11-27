"""La sesión del modo Diseño: una composición abierta y todo lo que se le hace.

Es una `PhotoSession` (la del modo Fotos) a la que se le cambió lo que hay
debajo: su `doc` es la composición **aplanada** en el instante que se ve
(`design/flatten.py`), así que el lienzo, la barra contextual y los paneles de
Vortex Photo funcionan aquí sin cambiar una línea. Cada vez que algo cambia en
ese diseño (`touch`, `commit`), el cambio se **absorbe** en la composición: como
valor fijo o, si la propiedad tiene el cronómetro prendido, como keyframe.

Lo que la sesión agrega es el tiempo: el instante actual, reproducir, y las
operaciones de la línea de tiempo (barras, keyframes, animaciones de un clic).
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QElapsedTimer, QObject, Qt, QTimer, Signal

from vortex_studio.design import geometry as geo
from vortex_studio.design import layout, link, presets
from vortex_studio.design import model as dm
from vortex_studio.design.flatten import FlatDocument, absorb, flatten, resnap
from vortex_studio.design.history import CompHistory
from vortex_studio.design.model import Composition, CompLayer
from vortex_studio.design.render import CompRenderer, to_rgba
from vortex_studio.photo.document import Layer
from vortex_studio.photo.render import Renderer
from vortex_studio.ui.photo.session import PASTE_OFFSET, PhotoSession


class _CanvasRenderer:
    """Lo que el lienzo de Photo cree que es su `Renderer`: le pinta la
    composición congelada que viaja en el diseño aplanado, en su instante."""

    def __init__(self, session: "DesignSession") -> None:
        self.s = session

    def render(self, doc, scale: float = 1.0, *, hide=(), original: bool = False):
        comp = getattr(doc, "comp", None) or self.s.comp
        t = getattr(doc, "time", self.s.time)
        return to_rgba(self.s.comp_renderer.render(comp, t, scale, hide=hide))

    def invalidate(self, layer_id: str | None = None) -> None:
        self.s.comp_renderer.invalidate()

    def __getattr__(self, nombre):
        # Lo demás (miniaturas, `render_layer`) lo hace el motor de Photo de verdad.
        return getattr(self.s.thumb_renderer, nombre)


class DesignSession(PhotoSession):
    time_changed = Signal(float)
    comp_changed = Signal()             # la composición cambió y ya está publicada
    playing_changed = Signal(bool)
    structure_changed = Signal()        # capas, barras o keyframes: redibujar la línea de tiempo

    def __init__(self, parent: QObject | None = None) -> None:
        self.comp = Composition()
        self.time = 0.0
        self.extra_keep: Callable[[], set] | None = None    # imágenes de otras composiciones
        self._playing = False
        self._play_comp: Composition | None = None
        self.loop = True
        super().__init__(parent)
        self._clock = QTimer(self)
        self._clock.setTimerType(Qt.PreciseTimer)
        self._clock.timeout.connect(self._tick)
        self._elapsed = QElapsedTimer()
        self._origin = 0.0
        self.on_frame: Callable | None = None       # (QImage, escala) al reproducir
        self.play_scale: Callable[[], float] = lambda: 0.5
        self.last_frame_ms = 0.0

    # --- estado base ------------------------------------------------------

    def _reset(self, doc=None, store=None) -> None:
        super()._reset(FlatDocument(), link.STORE)
        self.comp_renderer = CompRenderer(self.store)
        self.thumb_renderer = Renderer(self.store, max_cache_bytes=48 * 1024 * 1024)
        self.renderer = _CanvasRenderer(self)
        self.history = CompHistory()
        self.history.reset(self.comp)
        self.doc = flatten(self.comp, self.time)

    def set_comp(self, comp: Composition, history: CompHistory | None = None) -> None:
        """Abre una composición (el mismo objeto que guarda el proyecto)."""
        self.pause()
        self.comp = comp
        self.time = 0.0
        self.comp_renderer.invalidate()
        self.history = history or CompHistory()
        if history is None:
            self.history.reset(comp)
        self.doc = flatten(comp, self.time)
        self.selection = []
        self.dirty = False
        link.publish(comp)
        self.set_tool("move")
        self.document_replaced.emit()
        self.selection_changed.emit()
        self.structure_changed.emit()
        self.time_changed.emit(self.time)

    # Lo de archivos de Photo no aplica: la composición vive en el proyecto.
    def new_document(self, *a, **k) -> None:
        pass

    def open_path(self, path) -> bool:
        return False

    def save(self, path=None) -> bool:
        return False

    # --- el puente con la composición ---------------------------------------

    def touch(self) -> None:
        if absorb(self.comp, self.doc, self.time):
            resnap(self.comp, self.doc)
        self.live.emit()

    def commit(self, label: str) -> None:
        absorb(self.comp, self.doc, self.time)
        self._finish(label)

    def _finish(self, label: str) -> None:
        """Cierra un paso: acomoda, vuelve a aplanar, historial y publica."""
        if layout.needs_layout(self.comp):
            layout.apply_hug(self.comp)
        flatten(self.comp, self.time, into=self.doc)
        self.selection = [i for i in self.selection if self.comp.layer(i) is not None]
        self.history.push(self.comp, label)
        self.dirty = True
        self.collect_assets()
        link.publish(self.comp)
        self.live.emit()
        self.committed.emit(label)
        self.structure_changed.emit()
        self.comp_changed.emit()

    def change(self, label: str, fn: Callable[[], None] | None = None, *, commit: bool = True) -> None:
        """Un cambio hecho **directo en la composición** (línea de tiempo,
        animaciones): se vuelve a aplanar en vez de absorber."""
        if fn is not None:
            fn()
        if commit:
            self._finish(label)
        else:
            flatten(self.comp, self.time, into=self.doc)
            self.live.emit()
            self.structure_changed.emit()

    def _keep_assets(self) -> set[str]:
        keep = (self.history.assets_in_use() | self.comp.assets()
                | {u[2] for u in self.uploads if u[2]} | link.assets_in_use())
        if self.extra_keep is not None:
            keep |= self.extra_keep()
        return keep

    def _restore(self, comp, prefijo: str) -> bool:
        if comp is None:
            return False
        # El mismo objeto: el proyecto y los clips apuntan a él.
        ident = self.comp.id
        self.comp.__dict__.update(comp.__dict__)
        self.comp.id = ident
        self.time = min(self.time, self.last_time())
        flatten(self.comp, self.time, into=self.doc)
        self.selection = [i for i in self.selection if self.comp.layer(i) is not None]
        self.dirty = True
        link.publish(self.comp)
        self.live.emit()
        self.committed.emit(prefijo)
        self.selection_changed.emit()
        self.structure_changed.emit()
        self.comp_changed.emit()
        return True

    def duplicate_selected(self) -> list[Layer]:
        """Duplica con todo: keyframes, animaciones y tiempos (la de Photo solo
        copiaría la capa quieta)."""
        absorb(self.comp, self.doc, self.time)
        nuevas = []
        for cl in self.selected_clayers():
            copia = cl.copy(new_identity=True)
            copia.layer.locked = False
            copia.layer.transform.cx += PASTE_OFFSET
            copia.layer.transform.cy += PASTE_OFFSET
            for ruta in ("x", "y"):
                for k in copia.anim.get(ruta, ()):
                    k[1] = float(k[1]) + PASTE_OFFSET
            self.comp.layers.insert(self.comp.index(cl.id) + 1, copia)
            nuevas.append(copia)
        if not nuevas:
            return []
        self.selection = [c.id for c in nuevas]
        self._finish("Duplicar")
        self.selection_changed.emit()
        return [self.doc.layer(c.id) for c in nuevas]

    # --- capas de la composición ---------------------------------------------

    def clayer(self, layer_id: str) -> CompLayer | None:
        return self.comp.layer(layer_id)

    def selected_clayers(self) -> list[CompLayer]:
        return [c for c in self.comp.layers if c.id in self.selection]

    def single_clayer(self) -> CompLayer | None:
        elegidas = self.selected_clayers()
        return elegidas[0] if len(elegidas) == 1 else None

    def add_layer(self, layer: Layer, label: str, select: bool = True) -> Layer:
        # Una capa nueva entra en el instante que se ve y dura hasta el final.
        capa = super().add_layer(layer, label, select)
        cl = self.comp.layer(layer.id)
        if cl is not None and self.time > self.comp.frame and self.time < self.comp.duration - 0.2:
            cl.inp = self.comp.snap(self.time)
            self._finish(label)
        return capa

    # --- tiempo ---------------------------------------------------------------

    def last_time(self) -> float:
        return max(0.0, self.comp.duration - self.comp.frame)

    def set_time(self, t: float, *, snap: bool = True) -> None:
        t = min(max(0.0, t), self.last_time())
        if snap:
            t = self.comp.snap(t)
        if abs(t - self.time) < 1e-9:
            return
        self.time = t
        if self._playing:
            self._origin = t
            self._elapsed.restart()
        flatten(self.comp, t, into=self.doc)
        self.live.emit()
        self.time_changed.emit(t)

    def step(self, frames: int) -> None:
        self.pause()
        self.set_time(self.time + frames * self.comp.frame)

    @property
    def playing(self) -> bool:
        return self._playing

    def toggle_play(self) -> None:
        self.pause() if self._playing else self.play()

    def play(self) -> None:
        if self._playing:
            return
        if self.time >= self.last_time() - 1e-6:
            self.time = 0.0
        # Se reproduce una copia congelada: las firmas de las capas se calculan una vez.
        self._play_comp = self.comp.copy()
        self._playing = True
        self._origin = self.time
        self._elapsed.start()
        self._clock.start(max(8, int(round(1000.0 / max(1.0, self.comp.fps)))))
        self.playing_changed.emit(True)

    def pause(self) -> None:
        if not self._playing:
            return
        self._playing = False
        self._clock.stop()
        self._play_comp = None
        self.time = self.comp.snap(self.time)
        flatten(self.comp, self.time, into=self.doc)
        self.playing_changed.emit(False)
        self.live.emit()
        self.time_changed.emit(self.time)

    def _tick(self) -> None:
        """Reloj real, no conteo de ticks: si un cuadro tarda, se salta."""
        t = self._origin + self._elapsed.elapsed() / 1000.0
        fin = self.last_time()
        if t >= fin:
            if not self.loop:
                self.time = fin
                self.pause()
                return
            self._origin, t = 0.0, 0.0
            self._elapsed.restart()
        self.time = t
        comp = self._play_comp or self.comp
        if self.on_frame is not None:
            escala = self.play_scale()
            reloj = QElapsedTimer()
            reloj.start()
            with self.render_lock:
                img = self.comp_renderer.render(comp, t, escala, frozen=True)
            self.last_frame_ms = reloj.nsecsElapsed() / 1e6
            self.on_frame(img, escala)
        self.time_changed.emit(t)

    # --- propiedades y keyframes ------------------------------------------------

    def local(self, cl: CompLayer) -> float:
        return round(cl.local(self.time), 4)

    def set_prop(self, cl: CompLayer, prop_id: str, values, *, commit: bool = True,
                 label: str | None = None) -> None:
        def aplicar():
            if prop_id == "anchor":
                geo.set_anchor(cl, values[0], values[1], self.local(cl))
            else:
                dm.set_value(cl, prop_id, values, self.local(cl))
        self.change(label or dm.PROPS[prop_id].label, aplicar, commit=commit)

    def toggle_stopwatch(self, cl: CompLayer, prop_id: str) -> None:
        prendido = dm.toggle_stopwatch(cl, prop_id, self.local(cl))
        self.change(("Animar " if prendido else "Dejar fija ") + dm.PROPS[prop_id].label.lower())

    def toggle_key(self, cl: CompLayer, prop_id: str) -> None:
        local = self.local(cl)
        if dm.has_key(cl, prop_id, local):
            self.change("Quitar keyframe", lambda: dm.remove_key(cl, prop_id, local))
        else:
            self.change("Poner keyframe", lambda: dm.add_key(cl, prop_id, local))

    def jump_key(self, cl: CompLayer, prop_id: str | None, direction: int) -> bool:
        local = self.local(cl)
        tiempos = dm.key_times(cl, prop_id)
        if direction > 0:
            sig = next((t for t in tiempos if t > local + 1e-3), None)
        else:
            sig = next((t for t in reversed(tiempos) if t < local - 1e-3), None)
        if sig is None:
            return False
        self.pause()
        self.set_time(sig + cl.offset)
        return True

    def set_parent(self, cl: CompLayer, parent_id: str) -> bool:
        hecho = geo.reparent(self.comp, cl, parent_id, self.time)
        if hecho:
            self._finish("Emparentar" if parent_id else "Soltar del padre")
        else:
            self.message.emit("No se puede: esa capa ya cuelga de esta.")
        return hecho

    # --- animaciones de un clic ---------------------------------------------------

    def apply_preset(self, name: str, unit: str = "", *, out: bool = False) -> bool:
        capas = self.selected_clayers()
        if not capas:
            self.message.emit("Elige una capa para animarla.")
            return False
        for cl in capas:
            if out:
                presets.apply_out(cl, name)
            else:
                p = presets.PRESETS.get(name)
                if p is not None and p.text_only and cl.kind != "text":
                    continue
                presets.apply_in(cl, name, unit)
        self._finish(("Salida: " if out else "Entrada: ") + (name or "ninguna"))
        if name and not out:
            # Que se vea: reproduce la entrada de la primera capa.
            self.pause()
            self.set_time(capas[0].inp)
            self.play()
        return True

    def apply_counter(self) -> bool:
        cl = self.single_clayer()
        if cl is None or not presets.apply_counter(cl):
            self.message.emit("El contador va sobre una capa de texto con un número.")
            return False
        self._finish("Contador")
        return True

    def bake_presets(self) -> bool:
        hecho = any([presets.bake(self.comp, cl) for cl in self.selected_clayers()])
        if hecho:
            self._finish("Convertir en keyframes")
        return hecho

"""El puente entre el editor de video y el modo Diseño.

Todo lo que el editor necesita saber de Diseño vive aquí, para que
`ui/main_window.py` solo tenga que crear este objeto y avisarle de tres cosas
(cambió el proyecto, doble clic en un clip, cambió la selección):

- el menú «Diseño» y el panel «Gráficos esenciales»;
- poner una composición en la secuencia como clip (`CompClip`), por el
  historial del editor;
- abrir la ventana de Diseño sobre el mismo proyecto y refrescar el preview
  cada vez que una composición cambia (el «Dynamic Link»);
- los cambios de texto y color por clip.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QInputDialog

from vortex_studio.design import io as design_io
from vortex_studio.design import link
from vortex_studio.design.model import Composition
from vortex_studio.model.commands import overwrite
from vortex_studio.model.design_clip import OVERRIDABLE, CompClip
from vortex_studio.ui.design.graphics_panel import EssentialGraphics
from vortex_studio.ui.widgets import style_dock

LABELS = {"text": "texto", "color": "color", "fill": "color", "font_family": "fuente",
          "font_size": "tamaño de letra"}


class DesignBridge(QObject):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.w = window
        self.design = None                  # la ventana de Diseño, cuando se abre
        self._project = None
        self._pending_live = False
        self._trash: dict[str, Composition] = {}     # composiciones borradas, por si se deshace
        self._suspended: list[QAction] = []

        self.panel = EssentialGraphics()
        style_dock(self.panel, show_title=True)
        window.addDockWidget(Qt.LeftDockWidgetArea, self.panel)
        window.tabifyDockWidget(window.media_bin, self.panel)
        window.media_bin.raise_()
        p = self.panel
        p.template_chosen.connect(lambda comp: self.insert_comp(comp))
        p.comp_chosen.connect(lambda ident: self.insert_comp(window.project.comp_by_id(ident)))
        p.design_requested.connect(lambda ident: self.open_design(ident or None))
        p.new_requested.connect(lambda: self.open_design(new=True))
        p.override_changed.connect(self.set_override)
        p.reset_requested.connect(self.reset_overrides)
        p.export_requested.connect(lambda clip: self.export_clip_template(clip))

        menu = window.menuBar().addMenu("&Diseño")
        self.menu = menu
        # Sin tecla propia: así no hay que tocar el mapa de atajos del editor.
        self.act_open = menu.addAction("&Abrir Diseño")
        self.act_open.triggered.connect(lambda: self.open_design())
        self.act_new = menu.addAction("&Composición nueva…")
        self.act_new.triggered.connect(lambda: self.open_design(new=True))
        self.insert_menu = menu.addMenu("&Agregar a la secuencia")
        self.insert_menu.aboutToShow.connect(self._fill_insert_menu)
        menu.addSeparator()
        self.act_edit = menu.addAction("&Editar el gráfico seleccionado en Diseño")
        self.act_edit.triggered.connect(lambda: self.edit_clip(self.w.timeline.selected))
        self.act_fit = menu.addAction("Ajustar la &duración del clip a la composición")
        self.act_fit.triggered.connect(lambda: self.fit_duration(self.w.timeline.selected))
        menu.addSeparator()
        menu.addAction(self.panel.toggleViewAction())
        menu.aboutToShow.connect(self._sync_menu)

        window.timeline.selection_changed.connect(self.selection_changed)
        self.project_changed()

    # --- el proyecto ------------------------------------------------------------

    def project_changed(self) -> None:
        """Lo llama el editor cada vez que pone una secuencia en circulación:
        al abrir otro proyecto, al cambiar de secuencia y al deshacer o rehacer."""
        proyecto = self.w.project
        if proyecto is self._project:
            self._sequence_restored()
            return
        # Otro proyecto: las composiciones del anterior ya no pintan nada, y si
        # se quedaran publicadas sus imágenes nunca se soltarían de la memoria.
        nuevas = {c.id for c in proyecto.comps}
        viejas = {c.id for c in self._project.comps} if self._project is not None else set()
        for ident in (viejas | set(self._trash)) - nuevas:
            link.forget(ident)
        self._trash.clear()
        self._pending_live = False
        self._project = proyecto
        for comp in proyecto.comps:
            link.publish(comp)
        if self.design is not None:
            self.design.set_project(proyecto)
        self.refresh_panel()
        self.panel.set_clip(None)

    def _sequence_restored(self) -> None:
        """Deshacer y rehacer cambian los clips por **otros objetos** (el
        historial guarda copias). El panel tiene que soltar el viejo y tomar el
        que ahora está en la secuencia —se reconoce por su `uid`—; si no, lo que
        se edite después caería en un clip que ya no existe."""
        self._pending_live = False
        self._restore_deleted_comps()
        viejo = self.panel.clip
        if viejo is None:
            return
        nuevo = next((c for t in self.w.sequence.tracks for c in t.clips
                      if isinstance(c, CompClip) and c.uid == viejo.uid), None)
        if nuevo is viejo:
            return
        if nuevo is None:
            self.panel.set_clip(None)
        else:
            # Sigue seleccionado, como antes de deshacer (esto avisa al panel).
            self.w.timeline.select(nuevo)
            if self.panel.clip is not nuevo:
                self.panel.set_clip(nuevo)

    def comp_deleted(self, comp: Composition) -> None:
        """Una composición borrada en Diseño se guarda aparte: si Ctrl+Z en el
        editor trae de vuelta un clip que la usaba, vuelve con él."""
        self._trash[comp.id] = comp
        self.w._dirty = True
        self.w._update_title()

    def _restore_deleted_comps(self) -> None:
        if not self._trash:
            return
        proyecto = self.w.project
        presentes = {c.id for c in proyecto.comps}
        usadas = {c.comp_id for s in proyecto.sequences for t in s.tracks for c in t.clips
                  if isinstance(c, CompClip)}
        vueltas = [self._trash.pop(i) for i in list(self._trash) if i in usadas and i not in presentes]
        for comp in vueltas:
            proyecto.comps.append(comp)
            link.publish(comp)
        if vueltas:
            self.refresh_panel()
            if self.design is not None:
                self.design._fill_comps()

    def refresh_panel(self) -> None:
        self.panel.set_comps(self.w.project.comps)

    def comp_in_use(self, comp_id: str) -> bool:
        return any(isinstance(c, CompClip) and c.comp_id == comp_id
                   for s in self.w.project.sequences for t in s.tracks for c in t.clips)

    # --- la ventana de Diseño -------------------------------------------------------

    def open_design(self, comp_id: str | None = None, *, new: bool = False, show: bool = True):
        from vortex_studio.ui.design.window import DesignWindow

        if self.design is None:
            # Con el proyecto vacío la ventana nace con una composición en blanco:
            # eso ya es la «nueva» que se pidió.
            vacio = not self.w.project.comps
            d = self.design = DesignWindow(self.w.project, self.w)
            d.setWindowFlag(Qt.Window, True)
            d.in_use = self.comp_in_use
            d.add_requested.connect(lambda comp: self.insert_comp(comp))
            d.comp_changed.connect(self.comp_changed)
            d.comps_changed.connect(self._comps_changed)
            d.comp_deleted.connect(self.comp_deleted)
            d.save_requested.connect(self.w.save)
            d.installEventFilter(self)
            new = new and not vacio
        d = self.design
        comp = self.w.project.comp_by_id(comp_id) if comp_id else None
        if comp is not None and comp is not d.session.comp:
            d.open_comp(comp)
        elif new:
            d.new_comp(ask=show)
        if show:
            d.show()
            d.raise_()
            d.activateWindow()
        return d

    def eventFilter(self, obj, event) -> bool:
        # Los atajos del editor son de toda la aplicación (para que respondan con el
        # foco en cualquier panel). Mientras Diseño está al frente se apagan: si no,
        # Espacio reproduciría la secuencia en vez de la composición.
        if obj is self.design and event.type() in (QEvent.WindowActivate, QEvent.WindowDeactivate,
                                                   QEvent.Hide):
            self._suspend(event.type() == QEvent.WindowActivate)
        return False

    def _suspend(self, on: bool) -> None:
        if on and not self._suspended:
            self._suspended = [a for a in self.w.findChildren(QAction)
                               if a.shortcutContext() == Qt.ApplicationShortcut
                               and not a.shortcut().isEmpty()
                               and a.parent() is not self.design
                               and not _inside(a, self.design)]
            for a in self._suspended:
                a.setShortcutContext(Qt.WindowShortcut)
        elif not on and self._suspended:
            for a in self._suspended:
                a.setShortcutContext(Qt.ApplicationShortcut)
            self._suspended = []

    def comp_changed(self, comp_id: str) -> None:
        """Una composición cambió en Diseño: los clips que la usan se ven distinto."""
        w = self.w
        comp = w.project.comp_by_id(comp_id)
        if comp is not None:
            for s in w.project.sequences:
                for t in s.tracks:
                    for c in t.clips:
                        if isinstance(c, CompClip) and c.comp_id == comp_id:
                            c.comp_name = comp.name
        w._edit_serial += 1
        w._dirty = True
        w._update_title()
        w.timeline.update()
        w._refresh()
        if isinstance(self.panel.clip, CompClip) and self.panel.clip.comp_id == comp_id:
            self.panel.set_clip(self.panel.clip)

    def _comps_changed(self) -> None:
        self.w._dirty = True
        self.w._update_title()
        self.refresh_panel()
        self.panel.refresh_templates()

    # --- al timeline --------------------------------------------------------------------

    def insert_comp(self, comp: Composition | None, at: float | None = None,
                    track_index: int = -1) -> CompClip | None:
        """Pone la composición como clip. Busca una pista de video con ese
        tramo libre (un gráfico va **encima**, no pisa lo que hay); si ninguna
        lo tiene, crea una pista de video nueva arriba."""
        w = self.w
        if comp is None:
            return None
        if comp not in w.project.comps:
            usados = {c.name for c in w.project.comps}
            base, n = comp.name, 2
            while comp.name in usados:
                comp.name = f"{base} {n}"
                n += 1
            w.project.comps.append(comp)
        link.publish(comp)
        inicio = w.timeline.playhead if at is None else max(0.0, at)
        # Entra llenando el cuadro (una imagen suelta entra al 35 %): la composición
        # ya trae cada cosa en su lugar. Si es de otra proporción, cabe entera.
        sec = w.sequence
        escala = min(1.0, (sec.height * comp.width / max(1, comp.height)) / max(1, sec.width))
        clip = CompClip(start=inicio, duration=comp.duration, source=Path(""),
                        comp_id=comp.id, comp_name=comp.name, scale=escala)
        pista = w._target_track(track_index, "video")
        if pista is None and track_index >= 0:
            w.statusBar().showMessage("Ahí no se puede: esa pista está bloqueada o no es de video.", 4000)
            return None
        if pista is None:
            libres = [p for p in w.sequence.tracks if p.kind == "video" and not p.locked]
            fin = inicio + clip.duration
            pista = next((p for p in libres
                          if all(c.start + c.duration <= inicio + 1e-6 or c.start >= fin - 1e-6
                                 for c in p.clips)), None)
            if pista is None and libres:
                # Ninguna tiene el tramo libre: pista nueva arriba, sin recortar nada.
                from vortex_studio.model import pistas
                pista = pistas.add_track(w.sequence, "video", pistas.LAST)
        if pista is None:
            w._locked_notice("video")
            return None
        overwrite(pista, clip)
        pista.add(clip)
        w.timeline.select(clip)
        w._commit("Insertar gráfico")
        self.refresh_panel()
        self.panel.set_clip(clip)
        return clip

    def edit_clip(self, clip) -> bool:
        """Doble clic en un gráfico del timeline: se abre su composición."""
        if not isinstance(clip, CompClip):
            return False
        if self.w.project.comp_by_id(clip.comp_id) is None:
            self.w.statusBar().showMessage("La composición de ese gráfico ya no está en el proyecto.", 5000)
            return False
        self.open_design(clip.comp_id)
        return True

    def fit_duration(self, clip) -> bool:
        if not isinstance(clip, CompClip):
            return False
        dur = link.duration(clip.comp_id)
        if dur <= 0 or abs(dur - clip.duration) < 1e-6:
            return False
        clip.duration = max(0.04, dur - clip.in_point)
        self.w._commit("Ajustar duración del gráfico")
        return True

    def selection_changed(self, item=None) -> None:
        """La selección del timeline cambió: «Editar» muestra ese gráfico."""
        clip = self.w.timeline.selected
        clip = clip if isinstance(clip, CompClip) else None
        if clip is not self.panel.clip:
            self.flush_pending()
            self.panel.set_clip(clip)
            if clip is not None and self.panel.isVisible():
                self.panel.show_tab("editar")

    def flush_pending(self) -> None:
        """Lo escrito a medias entra al historial antes de pasar a otra cosa
        (si no, quedaba cambiado pero sin paso que deshacer)."""
        if self._pending_live:
            self._pending_live = False
            self.w._flush()

    # --- cambios por clip (Gráficos esenciales › Editar) -----------------------------------

    def set_override(self, clip, layer_id: str, campo: str, valor, commit: bool = True) -> bool:
        if not isinstance(clip, CompClip) or campo not in OVERRIDABLE:
            return False
        actuales = clip.overrides.get(layer_id, {})
        base = link.get(clip.comp_id)
        cl = base.layer(layer_id) if base is not None else None
        de_fabrica = getattr(cl.layer, campo, None) if cl is not None else None
        igual = actuales.get(campo, de_fabrica) == valor
        w = self.w
        etiqueta = "Gráfico: " + LABELS.get(campo, campo)
        # ¿Hay algo escrito a medias que el historial todavía no tiene?
        pendiente = self._pending_live and w._pending is not None
        if igual and not (commit and pendiente):
            if commit:
                self._pending_live = False
            return False
        if not igual:
            clip.overrides = {**clip.overrides, layer_id: {**actuales, campo: valor}}
        if commit:
            self._pending_live = False
            w._commit(etiqueta)
        else:
            # A media escritura: se ve ya, pero al historial entra una sola vez,
            # al terminar. Queda como «pendiente» del editor para que Ctrl+Z,
            # guardar o cambiar de selección lo registren antes de seguir.
            self._pending_live = True
            w._pending = etiqueta
            w._edit_serial += 1
            w._dirty = True
            w._refresh()
        return True

    def reset_overrides(self, clip) -> bool:
        if not isinstance(clip, CompClip) or not clip.overrides:
            return False
        self.flush_pending()
        clip.overrides = {}
        self.w._commit("Restablecer gráfico")
        self.panel.set_clip(clip)
        return True

    def export_clip_template(self, clip, name: str | None = None):
        """El gráfico **como se ve en este clip** (con sus cambios) a «Mis plantillas»."""
        comp = link.resolved(clip.comp_id, clip.overrides) if isinstance(clip, CompClip) else None
        if comp is None:
            return None
        if not isinstance(name, str):
            name, ok = QInputDialog.getText(self.w, "Exportar como plantilla",
                                            "Nombre de la plantilla:", text=comp.name)
            if not ok or not name.strip():
                return None
        ruta = design_io.save_template(comp.copy(new_identity=True), name.strip())
        self.panel.refresh_templates()
        if self.design is not None:
            self.design.templates_panel.rebuild()
        self.w.statusBar().showMessage(f"Plantilla guardada en «Mis plantillas»: {ruta.name}", 5000)
        return ruta

    # --- menú ----------------------------------------------------------------------------------

    def _sync_menu(self) -> None:
        es_grafico = isinstance(self.w.timeline.selected, CompClip)
        self.act_edit.setEnabled(es_grafico)
        self.act_fit.setEnabled(es_grafico)

    def _fill_insert_menu(self) -> None:
        m = self.insert_menu
        m.clear()
        for comp in self.w.project.comps:
            m.addAction(comp.name).triggered.connect(lambda _=False, c=comp: self.insert_comp(c))
        if not self.w.project.comps:
            m.addAction("Todavía no hay composiciones").setEnabled(False)


def _inside(action: QAction, widget) -> bool:
    padre = action.parent()
    while padre is not None:
        if padre is widget:
            return True
        padre = padre.parent()
    return False

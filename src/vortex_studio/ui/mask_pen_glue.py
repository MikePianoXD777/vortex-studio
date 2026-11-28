"""La herramienta Pluma del lado de la ventana principal.

`MainWindow` hereda de aquí. El controlador (`mask_pen.MaskPen`) no conoce el
editor; esto lo conecta con el monitor, el panel de la máscara, el historial
(`_commit`) y el atajo P, igual que `PremiereEditMixin` con lo suyo.
"""

from __future__ import annotations

from vortex_studio.ui.mask_pen import MaskPen


class MaskPenMixin:
    """Máscaras libres: el atajo P, el ratón sobre el monitor y Supr/Esc."""

    def _init_mask_pen(self) -> None:
        self.mask_pen = MaskPen(self)
        self.preview.set_pen(self.mask_pen)
        self.mask_pen.changed.connect(self._pen_live)
        self.mask_pen.committed.connect(self._pen_committed)
        self.mask_pen.selection_changed.connect(self._pen_selection)
        self.mask_pen.notice.connect(lambda texto: self.statusBar().showMessage(texto, 7000))
        pluma = self.mask_panel.pluma
        pluma.pen_toggled.connect(self.set_pen_tool)
        pluma.selected.connect(lambda i: self.mask_pen.select(i))

    def _pen_local(self, item, t: float) -> float:
        from vortex_studio.ui.renderer import local_in
        return local_in(item, t) if item is not None else 0.0

    def _pen_item(self):
        return self._layer_target()

    def set_pen_tool(self, on: bool | None = None) -> None:
        """Prende o apaga la Pluma. Sin clip seleccionado no hay a quién dibujarle."""
        activa = (not self.mask_pen.active) if on is None else bool(on)
        item = self._pen_item() if activa else self.mask_pen.item
        if activa and (item is None or not self._can_edit(item)):
            self.statusBar().showMessage(
                "Selecciona un clip de video o una imagen para dibujarle una máscara.", 4000)
            activa = False
        self._pen_sync(item)
        self.mask_pen.set_active(activa)
        if not activa:
            self.mask_pen.vertex_index = -1     # sin pluma, Supr vuelve a ser de los clips
        self.mask_pen.visible = activa or self.mask_pen.visible
        self.mask_panel.pluma.set_pen_active(activa)
        if hasattr(self, "_pen_action"):
            self._pen_action.setChecked(activa)
        if activa:
            self.panel.show_page(self.mask_panel)
            self.statusBar().showMessage(
                "Pluma: clic = vértice, clic y arrastre = curva, clic en el primero = cerrar.", 6000)

    def _pen_sync(self, item=None) -> None:
        """Apunta la pluma al elemento y al instante de ahora."""
        item = self._pen_item() if item is None else item
        t = self.timeline.playhead
        self.mask_pen.set_target(item, self._pen_local(item, t))

    def _pen_live(self) -> None:
        """Se está arrastrando algo: repintar sin registrar todavía."""
        self._dirty = True
        self._render(self.timeline.playhead)

    def _pen_committed(self, label: str) -> None:
        self._commit(label)
        self._sync_panels(self.timeline.playhead)

    def _pen_selection(self) -> None:
        pluma = self.mask_panel.pluma
        pluma.select(self.mask_pen.path_index)

    def _pen_after_sync(self, item, t: float) -> None:
        """Lo que hay que hacer al terminar `_sync_panels`."""
        if not hasattr(self, "mask_pen"):
            return
        if self.mask_pen.drawing is not None:
            return              # no soltar el trazado que se está dibujando
        self.mask_pen.set_target(item, self._pen_local(item, t))
        self.mask_panel.pluma.set_target(item, self._pen_local(item, t),
                                         self.mask_pen.path_index)
        self.mask_pen.visible = item is not None and bool(item.mask.paths) and (
            self.panel.current_is(self.mask_panel))

    def _pen_key(self, key: str) -> bool:
        """Supr o Esc con la pluma en juego. Devuelve `True` si se las quedó."""
        if not hasattr(self, "mask_pen") or not self.mask_pen.active:
            return False
        if key == "delete":
            return self.mask_pen.delete_vertex()
        if key == "escape":
            if self.mask_pen.finish():
                return True
            if self.mask_pen.active:
                self.set_pen_tool(False)
                return True
        return False

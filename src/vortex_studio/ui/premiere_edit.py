"""Las acciones de edición de Premiere, del lado de la ventana.

`MainWindow` hereda de aquí. La lógica de las ediciones vive en
`model/trims.py` (sin Qt, probada sin ventana); esto decide sobre qué se
aplican —la selección, el playhead, las marcas, las pistas de destino—, las
registra en el historial con su nombre y mueve el playhead como Premiere.

También el J/K/L: `shuttle()` lleva la dirección y la velocidad, y la
reproducción de `MainWindow` (`_play`, `_tick`) las respeta.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
)

from vortex_studio.model import trims
from vortex_studio.model.commands import Split, new_link
from vortex_studio.model.project import AUDIO_MODES, CROSS, KEEP_PITCH, Clip, timecode

SHUTTLE = (1.0, 2.0, 4.0)
SHUTTLE_SLOW = (0.5, 0.25)


class PremiereEditMixin:
    """Lo de Premiere que no cabía en ningún menú de antes."""

    # --- a quién le tocan las teclas ----------------------------------------

    def _source_active(self) -> bool:
        """¿El monitor de origen es el panel activo? Entonces I, O, J, K, L… son suyos."""
        monitor = getattr(self, "source_monitor", None)
        return bool(monitor is not None and monitor.isVisible() and monitor.active)

    def _focus_source(self, activo: bool) -> None:
        monitor = getattr(self, "source_monitor", None)
        if monitor is not None:
            monitor.set_active(activo)

    # --- J / K / L ------------------------------------------------------------

    def shuttle(self, direction: int) -> None:
        """L (1) o J (-1): reproduce hacia ese lado; otra vez, más rápido.

        Como Premiere: la primera vez a 1×, luego 2× y 4×. Cambiar de lado
        vuelve a 1×. El sonido acompaña a todas las velocidades sin cambiar
        el tono, y hacia atrás suena al revés.
        """
        if self._source_active():
            self.source_monitor.shuttle(direction)
            return
        actual = getattr(self, "_direction", 1)
        if self._playing and actual == direction and self._speed in SHUTTLE:
            indice = SHUTTLE.index(self._speed)
            velocidad = SHUTTLE[min(len(SHUTTLE) - 1, indice + 1)]
        else:
            velocidad = 1.0
        self._start_shuttle(direction, velocidad)

    def shuttle_slow(self, direction: int) -> None:
        """Mayús+L / Mayús+J: cámara lenta hacia ese lado (½×, luego ¼×)."""
        if self._source_active():
            self.source_monitor.shuttle(direction)
            return
        actual = getattr(self, "_direction", 1)
        if self._playing and actual == direction and self._speed in SHUTTLE_SLOW:
            indice = SHUTTLE_SLOW.index(self._speed)
            velocidad = SHUTTLE_SLOW[min(len(SHUTTLE_SLOW) - 1, indice + 1)]
        else:
            velocidad = SHUTTLE_SLOW[0]
        self._start_shuttle(direction, velocidad)

    def shuttle_stop(self) -> None:
        """K: detener. La próxima vez se arranca a 1× hacia adelante."""
        if self._source_active():
            self.source_monitor.pause()
            return
        self._pause()
        self._direction = 1
        if self._speed != 1.0:
            self.set_speed(1.0)

    def _start_shuttle(self, direction: int, velocidad: float) -> None:
        self._pause()
        self._direction = direction
        self.set_speed(velocidad)
        self._play()

    def play_in_to_out(self) -> None:
        """Ctrl+Mayús+Espacio: de la entrada a la salida, desde la entrada."""
        self._pause()
        self._direction = 1
        inicio, _ = self._range()
        self._seek(inicio)
        self._play()

    # --- navegar por cortes ---------------------------------------------------

    def go_to_edit(self, direction: int, all_tracks: bool = False) -> None:
        """↑ / ↓: al corte anterior o siguiente de las pistas de destino.

        Con Mayús cuentan todas las pistas, como en Premiere.
        """
        pistas = None if all_tracks else trims.targeted(self.sequence)
        t = self.timeline.playhead
        corte = (trims.next_edit(self.sequence, t, pistas) if direction > 0
                 else trims.previous_edit(self.sequence, t, pistas))
        if corte is not None:
            self._pause()
            self._scrubbed(corte)

    def step_frames(self, frames: int) -> None:
        """Cuadro a cuadro (o de cinco en cinco), en el panel activo."""
        if self._source_active():
            self.source_monitor.step(frames)
            return
        self._step(frames)

    # --- edición con el playhead -----------------------------------------------

    def ripple_to_playhead(self, which: str) -> None:
        """Q: quita del corte anterior al playhead. W: del playhead al siguiente."""
        self._flush()
        t = self.timeline.playhead
        destino = trims.ripple_to_playhead(self.sequence, t, which)
        if destino is None:
            self.statusBar().showMessage(
                "No hay nada que recortar: el playhead tiene que estar sobre un clip.", 4000)
            return
        self.timeline.select(None)
        self._commit("Recortar con rizo hasta el playhead")
        self._seek(destino)

    def extend_edit(self) -> None:
        """E: lleva el borde más cercano del clip seleccionado hasta el playhead."""
        item = self.timeline.selected
        if item is None or not self._can_edit(item):
            self.statusBar().showMessage("Selecciona el clip que quieres extender.", 4000)
            return
        socios = [] if self.timeline.ignore_link else [
            x for x in self.sequence.linked(item)
            if x is not item and not getattr(self._track_of(x), "locked", False)]
        if trims.extend_to(self.sequence, item, self.timeline.playhead, socios,
                           self._source_duration):
            self._commit("Extender hasta el playhead")

    def cut_all_tracks(self) -> None:
        """Ctrl+Mayús+K: agregar edición en todas las pistas, haya selección o no."""
        t = self.timeline.playhead
        todos = [c for track in self.sequence.tracks for c in track.items_at(t)]
        self._run(Split(items=todos, time=t, name="Agregar edición a todas las pistas",
                        with_links=False))

    def nudge(self, frames: int) -> None:
        """Alt+← / Alt+→: mover lo seleccionado un cuadro, pisando lo que alcance."""
        items = self.timeline.selected_items()
        items = [i for i in items if not getattr(self._track_of(i), "locked", False)]
        if not items:
            return
        paso = frames * self.sequence.frame_duration
        paso = max(paso, -min(i.start for i in items))
        if abs(paso) < 1e-9:
            return
        from vortex_studio.model.commands import overwrite

        for item in items:
            item.start += paso
        for item in items:
            pista = self._track_of(item)
            overwrite(pista, item)
            pista.clips.sort(key=lambda c: c.start)
        self._commit("Mover un cuadro")

    # --- marcas -------------------------------------------------------------------

    def mark_clip(self) -> None:
        """X: marca entrada y salida en el clip bajo el playhead (pistas de destino)."""
        t = self.timeline.playhead
        candidatos = [c for track in trims.targeted(self.sequence) for c in track.items_at(t)]
        if not candidatos:
            return
        clip = self.timeline.selected if self.timeline.selected in candidatos else candidatos[0]
        self.timeline.mark_in, self.timeline.mark_out = clip.start, clip.end
        self.timeline.update()
        self._update_status()

    def mark_selection(self) -> None:
        """/: marca entrada y salida alrededor de lo seleccionado."""
        items = self.timeline.selected_items()
        if not items:
            return
        self.timeline.mark_in = min(i.start for i in items)
        self.timeline.mark_out = max(i.end for i in items)
        self.timeline.update()
        self._update_status()

    def clear_in(self) -> None:
        if self._source_active():
            self.source_monitor.clear_in()
            return
        self.timeline.mark_in = None
        self.timeline.update()
        self._update_status()

    def clear_out(self) -> None:
        if self._source_active():
            self.source_monitor.clear_out()
            return
        self.timeline.mark_out = None
        self.timeline.update()
        self._update_status()

    def _marked_range(self) -> tuple[float, float] | None:
        a, b = self.timeline.mark_in, self.timeline.mark_out
        if a is None and b is None:
            return None
        a = a if a is not None else 0.0
        b = b if b is not None else self.sequence.duration
        return (a, b) if b - a > 1e-6 else None

    def lift(self) -> None:
        """; — Elevar: quita lo marcado en las pistas de destino y deja el hueco."""
        tramo = self._marked_range()
        if tramo is None:
            self.statusBar().showMessage("Marca entrada y salida (I, O) para elevar.", 4000)
            return
        if trims.lift_range(self.sequence, *tramo, trims.targeted(self.sequence)):
            self.timeline.select(None)
            marcas = (self.timeline.mark_in, self.timeline.mark_out)
            self._commit("Elevar")
            self.history.marcas_paso[self.history._index] = (marcas, marcas)
            self._seek(tramo[0])

    def extract(self) -> None:
        """' — Extraer: quita lo marcado y cierra el hueco (ripple)."""
        tramo = self._marked_range()
        if tramo is None:
            self.statusBar().showMessage("Marca entrada y salida (I, O) para extraer.", 4000)
            return
        if trims.extract_range(self.sequence, *tramo, trims.targeted(self.sequence)):
            self.timeline.select(None)
            marcas = (self.timeline.mark_in, self.timeline.mark_out)
            self.timeline.mark_in = self.timeline.mark_out = None
            self._commit("Extraer")
            self.history.marcas_paso[self.history._index] = (marcas, (None, None))
            self._seek(tramo[0])

    # --- monitor de origen ---------------------------------------------------------

    def open_in_source(self, path, t: float | None = None, mark=None) -> bool:
        """Abre un archivo en el monitor de origen (doble clic en el panel de medios)."""
        monitor = getattr(self, "source_monitor", None)
        if monitor is None or not monitor.load(path):
            return False
        if not monitor.isVisible() and hasattr(self, "toggle_source_monitor"):
            self.toggle_source_monitor(True)
        if mark is not None:
            monitor.mark_in, monitor.mark_out = mark
            monitor._update_labels()
        if t is not None:
            monitor.seek(t)
        monitor.setFocus()
        monitor.set_active(True)
        return True

    def _source_placements(self) -> list | None:
        """(pista, clip) de lo que manda el monitor de origen, en las pistas de destino."""
        monitor = getattr(self, "source_monitor", None)
        if monitor is None or monitor.info is None:
            self.statusBar().showMessage(
                "Abre un archivo en el monitor de origen: doble clic en el panel de medios.", 5000)
            return None
        video, audio = monitor.clips()
        if video is None and audio is None:
            self.statusBar().showMessage("No hay nada marcado para mandar.", 4000)
            return None
        destino = trims.targeted(self.sequence)
        colocaciones = []
        if video is not None:
            pistas = [p for p in destino if p.kind == "video"]
            if not pistas:
                self.statusBar().showMessage("No hay pista de video de destino.", 4000)
                return None
            colocaciones.append((pistas[-1], video))      # la de abajo, como V1
        if audio is not None:
            pistas = [p for p in destino if p.kind == "audio"]
            if pistas:
                colocaciones.append((pistas[0], audio))
            elif video is None:
                self.statusBar().showMessage("No hay pista de audio de destino.", 4000)
                return None
        if video is not None and audio is not None and len(colocaciones) == 2:
            video.link = audio.link = new_link()
        return colocaciones

    def insert_from_source(self) -> None:
        """, — Insertar: lo marcado en el origen entra en el playhead y empuja lo demás."""
        self._send_from_source(sobrescribir=False)

    def overwrite_from_source(self) -> None:
        """. — Sobrescribir: lo marcado en el origen pisa lo que haya en el playhead."""
        self._send_from_source(sobrescribir=True)

    def _send_from_source(self, sobrescribir: bool) -> None:
        self._flush()
        colocaciones = self._source_placements()
        if not colocaciones:
            return
        t = self.timeline.playhead
        hecho = (trims.overwrite_items if sobrescribir else trims.insert_items)(
            self.sequence, colocaciones, t)
        if not hecho:
            return
        principal = colocaciones[0][1]
        largo = principal.duration
        if colocaciones[0][0].kind == "audio":
            self.timeline.waves.get(principal.source)
        elif len(colocaciones) > 1:
            self.timeline.waves.get(colocaciones[1][1].source)
        self.timeline.select(principal)
        self._commit("Sobrescribir" if sobrescribir else "Insertar")
        # Premiere deja el playhead al final de lo que entró, listo para el siguiente.
        self._seek(t + largo)

    def match_frame(self) -> None:
        """F: el clip bajo el playhead se abre en el origen en ese mismo cuadro."""
        t = self.timeline.playhead
        for track in self.sequence.tracks:          # de arriba hacia abajo
            if track.kind != "video" or not track.enabled:
                continue
            clip = track.video_at(t)
            if isinstance(clip, Clip):
                cuadro = clip.source_time(t)
                fin = clip.source_time(clip.end - 1e-6)
                if self.open_in_source(clip.source, cuadro, (clip.in_point, fin)):
                    return
        for track in self.sequence.audio_tracks():
            clip = track.clip_at(t)
            if isinstance(clip, Clip):
                if self.open_in_source(clip.source, clip.source_time(t)):
                    return
        self.statusBar().showMessage("No hay ningún clip bajo el playhead.", 4000)

    def reverse_match_frame(self) -> None:
        """Mayús+R: del cuadro del origen al mismo cuadro en la secuencia."""
        monitor = getattr(self, "source_monitor", None)
        if monitor is None or monitor.path is None:
            return
        t_origen = monitor.playhead
        for track in self.sequence.tracks:
            for clip in track.clips:
                if not isinstance(clip, Clip) or clip.source != monitor.path or clip.speed <= 0:
                    continue
                inicio, fin = clip.in_point, clip.source_time(clip.end - 1e-6)
                if inicio - 1e-6 <= t_origen <= fin + 1e-6:
                    self._focus_source(False)
                    self._scrubbed(clip.start + (t_origen - clip.in_point) / clip.speed)
                    return
        self.statusBar().showMessage("Ese cuadro no está en la secuencia.", 4000)

    # --- selección ------------------------------------------------------------------

    def select_all(self) -> None:
        todos = [c for t in self.sequence.tracks if not t.locked for c in t.clips]
        todos.sort(key=lambda c: c.start)
        if not todos:
            return
        self.timeline.selected, self.timeline.extra = todos[0], todos[1:]
        self.timeline.selection_changed.emit(todos[0])
        self.timeline.update()

    def deselect_all(self) -> None:
        self.timeline.select(None)

    # --- interruptores ---------------------------------------------------------------

    def toggle_snapping(self) -> None:
        """S: el imán de Premiere."""
        encendido = not self.timeline.snapping
        self._set_snapping(encendido)
        self.timeline_tools.set_snapping(encendido)

    # --- transiciones y audio (los completan sus propias ramas) ---------------------

    def default_transition(self, kind: str) -> None:
        """Ctrl+D (video), Ctrl+Mayús+D (audio) y Mayús+D (las dos)."""
        aplicar = getattr(self, "apply_default_transition", None)
        if callable(aplicar):
            aplicar(kind)
            return
        # Sin la biblioteca de transiciones, la de siempre: cruzada de 1 s
        # (el audio enlazado la sigue solo).
        self.set_dissolve(1.0, CROSS)

    def audio_gain(self) -> None:
        """G: ganancia de audio."""
        dialogo = getattr(self, "audio_gain_dialog", None)
        if callable(dialogo):
            dialogo()
        else:
            self.statusBar().showMessage("La ganancia de audio llega con el mezclador.", 4000)

    # --- velocidad/duración ---------------------------------------------------------

    def speed_duration_dialog(self) -> None:
        """Ctrl+R: el diálogo Velocidad/duración de Premiere."""
        clip = self.timeline.selected
        if not isinstance(clip, Clip) or not self._can_edit(clip):
            self.statusBar().showMessage("Selecciona un clip de video o de audio.", 4000)
            return
        dialogo = SpeedDurationDialog(self, clip, self.sequence.fps)
        if dialogo.exec() != QDialog.Accepted:
            return
        self.apply_speed_duration(clip, dialogo.speed(), dialogo.keep_pitch(), dialogo.ripple())

    def apply_speed_duration(self, clip, speed: float, keep_pitch: bool = True,
                             ripple: bool = False) -> None:
        """Cambia la velocidad del clip (y su enlazado); con rizo, recorre lo de después."""
        from vortex_studio.model import timeremap
        from vortex_studio.model.project import SPEED_MAX, SPEED_MIN

        speed = max(SPEED_MIN, min(SPEED_MAX, speed))
        grupo = [clip] + [x for x in self.sequence.linked(clip)
                          if x is not clip and isinstance(x, Clip)
                          and not getattr(self._track_of(x), "locked", False)]
        fin_viejo = clip.end
        for otro in grupo:
            timeremap.disable(otro)
            otro.retime(speed)
            otro.audio_mode = KEEP_PITCH if keep_pitch else AUDIO_MODES[1]
        delta = clip.end - fin_viejo
        if ripple:
            trims.shift_after(self.sequence, fin_viejo, delta, skip=grupo)
        else:
            from vortex_studio.model.commands import overwrite
            for otro in grupo:
                overwrite(self._track_of(otro), otro)
        self._commit(f"Velocidad {round(speed * 100)} %")


class SpeedDurationDialog(QDialog):
    """Velocidad en porcentaje y duración, amarradas entre sí, como en Premiere."""

    def __init__(self, parent, clip, fps: float) -> None:
        super().__init__(parent)
        self.setWindowTitle("Velocidad/duración del clip")
        self._material = clip.duration * clip.speed
        self._fps = fps or 30.0
        self._busy = False

        self._velocidad = QDoubleSpinBox()
        self._velocidad.setRange(25.0, 400.0)
        self._velocidad.setDecimals(1)
        self._velocidad.setSuffix(" %")
        self._velocidad.setValue(clip.speed * 100)
        self._duracion = QDoubleSpinBox()
        self._duracion.setDecimals(3)
        self._duracion.setSuffix(" s")
        self._duracion.setRange(self._material / 4.0, self._material / 0.25)
        self._duracion.setValue(clip.duration)
        self._tiempo = QLabel(timecode(clip.duration, self._fps))
        self._velocidad.valueChanged.connect(self._por_velocidad)
        self._duracion.valueChanged.connect(self._por_duracion)

        self._tono = QCheckBox("Mantener el tono del audio")
        self._tono.setChecked(clip.audio_mode == KEEP_PITCH)
        self._rizo = QCheckBox("Edición de rizo: mover los clips que siguen")

        forma = QFormLayout()
        forma.addRow("Velocidad:", self._velocidad)
        forma.addRow("Duración:", self._duracion)
        forma.addRow("", self._tiempo)
        botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(forma)
        layout.addWidget(self._tono)
        layout.addWidget(self._rizo)
        layout.addWidget(botones)

    def _por_velocidad(self, valor: float) -> None:
        if self._busy or valor <= 0:
            return
        self._busy = True
        self._duracion.setValue(self._material / (valor / 100.0))
        self._tiempo.setText(timecode(self._duracion.value(), self._fps))
        self._busy = False

    def _por_duracion(self, valor: float) -> None:
        if self._busy or valor <= 0:
            return
        self._busy = True
        self._velocidad.setValue(self._material / valor * 100.0)
        self._tiempo.setText(timecode(valor, self._fps))
        self._busy = False

    def speed(self) -> float:
        return self._velocidad.value() / 100.0

    def keep_pitch(self) -> bool:
        return self._tono.isChecked()

    def ripple(self) -> bool:
        return self._rizo.isChecked()

    def set_speed(self, porcentaje: float) -> None:
        self._velocidad.setValue(porcentaje)

    def set_ripple(self, on: bool) -> None:
        self._rizo.setChecked(on)


def _unused():   # pragma: no cover - mantiene los imports que usan las pruebas
    return QApplication, Qt

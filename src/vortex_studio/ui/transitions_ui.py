"""Poner transiciones desde el panel Efectos: doble clic, soltar y por defecto.

Es una mezcla para `MainWindow` (vive aparte para no engordar más esa clase).
Todo cambio pasa por `_commit`, así que se deshace con Ctrl+Z.

Una transición vive en el clip que **entra** (`dissolve`, `transition`,
`transition_dir`) y necesita otro clip pegado a su izquierda en la misma
pista, igual que `set_dissolve`. Las de audio se ponen en el clip de audio
que entra; el audio enlazado de un cruce de video las sigue solo.
"""

from __future__ import annotations

from vortex_studio.model import transitions as tr
from vortex_studio.model.project import Clip
from vortex_studio.ui.effects_dock import EffectsDock
from vortex_studio.ui.settings import load_settings, save_settings
from vortex_studio.ui.widgets import style_dock

# Qué tan lejos del corte (en segundos) vale soltar una transición sin clip debajo.
DROP_REACH = 1.0


class TransitionsMixin:
    """Los métodos de transiciones de `MainWindow`."""

    # --- arranque --------------------------------------------------------

    def _init_transitions(self) -> None:
        """Crea el panel Efectos y lee la transición por defecto de la configuración."""
        datos = load_settings()
        video = datos.get("transicion_video")
        if not isinstance(video, dict):
            video = {}
        tipo = video.get("tipo")
        self.default_video_transition = tipo if tipo in tr.TRANSITIONS else tr.CROSS
        self.default_video_direction = tr.valid_direction(
            self.default_video_transition, str(video.get("direccion", "")))
        audio = datos.get("transicion_audio")
        self.default_audio_transition = audio if audio in tr.AUDIO_KINDS else tr.AUDIO_CONSTANT_POWER

        self.effects_dock = EffectsDock()
        self.effects_dock.set_defaults(self.default_video_transition,
                                       self.default_audio_transition)
        self.effects_dock.apply_requested.connect(self._effects_apply)
        self.effects_dock.default_requested.connect(self.set_default_transition)
        self.effects_dock.plugin_requested.connect(self._effects_plugin)

    def _dock_transitions(self) -> None:
        """Lo acopla junto al panel de medios, como pestaña (Proyecto | Efectos)."""
        from PySide6.QtCore import Qt

        style_dock(self.effects_dock, show_title=True)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.effects_dock)
        self.tabifyDockWidget(self.media_bin, self.effects_dock)
        self.media_bin.raise_()

    # --- ayudas ----------------------------------------------------------

    def _tracks_of_kind(self, audio: bool) -> list:
        tipo = "audio" if audio else "video"
        return [t for t in self.sequence.tracks if t.kind == tipo and not t.locked]

    @staticmethod
    def _cut_of(track, clip) -> bool:
        return isinstance(clip, Clip) and isinstance(track.before(clip), Clip)

    def _transition_cuts(self, audio: bool, only_one: bool) -> list:
        """Los clips (de entrada) donde poner la transición: [(pista, clip)].

        Con un clip seleccionado que tenga corte a su izquierda, ese. Si no,
        el corte más cercano al playhead de cada pista que tenga algo
        seleccionado (o de todas, si no hay selección). `only_one` deja solo
        el más cercano de todos.
        """
        pistas = self._tracks_of_kind(audio)
        seleccion = self.timeline.selected_items()
        directo = self.timeline.selected
        for pista in pistas:
            if directo is not None and any(c is directo for c in pista.clips) \
                    and self._cut_of(pista, directo):
                return [(pista, directo)]
        con_seleccion = [p for p in pistas if any(c is s for c in p.clips for s in seleccion)]
        ph = self.timeline.playhead
        elegidos = []
        for pista in (con_seleccion or pistas):
            cortes = [c for c in pista.clips if self._cut_of(pista, c)]
            if cortes:
                elegidos.append((pista, min(cortes, key=lambda c: abs(c.start - ph))))
        if only_one and elegidos:
            elegidos = [min(elegidos, key=lambda e: abs(e[1].start - ph))]
        return elegidos

    def _put_transition(self, clip, kind: str, direction: str, seconds: float | None,
                        audio: bool) -> bool:
        """Cambia los campos de la transición del clip sin registrar nada. ¿Se pudo?"""
        track = self._track_of(clip)
        anterior = track.before(clip) if track else None
        if not isinstance(anterior, Clip):
            return False
        corto = min(clip.duration, anterior.duration)
        if corto < 2 / max(1.0, self.sequence.fps):
            self.statusBar().showMessage(
                "Ese clip dura menos de 2 cuadros: no cabe una transición.", 4500)
            return False
        if seconds is None:
            seconds = clip.dissolve if clip.dissolve > 0 else tr.DEFAULT_DURATION
        # Primero el piso y luego el tope: el material manda sobre el mínimo.
        clip.dissolve = min(max(0.05, seconds), corto)
        clip.transition = kind
        clip.transition_dir = "" if audio else tr.valid_direction(kind, direction)
        return True

    def _applied(self, cuantas: int, kind: str) -> None:
        if cuantas:
            self._commit(f"Transición: {kind.lower()}")
            self._sync_panels(self.timeline.playhead)
            self._render(self.timeline.playhead)
            self.statusBar().showMessage(
                f"{kind} puesta en {cuantas} corte{'s' if cuantas != 1 else ''}.", 3500)

    def _no_cut_message(self) -> None:
        self.statusBar().showMessage(
            "No hay un corte donde ponerla: la transición va entre dos clips pegados.", 4500)

    # --- aplicar ---------------------------------------------------------

    def apply_transition(self, kind: str, direction: str = "", audio: bool = False,
                         clip=None, seconds: float | None = None) -> bool:
        """Pone la transición en `clip`, o en el corte seleccionado o más cercano."""
        if audio and kind not in tr.AUDIO_KINDS or not audio and kind not in tr.TRANSITIONS:
            return False
        destinos = ([(self._track_of(clip), clip)] if clip is not None
                    else self._transition_cuts(audio, only_one=True))
        hechos = 0
        for pista, c in destinos:
            if pista is not None and not pista.locked and self._put_transition(
                    c, kind, direction, seconds, audio):
                hechos += 1
        if not hechos:
            self._no_cut_message()
            return False
        self._applied(hechos, kind)
        return True

    def _effects_apply(self, kind: str, direction: str, audio: bool) -> None:
        self.apply_transition(kind, direction, audio)

    def _effects_plugin(self, plugin_id: str) -> None:
        if self.effects_panel._clip is None:
            self.statusBar().showMessage("Selecciona un clip para aplicarle el efecto.", 4000)
            return
        self.effects_panel.add_effect(plugin_id)

    def apply_default_transition(self, kind: str) -> bool:
        """La transición por defecto en el corte más cercano al playhead.

        `kind`: "video", "audio" o "ambas". Va a cada pista (del tipo pedido)
        que tenga clips seleccionados, o a todas si no hay selección.
        """
        if kind not in ("video", "audio", "ambas"):
            raise ValueError(f"«{kind}» no es video, audio ni ambas")
        hechos, nombres = 0, []
        for es_audio in ((False,) if kind == "video" else (True,) if kind == "audio"
                         else (False, True)):
            tipo = self.default_audio_transition if es_audio else self.default_video_transition
            for pista, c in self._transition_cuts(es_audio, only_one=False):
                if self._put_transition(c, tipo, self.default_video_direction, None, es_audio):
                    hechos += 1
                    if tipo not in nombres:
                        nombres.append(tipo)
        if not hechos:
            self._no_cut_message()
            return False
        self._applied(hechos, " y ".join(nombres))
        return True

    def set_default_transition(self, kind: str, direction: str = "", audio: bool = False) -> None:
        """Clic derecho → «Establecer como transición por defecto». Se recuerda."""
        if audio:
            if kind not in tr.AUDIO_KINDS:
                return
            self.default_audio_transition = kind
        else:
            if kind not in tr.TRANSITIONS:
                return
            self.default_video_transition = kind
            self.default_video_direction = tr.valid_direction(kind, direction)
        save_settings({
            "transicion_video": {"tipo": self.default_video_transition,
                                 "direccion": self.default_video_direction},
            "transicion_audio": self.default_audio_transition,
        })
        self.effects_dock.set_defaults(self.default_video_transition,
                                       self.default_audio_transition)
        self.statusBar().showMessage(f"«{kind}» es ahora la transición por defecto.", 4000)

    # --- soltar desde el panel ---------------------------------------------

    def drop_transition(self, kind: str, direction: str, audio: bool, t: float,
                        track_index: int) -> bool:
        """Soltar una transición sobre el timeline: el corte o extremo más cercano."""
        if not 0 <= track_index < len(self.sequence.tracks):
            return False
        pista = self.sequence.tracks[track_index]
        if pista.kind != ("audio" if audio else "video"):
            self.statusBar().showMessage(
                "Las transiciones de audio van en pistas de audio y las de video, en las de video.",
                5000)
            return False
        if pista.locked:
            self.statusBar().showMessage(f"{pista.name} está bloqueada.", 4000)
            return False
        # Candidatos: cada corte de la pista, con la distancia desde donde se soltó.
        # Soltar sobre un clip lo ata a sus propios extremos.
        bajo = pista.clip_at(t)
        candidatos = []
        for c in pista.clips:
            if not self._cut_of(pista, c):
                continue
            previo = pista.before(c)
            d = abs(c.start - t)
            if bajo is not None and bajo is not c and bajo is not previo:
                continue
            if bajo is None and d > DROP_REACH:
                continue
            candidatos.append((d, c))
        if not candidatos:
            self._no_cut_message()
            return False
        _, destino = min(candidatos, key=lambda x: x[0])
        return self.apply_transition(kind, direction, audio, clip=destino)

"""Manejo de pistas del lado de la ventana, como en Premiere.

`MainWindow` hereda de aquí. La lógica vive en `model/pistas.py` (sin Qt);
esto decide sobre qué pista se aplica, pregunta lo que haya que preguntar y
lo registra en el historial (`_commit`).

- Clic derecho en la cabecera: Agregar pista, Agregar pistas…, Eliminar pista,
  Renombrar, alto y miniaturas.
- Doble clic en el nombre: renombrar.
- Arrastrar el borde inferior de una cabecera: alto (lo hace el timeline).
- Clic derecho en un hueco: Eliminar con rizo.
"""

from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QInputDialog,
    QMenu,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
)

from vortex_studio.model import pistas
from vortex_studio.ui.timeline import THUMB_MODES

MAX_AGREGAR = 16


class AddTracksDialog(QDialog):
    """«Agregar pistas…»: cuántas de video, cuántas de audio y dónde."""

    def __init__(self, parent=None, hay_referencia: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle("Agregar pistas")
        self.video = QSpinBox()
        self.video.setRange(0, MAX_AGREGAR)
        self.video.setValue(1)
        self.audio = QSpinBox()
        self.audio.setRange(0, MAX_AGREGAR)
        self.audio.setValue(1)
        self.donde = QComboBox()
        self.donde.addItem("Después de la última pista", pistas.LAST)
        self.donde.addItem("Antes de la primera pista", pistas.FIRST)
        if hay_referencia:
            self.donde.addItem("Después de la pista seleccionada", pistas.AFTER)
        forma = QFormLayout()
        forma.addRow("Pistas de video", self.video)
        forma.addRow("Pistas de audio", self.audio)
        forma.addRow("Colocar", self.donde)
        botones = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        botones.button(QDialogButtonBox.Ok).setText("Agregar")
        botones.button(QDialogButtonBox.Cancel).setText("Cancelar")
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        caja = QVBoxLayout(self)
        caja.addLayout(forma)
        caja.addWidget(botones)

    def values(self) -> tuple[int, int, str]:
        return self.video.value(), self.audio.value(), self.donde.currentData()


class TracksMixin:
    """Agregar, quitar, renombrar y dar alto a las pistas; borrar huecos."""

    def _connect_tracks(self) -> None:
        self.timeline.header_menu_requested.connect(self._show_track_menu)
        self.timeline.gap_menu_requested.connect(self._show_gap_menu)
        self.timeline.track_rename_requested.connect(self.rename_track)

    def _build_track_menu_items(self, menu) -> None:
        """El bloque de «Ver» para pistas: alto y miniaturas, con sus atajos."""
        menu.addSeparator()
        self._action(menu, "Agrandar pistas de &video", "ver.pistas_video_mas",
                     lambda: self.bump_track_heights(pistas.HEIGHT_STEP, ("video",)))
        self._action(menu, "Achicar pistas de v&ideo", "ver.pistas_video_menos",
                     lambda: self.bump_track_heights(-pistas.HEIGHT_STEP, ("video",)))
        self._action(menu, "Agrandar pistas de &audio", "ver.pistas_audio_mas",
                     lambda: self.bump_track_heights(pistas.HEIGHT_STEP, ("audio", "texto")))
        self._action(menu, "Achicar pistas de a&udio", "ver.pistas_audio_menos",
                     lambda: self.bump_track_heights(-pistas.HEIGHT_STEP, ("audio", "texto")))
        self._action(menu, "&Minimizar todas las pistas", "ver.minimizar_pistas",
                     self.minimize_tracks)
        self._action(menu, "&Expandir todas las pistas", "ver.expandir_pistas",
                     self.expand_tracks)

    # --- agregar y quitar -------------------------------------------------

    def _ref_track(self):
        """La pista del clip seleccionado, para «después de la pista seleccionada»."""
        item = self.timeline.selected
        return self.sequence.track_of(item) if item is not None else None

    def add_track(self, kind: str = "video", where: str = pistas.LAST, ref=None):
        nueva = pistas.add_track(self.sequence, kind, where, ref)
        self._commit(f"Agregar pista {nueva.name}")
        self.timeline.ensure_track_visible(self.sequence.tracks.index(nueva))
        return nueva

    def add_tracks(self, video: int, audio: int, where: str = pistas.LAST, ref=None) -> list:
        nuevas = pistas.add_tracks(self.sequence, video, audio, where, ref)
        if not nuevas:
            return []
        self._commit("Agregar pistas" if len(nuevas) > 1 else f"Agregar pista {nuevas[0].name}")
        return nuevas

    def add_tracks_dialog(self) -> list:
        ref = self._ref_track()
        dialogo = AddTracksDialog(self, hay_referencia=ref is not None)
        if dialogo.exec() != QDialog.Accepted:
            return []
        video, audio, donde = dialogo.values()
        return self.add_tracks(video, audio, donde, ref)

    def delete_track(self, track, ask: bool = True) -> bool:
        """Quita la pista. Si tiene clips, pregunta antes (con `ask`)."""
        if len(self.sequence.tracks) <= 1:
            self.statusBar().showMessage("La secuencia necesita al menos una pista.", 4000)
            return False
        if ask and pistas.has_clips(track):
            n = len(track.clips)
            r = QMessageBox.question(
                self, "Eliminar pista",
                f"{track.name} tiene {n} {'clip' if n == 1 else 'clips'}. "
                "Se eliminarán junto con la pista (se puede deshacer con Ctrl+Z). ¿Continuar?")
            if r != QMessageBox.Yes:
                return False
        sel = self.timeline.selected
        if sel is not None and self._track_of(sel) is track:
            self.timeline.select(None)
        nombre = track.name
        if not pistas.remove_track(self.sequence, track):
            return False
        self.timeline.extra = [x for x in self.timeline.extra if self._track_of(x) is not None]
        self._commit(f"Eliminar pista {nombre}")
        return True

    def rename_track(self, track, nombre: str | None = None) -> bool:
        if nombre is None:
            nombre, ok = QInputDialog.getText(self, "Renombrar pista", "Nombre de la pista:",
                                              text=track.name)
            if not ok:
                return False
        nombre = (nombre or "").strip()
        if not nombre or nombre == track.name:
            return False
        track.name = nombre[:24]
        track.custom_name = True
        self._commit("Renombrar pista")
        return True

    # --- alto -------------------------------------------------------------

    def bump_track_heights(self, delta: int, kinds=("video", "audio", "texto")) -> None:
        if pistas.bump_heights(self.sequence, delta, kinds):
            self._commit("Alto de pistas")

    def minimize_tracks(self) -> None:
        pistas.minimize_all(self.sequence)
        self._commit("Minimizar pistas")

    def expand_tracks(self) -> None:
        pistas.expand_all(self.sequence)
        self._commit("Expandir pistas")

    def set_track_height(self, track, alto: int) -> None:
        if pistas.clamp_height(alto) != track.height:
            pistas.set_height(track, alto)
            self._commit("Alto de pista")

    # --- huecos -----------------------------------------------------------

    def delete_gap(self) -> bool:
        """Cierra el hueco seleccionado con rizo (sync lock). Devuelve si hizo algo."""
        g = self.timeline.selected_gap
        if g is None:
            return False
        cerrado = pistas.close_gap(self.sequence, g["track"], g["start"], g["end"])
        self.timeline.selected_gap = None
        if cerrado <= 1e-9:
            self.statusBar().showMessage(
                "No se puede cerrar: otra pista tiene un clip pegado a ese hueco "
                "o la pista está bloqueada.", 5000)
            self.timeline.update()
            return False
        self._commit("Eliminar hueco con rizo")
        return True

    # --- menús ------------------------------------------------------------

    def build_track_menu(self, track) -> QMenu:
        menu = QMenu(self)
        a = menu.addAction("Agregar pista de video")
        a.triggered.connect(lambda: self.add_track("video", pistas.LAST))
        a = menu.addAction("Agregar pista de audio")
        a.triggered.connect(lambda: self.add_track("audio", pistas.LAST))
        a = menu.addAction("Agregar pistas…")
        a.triggered.connect(self.add_tracks_dialog)
        if track is not None:
            menu.addSeparator()
            a = menu.addAction(f"Renombrar {track.name}…")
            a.triggered.connect(lambda: self.rename_track(track))
            a = menu.addAction(f"Eliminar pista {track.name}")
            a.triggered.connect(lambda: self.delete_track(track))
        menu.addSeparator()
        a = menu.addAction("Minimizar todas las pistas")
        a.triggered.connect(self.minimize_tracks)
        a = menu.addAction("Expandir todas las pistas")
        a.triggered.connect(self.expand_tracks)
        sub = menu.addMenu("Miniaturas de video")
        for modo, texto in THUMB_MODES.items():
            a = QAction(texto, sub)
            a.setCheckable(True)
            a.setChecked(self.timeline.thumb_mode == modo)
            a.triggered.connect(lambda _=False, m=modo: self.timeline.set_thumb_mode(m))
            sub.addAction(a)
        return menu

    @staticmethod
    def _popup(menu: QMenu, pos) -> None:
        """Abre el menú y espera. Aparte para que las pruebas no se queden esperando un clic."""
        menu.exec(pos)

    def _show_track_menu(self, track, pos) -> None:
        self._popup(self.build_track_menu(track), pos)

    def build_gap_menu(self) -> QMenu:
        menu = QMenu(self)
        a = menu.addAction("Eliminar con rizo")
        a.triggered.connect(self.delete_gap)
        return menu

    def _show_gap_menu(self, pos) -> None:
        self._popup(self.build_gap_menu(), pos)

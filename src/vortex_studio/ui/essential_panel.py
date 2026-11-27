"""Panel «Audio esencial»: el Essential Sound de Premiere.

Se etiqueta el clip de audio como Diálogo, Música, Efectos o Ambiente y el
panel enseña solo lo que sirve para esa etiqueta, cada control con su
intensidad de 0 a 100. No hay nada que aprender: elegir «Diálogo» y subir
«Reducir ruido» ya limpia la voz, en el play y en la exportación.

Los cambios de un deslizador salen como `changed` (la ventana los junta en
un solo paso del historial); los de un botón o interruptor, como
`committed` con su nombre.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDockWidget, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from vortex_studio.model.audio_essential import (
    AMBIENCE, DIALOGUE, EFFECTS, LOUDNESS_CHOICES, MUSIC, NONE, TAGS)
from vortex_studio.ui import theme
from vortex_studio.ui.panels import PANEL_STYLE
from vortex_studio.ui.widgets import SliderRow, section, style_dock

AYUDA = {
    DIALOGUE: "Voces, entrevistas, narración.",
    MUSIC: "Se agacha sola cuando habla el diálogo.",
    EFFECTS: "Golpes, pasos, sonidos sueltos.",
    AMBIENCE: "El fondo de un lugar: calle, viento, sala.",
}

BOTON_STYLE = f"""
QPushButton {{ background:{theme.CAMPO}; border:1px solid {theme.BORDE}; border-radius:8px;
              padding:7px 4px; color:{theme.TENUE}; }}
QPushButton:hover {{ background:{theme.PILDORA}; color:{theme.TEXTO}; }}
QPushButton:checked {{ background:{theme.ACENTO}; color:{theme.SOBRE_ACENTO};
                      border-color:{theme.ACENTO}; font-weight:600; }}
QPushButton:disabled {{ color:{theme.APAGADO}; }}
"""


class EssentialSoundDock(QDockWidget):
    changed = Signal()
    committed = Signal(str)

    def __init__(self) -> None:
        super().__init__("Audio esencial")
        self.setObjectName("audio_esencial")
        self.setAllowedAreas(Qt.RightDockWidgetArea | Qt.LeftDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable
                         | QDockWidget.DockWidgetClosable)
        self._clip = None
        self._loading = False

        self._name = QLabel("Selecciona un clip de audio")
        self._name.setStyleSheet(f"color:{theme.MUY_TENUE}; font-size:10px;")
        self._help = QLabel("")
        self._help.setWordWrap(True)
        self._help.setStyleSheet(f"color:{theme.TENUE}; font-size:11px;")

        # Las cuatro etiquetas: exclusivas, y volver a pulsar la activa la quita.
        self._group = QButtonGroup(self)
        self._group.setExclusive(False)
        self._tags: dict[str, QPushButton] = {}
        fila = QHBoxLayout()
        fila.setSpacing(6)
        for tag in TAGS:
            boton = QPushButton(tag)
            boton.setCheckable(True)
            boton.setStyleSheet(BOTON_STYLE)
            boton.clicked.connect(lambda _c, t=tag: self._tag_clicked(t))
            self._tags[tag] = boton
            self._group.addButton(boton)
            fila.addWidget(boton)
        etiquetas = QWidget()
        etiquetas.setLayout(fila)
        fila.setContentsMargins(0, 0, 0, 0)

        # Diálogo
        self.denoise = SliderRow("Reducir ruido", 0, 100, 0, suffix=" %")
        self.dereverb = SliderRow("Reducir reverb.", 0, 100, 0, suffix=" %")
        self.enhance = SliderRow("Mejorar voz", 0, 100, 0, suffix=" %")
        self.loudness = QComboBox()
        for nombre, valor in LOUDNESS_CHOICES.items():
            self.loudness.addItem(nombre, valor)
        self.loudness.currentIndexChanged.connect(self._loudness_changed)
        self._dialogue = column_of(
            section("Reparar"), self.denoise, self.dereverb,
            section("Realzar"), self.enhance,
            section("Volumen sonoro"), self.loudness)

        # Música
        self.duck = QCheckBox("Atenuación automática")
        self.duck.setToolTip("Baja este clip cuando suena un clip de Diálogo")
        self.duck.toggled.connect(self._duck_toggled)
        self.duck_depth = SliderRow("Cuánto baja", 0, 30, 12, suffix=" dB")
        self._music = column_of(section("Música"), self.duck, self.duck_depth)

        # Efectos y Ambiente
        self.volume = SliderRow("Volumen", -240, 120, 0, scale=10, decimals=1, suffix=" dB")
        self.pan = SliderRow("Paneo", -100, 100, 0, suffix=" %")
        self._levels = column_of(section("Nivel"), self.volume, self.pan)

        for fila_ in (self.denoise, self.dereverb, self.enhance, self.duck_depth,
                      self.volume, self.pan):
            fila_.changed.connect(self._push)

        self._reset = QPushButton("Quitar etiqueta y efectos")
        self._reset.clicked.connect(self._clear)

        cuerpo = QWidget()
        capas = QVBoxLayout(cuerpo)
        capas.setContentsMargins(12, 8, 12, 10)
        capas.setSpacing(6)
        for w in (self._name, etiquetas, self._help, self._dialogue, self._music,
                  self._levels, self._reset):
            capas.addWidget(w)
        capas.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.NoFrame)
        area.setWidget(cuerpo)
        area.setStyleSheet(PANEL_STYLE)
        self.setWidget(area)
        style_dock(self, show_title=True)
        self.set_target(None)

    # --- el clip -------------------------------------------------------------

    def set_target(self, clip) -> None:
        self._clip = clip if clip is not None and hasattr(clip, "essential") else None
        self._loading = True
        tiene = self._clip is not None
        self._name.setText(f"Clip: {clip.name}" if tiene else "Selecciona un clip de audio")
        for boton in self._tags.values():
            boton.setEnabled(tiene)
        es = self._clip.essential if tiene else None
        etiqueta = es.active_tag if es is not None else NONE
        for tag, boton in self._tags.items():
            boton.setChecked(tag == etiqueta)
        if es is not None:
            self.denoise.set_value(round(es.denoise * 100))
            self.dereverb.set_value(round(es.dereverb * 100))
            self.enhance.set_value(round(es.enhance * 100))
            indice = self.loudness.findData(es.loudness)
            self.loudness.setCurrentIndex(max(0, indice))
            self.duck.setChecked(es.duck)
            self.duck_depth.set_value(round(es.duck_depth))
            self.volume.set_value(round(es.volume_db * 10))
            self.pan.set_value(round(es.pan * 100))
        self._show_groups(etiqueta)
        self._loading = False

    def _show_groups(self, etiqueta: str) -> None:
        self._dialogue.setVisible(etiqueta == DIALOGUE)
        self._music.setVisible(etiqueta == MUSIC)
        self._levels.setVisible(etiqueta in (EFFECTS, AMBIENCE))
        self._reset.setVisible(etiqueta != NONE)
        self._help.setText(AYUDA.get(etiqueta, "Elige qué es este audio y aparecen los controles "
                                               "que le sirven." if self._clip is not None else ""))

    # --- cambios ---------------------------------------------------------------

    def _tag_clicked(self, tag: str) -> None:
        if self._loading or self._clip is None:
            return
        es = self._clip.essential
        nuevo = NONE if es.active_tag == tag else tag
        es.tag = nuevo
        self._loading = True
        for t, boton in self._tags.items():
            boton.setChecked(t == nuevo)
        self._loading = False
        self._show_groups(nuevo)
        self.committed.emit(f"Audio esencial: {nuevo}" if nuevo else "Quitar etiqueta de audio")

    def _push(self, *_) -> None:
        if self._loading or self._clip is None:
            return
        es = self._clip.essential
        es.denoise = self.denoise.value() / 100
        es.dereverb = self.dereverb.value() / 100
        es.enhance = self.enhance.value() / 100
        es.duck_depth = float(self.duck_depth.value())
        es.volume_db = self.volume.value() / 10
        es.pan = self.pan.value() / 100
        self.changed.emit()

    def _loudness_changed(self, _i: int) -> None:
        if self._loading or self._clip is None:
            return
        self._clip.essential.loudness = float(self.loudness.currentData())
        self.committed.emit("Volumen sonoro del diálogo")

    def _duck_toggled(self, prendido: bool) -> None:
        if self._loading or self._clip is None:
            return
        self._clip.essential.duck = prendido
        self.committed.emit("Atenuación automática" if prendido else "Quitar atenuación automática")

    def _clear(self) -> None:
        if self._clip is None:
            return
        from vortex_studio.model.audio_essential import EssentialSound
        self._clip.essential = EssentialSound()
        self.set_target(self._clip)
        self.committed.emit("Quitar Audio esencial")


def column_of(*widgets) -> QWidget:
    caja = QWidget()
    capas = QVBoxLayout(caja)
    capas.setContentsMargins(0, 0, 0, 0)
    capas.setSpacing(4)
    for w in widgets:
        capas.addWidget(w)
    return caja

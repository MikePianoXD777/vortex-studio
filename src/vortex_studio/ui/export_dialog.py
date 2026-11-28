"""El diálogo de exportar, como el de Premiere / Adobe Media Encoder.

Arriba el preset; debajo formato, códec y si se codifica con la tarjeta
NVIDIA o con el procesador; el video (resolución, cuadros, calidad o tasa de
bits); el audio; y el nombre de salida con su «Ubicación». Abajo, un resumen
de una línea con lo que va a salir y cuánto va a pesar, que se recalcula con
cada cambio.

El diálogo no escribe nada: entrega un `ExportPreset` ya armado
(`export_preset()`) y la ruta que se eligió (`output_path()`).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from vortex_studio.media import codecs
from vortex_studio.media.encoder import QUALITY
from vortex_studio.media.presets import AUDIO as AUDIO_PRESET
from vortex_studio.media.presets import VIDEO as VIDEO_PRESET
from vortex_studio.media.presets import DEFAULT as DEFAULT_PRESET
from vortex_studio.media.presets import (
    all_presets,
    by_name,
    delete_user_preset,
    output_size,
    save_user_preset,
    supports_parallel,
)
from vortex_studio.model import timecode
from vortex_studio.ui import theme

# Códecs que ofrece cada formato (el primero es el de siempre).
CODECS_POR_FORMATO = {
    ".mp4": (codecs.H264, codecs.HEVC, codecs.AV1),
    ".mov": (codecs.PRORES, codecs.DNXHR, codecs.H264, codecs.HEVC),
    ".mkv": (codecs.H264, codecs.HEVC, codecs.AV1),
    ".gif": (codecs.GIF,),
    ".m4a": (codecs.AAC,),
    ".wav": (codecs.WAV,),
}

RESOLUCIONES = (
    ("Como el preset", None),
    ("480p", 480),
    ("720p (HD)", 720),
    ("1080p (Full HD)", 1080),
    ("1440p (2K)", 1440),
    ("2160p (4K UHD)", 2160),
)

AUDIO_KBPS = (320, 256, 192, 128)

ESTILO = f"""
#tarjeta_exportar {{
    background: {theme.TARJETA}; border: 1px solid {theme.BORDE};
    border-radius: {theme.RADIO_TARJETA}px;
}}
QLabel#seccion {{
    color: {theme.MUY_TENUE}; font-size: 10px; font-weight: 600; letter-spacing: 1px;
}}
QLabel#titulo {{ font-size: 18px; font-weight: 600; color: {theme.TEXTO}; }}
QLabel#subtitulo {{ color: {theme.TENUE}; font-size: 11px; }}
QLabel#nota {{ color: {theme.TENUE}; font-size: 11px; }}
QLabel#resumen {{
    color: {theme.TEXTO}; font-family: {theme.MONO}; font-size: 13px; font-weight: 600;
    background: {theme.CAMPO}; border: 1px solid {theme.BORDE_FUERTE};
    border-radius: 10px; padding: 10px 14px;
}}
"""


def _tarjeta(titulo: str, contenido) -> QFrame:
    """Un bloque con su rótulo en versalitas, como las tarjetas del resto del editor."""
    caja = QFrame()
    caja.setObjectName("tarjeta_exportar")
    capa = QVBoxLayout(caja)
    capa.setContentsMargins(14, 12, 14, 12)
    capa.setSpacing(8)
    rotulo = QLabel(titulo.upper())
    rotulo.setObjectName("seccion")
    capa.addWidget(rotulo)
    capa.addLayout(contenido)
    return caja


def _estirar(*combos) -> None:
    for combo in combos:
        combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)


def _formulario() -> QFormLayout:
    forma = QFormLayout()
    forma.setHorizontalSpacing(14)
    forma.setVerticalSpacing(8)
    forma.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    forma.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
    return forma


class ExportDialog(QDialog):
    """Qué se va a exportar, con qué preset y qué calidad, antes de pedir el archivo."""

    FPS_CHOICES = (None, 24.0, 25.0, 30.0, 50.0, 60.0)

    def __init__(self, parent, start: float, end: float, sequence,
                 default_path: Path | None = None, by_markers: bool = False,
                 base_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Exportar")
        self.setMinimumWidth(560)
        self.setStyleSheet(ESTILO)
        self._sequence = sequence
        self._base = None
        self._base_dir = Path(base_dir) if base_dir else None
        self._audio_forzado = False
        self._segundos = max(0.0, end - start)
        self._cargando = True

        marked = (start, end) != (0.0, sequence.duration)
        rango = (f"{timecode(start, sequence.fps)} → {timecode(end, sequence.fps)}"
                 f"{'  (entre las marcas)' if marked else ''}  ·  {self._segundos:.2f} s")

        titulo = QLabel("Exportar")
        titulo.setObjectName("titulo")
        subtitulo = QLabel(rango)
        subtitulo.setObjectName("subtitulo")

        # --- preset, formato, códec, codificación --------------------------
        self._preset = QComboBox()
        self._fill_presets(DEFAULT_PRESET.name)
        self._descripcion = QLabel()
        self._descripcion.setObjectName("nota")
        self._descripcion.setWordWrap(True)

        self._formato = QComboBox()
        for ext in CODECS_POR_FORMATO:
            self._formato.addItem(codecs.FORMATOS[ext], ext)
        self._codec = QComboBox()

        self._hardware = QComboBox()
        self._hay_nvenc = codecs.nvenc_enabled()      # se afina al conocer el códec
        self._nota_hw = QLabel()
        self._nota_hw.setObjectName("nota")
        self._nota_hw.setWordWrap(True)

        forma = _formulario()
        forma.addRow("Preset", self._preset)
        forma.addRow(self._descripcion)
        forma.addRow("Formato", self._formato)
        forma.addRow("Códec", self._codec)
        forma.addRow("Codificación", self._hardware)
        forma.addRow(self._nota_hw)
        self._forma = forma
        tarjeta_ajustes = _tarjeta("Ajustes de exportación", forma)

        # --- video ---------------------------------------------------------
        self._resolucion = QComboBox()
        for texto, valor in RESOLUCIONES:
            self._resolucion.addItem(texto, valor)
        self._size = QLabel()                      # «1920 × 1080», lo que de verdad sale

        self._fps = QComboBox()
        for valor in self.FPS_CHOICES:
            self._fps.addItem(f"Los de la secuencia ({sequence.fps:g})" if valor is None
                              else f"{valor:g}", valor)

        self._modo_calidad = QComboBox()
        self._modo_calidad.addItem("Calidad constante (CRF / CQ)", "calidad")
        self._modo_calidad.addItem("Tasa de bits objetivo", "tasa")
        self._quality = QComboBox()
        self._quality.addItems(QUALITY.keys())
        self._quality.setCurrentText("Normal")
        self._bitrate = QDoubleSpinBox()
        self._bitrate.setRange(0.5, 800.0)
        self._bitrate.setDecimals(1)
        self._bitrate.setSingleStep(1.0)
        self._bitrate.setValue(16.0)
        self._bitrate.setSuffix(" Mbps")

        forma_video = _formulario()
        forma_video.addRow("Resolución", self._resolucion)
        forma_video.addRow("Tamaño", self._size)
        forma_video.addRow("Cuadros por segundo", self._fps)
        forma_video.addRow("Control de calidad", self._modo_calidad)
        forma_video.addRow("Calidad", self._quality)
        forma_video.addRow("Tasa de bits", self._bitrate)
        self._forma_video = forma_video
        self._tarjeta_video = _tarjeta("Video", forma_video)

        # --- audio ---------------------------------------------------------
        pistas = sum(len(t.clips) for t in sequence.audio_tracks())
        self._hay_audio = pistas > 0
        self._audio = QCheckBox(f"Incluir audio ({pistas} clip{'s' if pistas != 1 else ''})")
        self._audio.setChecked(self._hay_audio)
        self._audio.setEnabled(self._hay_audio)
        self._audio_kbps = QComboBox()
        for kbps in AUDIO_KBPS:
            self._audio_kbps.addItem(f"AAC {kbps} kbps", kbps)
        self._audio_kbps.setCurrentIndex(AUDIO_KBPS.index(192))

        forma_audio = _formulario()
        forma_audio.addRow(self._audio)
        forma_audio.addRow("Tasa de bits del audio", self._audio_kbps)
        self._forma_audio = forma_audio
        self._tarjeta_audio = _tarjeta("Audio", forma_audio)

        # --- salida --------------------------------------------------------
        from vortex_studio.media.segments import default_workers

        self._parallel = QCheckBox(f"Render en paralelo ({default_workers()} segmentos a la vez)")
        self._parallel.setToolTip("Parte el video en segmentos, los exporta a la vez en varios "
                                  "núcleos y los une sin volver a codificar")

        self._por_marcadores = by_markers
        self._salida = QLineEdit()
        self._salida.setPlaceholderText("Ruta del archivo de salida")
        if default_path:
            self._salida.setText(str(default_path))
        self._ubicacion = QPushButton("Ubicación…")
        self._ubicacion.clicked.connect(self._elegir_ubicacion)
        fila_salida = QHBoxLayout()
        fila_salida.addWidget(self._salida, 1)
        fila_salida.addWidget(self._ubicacion)

        forma_salida = _formulario()
        if not by_markers:
            forma_salida.addRow("Nombre de salida", fila_salida)
        forma_salida.addRow(self._parallel)
        self._nota_paralelo = QLabel("El render en paralelo codifica con el procesador (x264), "
                                     "no con la tarjeta NVIDIA.")
        self._nota_paralelo.setObjectName("nota")
        self._nota_paralelo.setWordWrap(True)
        forma_salida.addRow(self._nota_paralelo)
        tarjeta_salida = _tarjeta("Salida", forma_salida)

        # --- presets propios -------------------------------------------------
        self._preset_name = QLineEdit()
        self._preset_name.setPlaceholderText("Nombre para guardar estos ajustes")
        self._save_preset = QPushButton("Guardar preset")
        self._save_preset.clicked.connect(lambda: self.save_current_as(self._preset_name.text()))
        self._delete_preset = QPushButton("Borrar")
        self._delete_preset.clicked.connect(self.delete_current)
        self._preset_msg = QLabel("")
        self._preset_msg.setObjectName("nota")
        fila = QHBoxLayout()
        fila.addWidget(self._preset_name, 1)
        fila.addWidget(self._save_preset)
        fila.addWidget(self._delete_preset)

        # --- resumen y botones ---------------------------------------------
        self._resumen = QLabel()
        self._resumen.setObjectName("resumen")
        self._resumen.setAlignment(Qt.AlignCenter)
        self._resumen.setWordWrap(True)
        self._resumen.setTextInteractionFlags(Qt.TextSelectableByMouse)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Exportar")
        buttons.button(QDialogButtonBox.Ok).setObjectName("primario")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self._ok = buttons.button(QDialogButtonBox.Ok)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(titulo)
        layout.addWidget(subtitulo)
        layout.addWidget(tarjeta_ajustes)
        layout.addWidget(self._tarjeta_video)
        layout.addWidget(self._tarjeta_audio)
        layout.addWidget(tarjeta_salida)
        layout.addLayout(fila)
        layout.addWidget(self._preset_msg)
        layout.addWidget(self._resumen)
        layout.addWidget(buttons)

        _estirar(self._preset, self._formato, self._codec, self._hardware, self._resolucion,
                 self._fps, self._modo_calidad, self._quality, self._bitrate, self._audio_kbps)
        self._preset.currentTextChanged.connect(self._preset_changed)
        self._formato.currentIndexChanged.connect(self._formato_changed)
        self._codec.currentIndexChanged.connect(self._codec_changed)
        for combo in (self._hardware, self._resolucion, self._fps,
                      self._modo_calidad, self._quality, self._audio_kbps):
            combo.currentIndexChanged.connect(self._actualizar)
        self._bitrate.valueChanged.connect(self._actualizar)
        self._audio.toggled.connect(self._actualizar)
        self._parallel.toggled.connect(self._actualizar)
        self._cargando = False
        self._preset_changed(self._preset.currentText())

    # --- presets -------------------------------------------------------------

    def _fill_presets(self, elegido: str) -> None:
        self._preset.blockSignals(True)
        self._preset.clear()
        self._preset.addItems([p.name for p in all_presets()])
        self._preset.setCurrentText(elegido)
        self._preset.blockSignals(False)

    def _llenar_codecs(self, extension: str, elegido: str | None = None) -> None:
        self._codec.blockSignals(True)
        self._codec.clear()
        for c in CODECS_POR_FORMATO.get(extension, (codecs.H264,)):
            self._codec.addItem(codecs.NOMBRES[c], c)
        indice = self._codec.findData(elegido) if elegido else 0
        self._codec.setCurrentIndex(max(0, indice))
        self._codec.blockSignals(False)

    def _preset_changed(self, nombre: str) -> None:
        """Pone en cada control lo que dice el preset. Lo que no aplica se apaga, no se ignora."""
        preset = by_name(nombre)
        self._cargando = True
        try:
            self._descripcion.setText(preset.description)
            self._delete_preset.setEnabled(preset.user)

            extension = preset.extension.lower()
            if self._formato.findData(extension) < 0:
                extension = ".mp4"
            self._formato.setCurrentIndex(self._formato.findData(extension))
            codec = preset.codec
            if preset.kind == AUDIO_PRESET and codec not in codecs.AUDIO_CODECS:
                codec = codecs.AAC          # preset propio de audio de antes de los códecs
            self._llenar_codecs(extension, codec)

            if preset.quality:
                self._quality.setCurrentText(preset.quality)
            indice = self._fps.findData(preset.fps)
            self._fps.setCurrentIndex(indice if indice >= 0 else 0)
            self._resolucion.setCurrentIndex(0)

            if preset.bitrate_mbps:
                self._modo_calidad.setCurrentIndex(self._modo_calidad.findData("tasa"))
                self._bitrate.setValue(preset.bitrate_mbps)
            else:
                self._modo_calidad.setCurrentIndex(self._modo_calidad.findData("calidad"))
            cerca = min(AUDIO_KBPS, key=lambda k: abs(k - (preset.audio_kbps or 192)))
            self._audio_kbps.setCurrentIndex(AUDIO_KBPS.index(cerca))
            self._base = preset
            self._armar_codificacion(preset.hardware)
        finally:
            self._cargando = False
        self._actualizar()

    def _formato_changed(self, _indice: int = 0) -> None:
        if self._cargando:
            return
        self._cargando = True
        try:
            actual = self._codec.currentData()
            self._llenar_codecs(self._formato.currentData(), actual)
            self._armar_codificacion(self._base.hardware if self._base else "auto")
        finally:
            self._cargando = False
        self._actualizar()

    def _codec_changed(self, _indice: int = 0) -> None:
        if self._cargando:
            return
        self._cargando = True
        try:
            self._armar_codificacion(self._base.hardware if self._base else "auto")
        finally:
            self._cargando = False
        self._actualizar()

    def _armar_codificacion(self, preferencia: str) -> None:
        """«Hardware (NVIDIA)» solo se ofrece si ese códec de verdad abre en la tarjeta."""
        codec = self._codec.currentData()
        self._hardware.blockSignals(True)
        self._hardware.clear()
        hay = codec in codecs.NVENC and codecs.nvenc_available(codec)
        self._hay_nvenc = hay
        if hay:
            self._hardware.addItem("Hardware (NVIDIA)", "hardware")
        self._hardware.addItem("Software (procesador)", "software")
        quiere = "hardware" if preferencia in ("auto", "hardware") and hay else "software"
        self._hardware.setCurrentIndex(max(0, self._hardware.findData(quiere)))
        self._hardware.blockSignals(False)

        if codec in codecs.AUDIO_CODECS or codec not in codecs.NVENC:
            self._nota_hw.setText("")
        elif not codecs.nvenc_enabled():
            self._nota_hw.setText("La codificación por NVIDIA está apagada (VORTEX_NVENC=0).")
        elif not hay:
            self._nota_hw.setText(f"Esta tarjeta no puede codificar {codecs.NOMBRES[codec]}: "
                                  "se hace con el procesador.")
        else:
            self._nota_hw.setText("La tarjeta NVIDIA codifica mucho más rápido. Si falla al "
                                  "abrir, se sigue con el procesador sin perder la exportación.")

    # --- estado ----------------------------------------------------------------

    def _es_audio(self) -> bool:
        return self._codec.currentData() in codecs.AUDIO_CODECS

    def _hardware_elegido(self) -> bool:
        """¿La exportación va a salir por la tarjeta? No si se pidió el render en paralelo."""
        return (self._hay_nvenc and self._hardware.currentData() == "hardware"
                and not self.parallel())

    def _actualizar(self, *_args) -> None:
        if self._cargando:
            return
        codec = self._codec.currentData()
        audio = self._es_audio()
        tasa = self._modo_calidad.currentData() == "tasa"
        edicion = codec in (codecs.PRORES, codecs.DNXHR, codecs.GIF)

        self._tarjeta_video.setVisible(not audio)
        self._tarjeta_audio.setVisible(codec != codecs.GIF)
        self._hardware.setEnabled(codec in codecs.NVENC)
        self._nota_hw.setVisible(bool(self._nota_hw.text()))
        self._forma.setRowVisible(self._hardware, codec in codecs.NVENC)
        self._forma_video.setRowVisible(self._quality, not tasa or edicion)
        self._forma_video.setRowVisible(self._bitrate, tasa and not edicion)
        self._forma_video.setRowVisible(self._modo_calidad, not edicion)
        self._modo_calidad.setEnabled(not audio and not edicion)
        self._quality.setEnabled(not audio and not edicion and not tasa)
        self._bitrate.setEnabled(not audio and not edicion and tasa)
        self._fps.setEnabled(not audio)
        self._resolucion.setEnabled(not audio)
        con_aac = codec == codecs.AAC or (codec in (codecs.H264, codecs.HEVC, codecs.AV1)
                                          and self._formato.currentData() != ".mov")
        self._forma_audio.setRowVisible(self._audio_kbps, con_aac)

        if audio:
            self._size.setText("solo audio")
            self._audio.setChecked(self._hay_audio)
            self._audio.setEnabled(False)
            self._audio_forzado = True
            self._parallel.setEnabled(False)
            self._ok.setEnabled(self._hay_audio)
            if not self._hay_audio:
                self._descripcion.setText("La secuencia no tiene audio que exportar.")
        else:
            preset = self.export_preset()
            ancho, alto = output_size(preset, self._sequence.width, self._sequence.height)
            self._size.setText(f"{ancho} × {alto}")
            self._audio.setEnabled(self._hay_audio and codec != codecs.GIF)
            if codec == codecs.GIF:
                self._audio.setChecked(False)
                self._audio_forzado = True
            elif self._audio_forzado:
                self._audio.setChecked(self._hay_audio)     # volvió de GIF o de solo audio
                self._audio_forzado = False
            self._parallel.setEnabled(supports_parallel(preset))
            self._ok.setEnabled(True)

        # El paralelo parte el video en segmentos de x264: la tarjeta no participa.
        self._nota_paralelo.setVisible(self.parallel() and self._hay_nvenc)

        # La extensión de la ruta sigue al formato.
        ext = self._formato.currentData()
        ruta = self._salida.text().strip()
        if ruta and Path(ruta).suffix.lower() in codecs.FORMATOS and \
                Path(ruta).suffix.lower() != ext:
            self._salida.setText(str(Path(ruta).with_suffix(ext)))
        self._resumen.setText(self.summary())

    def summary(self) -> str:
        """«1920×1080 · 30 fps · H.264 NVIDIA · ~ 120 MB»: lo que va a salir."""
        preset = self.export_preset()
        args = self._estimacion(preset)
        peso = codecs.texto_tamano(args["bytes"])
        if self._es_audio():
            etiqueta = ("WAV sin comprimir" if preset.codec == codecs.WAV
                        else f"AAC {preset.audio_kbps} kbps")
            return f"Solo audio  ·  {etiqueta}  ·  ~ {peso}"
        ancho, alto = output_size(preset, self._sequence.width, self._sequence.height)
        motor = codecs.etiqueta_codificador(preset.codec, self._hardware_elegido())
        return f"{ancho}×{alto}  ·  {args['fps']:g} fps  ·  {motor}  ·  ~ {peso}"

    def estimated_bytes(self) -> int:
        return self._estimacion(self.export_preset())["bytes"]

    def _estimacion(self, preset) -> dict:
        ancho, alto = output_size(preset, self._sequence.width, self._sequence.height)
        fps = preset.fps or self._sequence.fps
        con_audio = self._audio.isChecked() and self._hay_audio
        n = codecs.estimar_bytes(
            preset.codec, ancho, alto, fps, self._segundos, preset.quality or "Normal",
            preset.bitrate_mbps, self._hardware_elegido(),
            con_audio=con_audio or self._es_audio(), audio_kbps=preset.audio_kbps)
        return {"bytes": n, "fps": fps}

    def _elegir_ubicacion(self) -> None:
        ext = self._formato.currentData()
        actual = self._salida.text().strip() or f"video{ext}"
        filtro = f"{codecs.FORMATOS[ext]} (*{ext})"
        ruta, _ = QFileDialog.getSaveFileName(self, "Ubicación de la exportación", actual, filtro)
        if ruta:
            self._salida.setText(str(Path(ruta) if Path(ruta).suffix.lower() == ext
                                     else Path(f"{ruta}{ext}")))

    # --- guardar y borrar presets propios -----------------------------------------

    def save_current_as(self, nombre: str):
        """Guarda todos los ajustes de ahora (códec, calidad, tasa, cuadros…) con ese nombre."""
        try:
            nuevo = save_user_preset(replace(self.export_preset(), name=nombre.strip(),
                                             description="Preset propio."))
        except ValueError as error:
            self._preset_msg.setText(str(error))
            return None
        self._fill_presets(nuevo.name)
        self._preset_changed(nuevo.name)
        self._preset_msg.setText(f"Guardado «{nuevo.name}».")
        return nuevo

    def delete_current(self) -> bool:
        nombre = self._preset.currentText()
        if QMessageBox.question(self, "Borrar preset",
                                f"¿Borrar el preset «{nombre}»? No se puede deshacer.",
                                QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return False
        if not delete_user_preset(nombre):
            return False
        self._fill_presets(DEFAULT_PRESET.name)
        self._preset_changed(DEFAULT_PRESET.name)
        self._preset_msg.setText(f"Borrado «{nombre}».")
        return True

    # --- lo que entrega ------------------------------------------------------------

    def preset(self):
        """El preset elegido, tal cual está guardado."""
        return by_name(self._preset.currentText())

    def export_preset(self):
        """El preset con todo lo que quedó en el diálogo: formato, códec, calidad, tamaño…"""
        elegido = self.preset()
        codec = self._codec.currentData() or elegido.codec
        ext = self._formato.currentData() or elegido.extension
        kbps = self._audio_kbps.currentData() or elegido.audio_kbps
        if codec in codecs.AUDIO_CODECS:
            return replace(elegido, kind=AUDIO_PRESET, codec=codec, extension=ext,
                           audio_kbps=kbps)

        hardware = elegido.hardware
        if self._hay_nvenc:
            # Un preset en «auto» se queda en «auto» mientras se acepte la tarjeta.
            if self._hardware.currentData() == "hardware":
                hardware = "auto" if elegido.hardware == "auto" else "hardware"
            else:
                hardware = "software"
        elif codec not in codecs.NVENC:
            hardware = "software" if codec in (codecs.PRORES, codecs.DNXHR, codecs.GIF) \
                else elegido.hardware

        corto, ancho, alto = elegido.short_side, elegido.width, elegido.height
        lado = self._resolucion.currentData()
        if lado:
            corto, ancho, alto = lado, None, None
        if codec == codecs.GIF and corto is None and not (ancho and alto):
            corto = 480

        con_tasa = self._modo_calidad.currentData() == "tasa" \
            and codec not in (codecs.PRORES, codecs.DNXHR, codecs.GIF)
        return replace(
            elegido, kind=VIDEO_PRESET, codec=codec, extension=ext, hardware=hardware,
            short_side=corto, width=ancho, height=alto, fps=self.fps(), quality=self.quality(),
            bitrate_mbps=round(self._bitrate.value(), 1) if con_tasa else None,
            audio_kbps=kbps)

    def output_path(self) -> Path | None:
        """La ruta de «Nombre de salida», o None si está vacía o se exporta por marcadores."""
        if self._por_marcadores:
            return None
        texto = self._salida.text().strip()
        if not texto:
            return None
        ruta = Path(texto).expanduser()
        if not ruta.is_absolute():
            # Una ruta relativa cuelga del proyecto (o de Videos), no de donde
            # se haya abierto el editor.
            ruta = (self._base_dir or Path.home() / "Videos") / ruta
        return codecs.con_extension(ruta, self._formato.currentData())

    def quality(self) -> str:
        return self._quality.currentText()

    def fps(self) -> float | None:
        return self._fps.currentData()

    def with_audio(self) -> bool:
        return self._audio.isChecked()

    def parallel(self) -> bool:
        return self._parallel.isEnabled() and self._parallel.isChecked()

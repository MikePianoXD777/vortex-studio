"""El panel Texto, como el de Premiere: pestañas Transcripción y Subtítulos.

**Transcripción**: la voz de la secuencia pasada a texto, local (whisper.cpp),
en párrafos por pausa o por pista. La palabra que suena se resalta mientras
reproduce; un clic en una palabra lleva el playhead ahí; el buscador
resalta las coincidencias. Seleccionar palabras y «Eliminar» corta ese
tramo de video y audio y cierra el hueco, en un solo paso del historial.

**Subtítulos**: se crean desde la transcripción con los límites que se
elijan (caracteres por línea, 1 o 2 líneas, duración mínima, separación) y
quedan como textos de subtítulo en una pista de texto. Abajo, la lista de
los que ya hay, con importar y exportar SRT.

El panel no toca el modelo directo: calcula con `model/transcript.py` y
manda los cambios por `MainWindow._run`, o sea por el historial.
"""

from __future__ import annotations

import bisect
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QDockWidget, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QProgressBar, QPushButton, QSpinBox, QStackedWidget, QTabWidget,
    QTextEdit, QVBoxLayout, QWidget,
)

from vortex_studio.media import transcribe
from vortex_studio.media.encoder import Cancelled
from vortex_studio.model import transcript as tr
from vortex_studio.model.overlays import Title
from vortex_studio.model.project import timecode
from vortex_studio.ui import theme
from vortex_studio.ui.settings import load_settings, save_settings

CURRENT = QColor("#ffffff")
CURRENT_TEXT = QColor("#0b0b0c")
MATCH = QColor("#5b4a12")
EMPTY_TEXT = ("Aquí aparece lo que se dice en tu video, escrito.\n\n"
              "Pulsa «Transcribir»: todo pasa en tu PC, sin internet. "
              "Después puedes buscar palabras, ir a cualquier frase con un clic, "
              "borrar texto para cortar el video y crear subtítulos.")


class TranscribeWorker(QObject):
    """Transcribe los archivos de uno en uno en un hilo, con progreso y cancelar."""

    progress = Signal(float, str)          # 0..1, nombre del archivo
    file_ready = Signal(object, object)    # ruta, Transcript
    failed = Signal(str)
    finished = Signal(bool)                # True si se canceló

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, paths, language: str, user_model, run=None) -> None:
        if self.busy:
            return
        self._cancel.clear()
        self._thread = threading.Thread(
            target=self._run, args=(list(paths), language, user_model, run or transcribe.transcribe_file),
            name="vortex-transcribir", daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    def shutdown(self, timeout: float = 0.5) -> None:
        """Cancela y espera lo justo para que muera el proceso de whisper (no congela la ventana)."""
        self._cancel.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _emit(self, signal, *args) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:
            pass            # la ventana se cerró mientras transcribía

    def _run(self, paths, language, user_model, run) -> None:
        cancelado = False
        total = max(1, len(paths))
        for n, ruta in enumerate(paths):
            def avance(hecho, tot, n=n, ruta=ruta) -> bool:
                self._emit(self.progress, (n + hecho / max(1, tot)) / total, Path(ruta).name)
                return not self._cancel.is_set()
            try:
                resultado = run(ruta, language=language, user_model=user_model,
                                progress=avance, cancel=self._cancel.is_set)
                self._emit(self.file_ready, ruta, resultado)
            except Cancelled:
                cancelado = True
                break
            except transcribe.TranscribeError as error:
                self._emit(self.failed, str(error))
                break
            except Exception as error:
                self._emit(self.failed, f"No se pudo transcribir {Path(ruta).name}: "
                                        f"{str(error) or type(error).__name__}")
                break
        self._emit(self.finished, cancelado)


class TranscriptView(QTextEdit):
    """El texto de la transcripción: solo lectura, con palabras que se pueden tocar."""

    word_clicked = Signal(int)
    paragraph_clicked = Signal(int)
    delete_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)
        self.setCursorWidth(0)
        self.word_spans: list[tuple[int, int]] = []       # (inicio, fin) de cada palabra
        self.header_spans: list[tuple[int, int, int]] = []  # inicio, fin, índice de párrafo
        self._starts: list[int] = []
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() + 1.5)
        self.setFont(font)
        self.setStyleSheet(f"QTextEdit {{ background: {theme.CAMPO}; border: 1px solid "
                           f"{theme.BORDE}; border-radius: 8px; padding: 8px; "
                           f"selection-background-color: #3b3b46; }}")

    def set_layout(self, texto: str, words, headers) -> None:
        self.setPlainText(texto)
        self.word_spans = words
        self._starts = [a for a, _ in words]
        self.header_spans = headers
        formato = QTextCharFormat()
        formato.setForeground(QColor(theme.TENUE))
        formato.setFontWeight(QFont.DemiBold)
        formato.setFontPointSize(max(8.0, self.font().pointSizeF() - 2))
        for a, b, _ in headers:
            cursor = QTextCursor(self.document())
            cursor.setPosition(a)
            cursor.setPosition(b, QTextCursor.KeepAnchor)
            cursor.setCharFormat(formato)
        cursor = self.textCursor()
        cursor.clearSelection()
        cursor.setPosition(0)
        self.setTextCursor(cursor)

    def word_at(self, pos: int) -> int:
        """El índice de la palabra en la posición del texto, o -1."""
        i = bisect.bisect_right(self._starts, pos) - 1
        if i >= 0 and self.word_spans[i][0] <= pos <= self.word_spans[i][1]:
            return i
        return -1

    def selected_words(self) -> list[int]:
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return []
        a, b = cursor.selectionStart(), cursor.selectionEnd()
        return [i for i, (s, e) in enumerate(self.word_spans) if e > a and s < b]

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if event.button() != Qt.LeftButton or self.textCursor().hasSelection():
            return
        pos = self.cursorForPosition(event.position().toPoint()).position()
        i = self.word_at(pos)
        if i >= 0:
            self.word_clicked.emit(i)
            return
        for a, b, p in self.header_spans:
            if a <= pos <= b:
                self.paragraph_clicked.emit(p)
                return

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.selected_words():
            self.delete_requested.emit()
            return
        super().keyPressEvent(event)


def _boton(texto: str, tip: str = "") -> QPushButton:
    b = QPushButton(texto)
    b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


class TextDock(QDockWidget):
    """El panel Texto. Se crea con la ventana y no hace nada mientras está oculto."""

    def __init__(self, window) -> None:
        super().__init__("Texto")
        self.setObjectName("texto")
        self.win = window
        self.transcripts: dict = {}          # ruta del archivo → Transcript
        self.words: list[tr.SeqWord] = []
        self._paragraphs: list[tr.Paragraph] = []
        self._word_start_times: list[float] = []
        self._signature = None
        self._current = -1
        self._matches: list[int] = []
        self._match_starts: list[int] = []
        self._match_at = -1
        self._busy_message = ""
        self.worker = TranscribeWorker(self)
        self.worker.progress.connect(self._on_progress)
        self.worker.file_ready.connect(self._on_file_ready)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_transcript_tab(), "Transcripción")
        self.tabs.addTab(self._build_subtitles_tab(), "Subtítulos")
        self.setWidget(self.tabs)

        # Mientras se ve, se vigila el playhead y los cambios de la secuencia;
        # oculto no calcula nada.
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._poll)
        self.visibilityChanged.connect(self._visibility)

    # --- construcción ------------------------------------------------------------------

    def _build_transcript_tab(self) -> QWidget:
        cuerpo = QWidget()
        col = QVBoxLayout(cuerpo)
        col.setContentsMargins(8, 8, 8, 8)
        col.setSpacing(8)

        fila = QHBoxLayout()
        self.transcribe_button = _boton("Transcribir", "Pasa la voz de la secuencia a texto "
                                        "(en tu PC, sin internet). Si seleccionas un clip, solo ese.")
        self.transcribe_button.clicked.connect(lambda: self.transcribe())
        self.language = QComboBox()
        for codigo, nombre in transcribe.LANGUAGES.items():
            self.language.addItem(nombre, codigo)
        guardado = load_settings().get("transcripcion_idioma", "auto")
        self.language.setCurrentIndex(max(0, self.language.findData(guardado)))
        self.language.currentIndexChanged.connect(
            lambda: save_settings({"transcripcion_idioma": self.language.currentData()}))
        self.language.setToolTip("Idioma que se habla. «Automático» lo detecta solo.")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar en la transcripción…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._search_changed)
        self.search.returnPressed.connect(lambda: self.find_next(1))
        self.match_label = QLabel("")
        self.match_label.setStyleSheet(f"color: {theme.TENUE};")
        previo = _boton("‹", "Coincidencia anterior")
        previo.setFixedWidth(28)
        previo.clicked.connect(lambda: self.find_next(-1))
        siguiente = _boton("›", "Siguiente coincidencia")
        siguiente.setFixedWidth(28)
        siguiente.clicked.connect(lambda: self.find_next(1))
        # Transcribir e idioma arriba y la búsqueda abajo: en una sola fila el
        # panel pedía ~370 px de mínimo y empujaba la ventana en el espacio Gráficos.
        fila.addWidget(self.transcribe_button)
        fila.addWidget(self.language, 1)
        col.addLayout(fila)
        busqueda = QHBoxLayout()
        busqueda.addWidget(self.search, 1)
        busqueda.addWidget(self.match_label)
        busqueda.addWidget(previo)
        busqueda.addWidget(siguiente)
        col.addLayout(busqueda)

        self.progress_row = QWidget()
        pf = QHBoxLayout(self.progress_row)
        pf.setContentsMargins(0, 0, 0, 0)
        self.progress_label = QLabel("")
        self.progress_label.setStyleSheet(f"color: {theme.TENUE};")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.cancel_button = _boton("Cancelar")
        self.cancel_button.clicked.connect(self.worker.cancel)
        pf.addWidget(self.progress_label)
        pf.addWidget(self.progress_bar, 1)
        pf.addWidget(self.cancel_button)
        self.progress_row.hide()
        col.addWidget(self.progress_row)

        self.stack = QStackedWidget()
        self.empty = QLabel(EMPTY_TEXT)
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet(f"color: {theme.TENUE}; padding: 24px;")
        self.view = TranscriptView()
        self.view.word_clicked.connect(self._word_clicked)
        self.view.paragraph_clicked.connect(self._paragraph_clicked)
        self.view.delete_requested.connect(self.delete_selection)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.view)
        col.addWidget(self.stack, 1)

        edicion = QHBoxLayout()
        self.delete_button = _boton("Eliminar", "Corta lo seleccionado del video y del audio "
                                    "y cierra el hueco (Supr). Se deshace con Ctrl+Z.")
        self.delete_button.clicked.connect(self.delete_selection)
        self.pauses_button = _boton("Quitar pausas", "Acorta las pausas largas de la voz")
        self.pauses_button.clicked.connect(lambda: self.remove_pauses())
        self.pause_min = QDoubleSpinBox()
        self.pause_min.setRange(0.2, 10.0)
        self.pause_min.setSingleStep(0.1)
        self.pause_min.setValue(0.6)
        self.pause_min.setSuffix(" s")
        self.pause_min.setToolTip("Se quitan las pausas más largas que esto "
                                  "(quedan 0.25 s de respiro).")
        self.fillers_button = _boton("Quitar muletillas", "Quita «eh», «mmm», «o sea» y los "
                                     "«este» que se arrastran")
        self.fillers_button.clicked.connect(lambda: self.remove_fillers())
        # Dos filas y no una: en una sola pedía ~530 px de ancho mínimo, y como
        # el mínimo del panel es el de su contenido, en pantallas de 1920 con
        # fuentes un poco más anchas empujaba la ventana fuera de la pantalla.
        edicion.addWidget(self.delete_button)
        edicion.addStretch(1)
        edicion.addWidget(self.fillers_button)
        col.addLayout(edicion)
        pausas = QHBoxLayout()
        pausas.addWidget(QLabel("Pausas de más de"))
        pausas.addWidget(self.pause_min)
        pausas.addStretch(1)
        pausas.addWidget(self.pauses_button)
        col.addLayout(pausas)
        return cuerpo

    def _build_subtitles_tab(self) -> QWidget:
        cuerpo = QWidget()
        col = QVBoxLayout(cuerpo)
        col.setContentsMargins(8, 8, 8, 8)
        col.setSpacing(8)

        def spin(minimo, maximo, valor, sufijo="", tip="") -> QSpinBox:
            s = QSpinBox()
            s.setRange(minimo, maximo)
            s.setValue(valor)
            s.setSuffix(sufijo)
            s.setToolTip(tip)
            return s

        def dspin(minimo, maximo, valor, paso, sufijo, tip) -> QDoubleSpinBox:
            s = QDoubleSpinBox()
            s.setRange(minimo, maximo)
            s.setSingleStep(paso)
            s.setValue(valor)
            s.setSuffix(sufijo)
            s.setToolTip(tip)
            return s

        self.sub_chars = spin(10, 80, 42, " caracteres", "Máximo de letras por línea")
        self.sub_lines = QComboBox()
        self.sub_lines.addItem("2 líneas", 2)
        self.sub_lines.addItem("1 línea", 1)
        self.sub_min = dspin(0.2, 5.0, 1.0, 0.1, " s", "Un subtítulo no dura menos que esto")
        self.sub_gap = dspin(0.0, 1.0, 0.08, 0.02, " s", "Separación mínima entre subtítulos")

        for texto, control in (("Por línea", self.sub_chars), ("Líneas", self.sub_lines),
                               ("Duración mínima", self.sub_min), ("Separación", self.sub_gap)):
            fila = QHBoxLayout()
            etiqueta = QLabel(texto)
            etiqueta.setStyleSheet(f"color: {theme.TENUE};")
            fila.addWidget(etiqueta, 1)
            fila.addWidget(control)
            col.addLayout(fila)

        self.create_button = _boton("Crear subtítulos desde la transcripción",
                                    "Con palabras seleccionadas, solo de ellas; si no, de todo.")
        self.create_button.clicked.connect(lambda: self.create_subtitles())
        col.addWidget(self.create_button)

        etiqueta = QLabel("En la secuencia")
        etiqueta.setStyleSheet(f"color: {theme.TENUE}; padding-top: 6px;")
        col.addWidget(etiqueta)
        self.sub_list = QListWidget()
        self.sub_list.itemClicked.connect(self._subtitle_clicked)
        col.addWidget(self.sub_list, 1)

        fila = QHBoxLayout()
        importar = _boton("Importar SRT/VTT…")
        importar.clicked.connect(lambda: self.win.import_subtitles())
        exportar = _boton("Exportar SRT/VTT…")
        exportar.clicked.connect(lambda: self.win.export_subtitles())
        fila.addWidget(importar)
        fila.addWidget(exportar)
        col.addLayout(fila)
        return cuerpo

    # --- vida ---------------------------------------------------------------------------

    def _visibility(self, visible: bool) -> None:
        if visible:
            self._signature = None
            self._timer.start()
            self.refresh()
        else:
            self._timer.stop()

    def _poll(self) -> None:
        if self._signature != self._current_signature():
            self.refresh()
        self._highlight(self.win.timeline.playhead)

    def _current_signature(self):
        seq = self.win.sequence
        clips = tuple((id(c), c.start, c.duration, c.in_point, c.speed)
                      for c in tr.transcribable_clips(seq))
        return (id(seq), clips, tuple(sorted(str(k) for k in self.transcripts)),
                tuple((id(t), t.start, t.duration, t.text)
                      for p in seq.text_tracks() for t in p.clips))

    # --- datos --------------------------------------------------------------------------

    def set_transcript(self, source, transcript) -> None:
        """Entrega una transcripción ya hecha (la del hilo, o la de una prueba)."""
        self.transcripts[Path(source)] = transcript
        self.refresh()

    def refresh(self) -> None:
        """Vuelve a armar el texto con lo que hay ahora en la secuencia."""
        seq = self.win.sequence
        self._signature = self._current_signature()
        self.words = tr.sequence_words(seq, self.transcripts)
        self._word_start_times = [w.start for w in self.words]
        self._paragraphs = tr.paragraphs(self.words)
        partes: list[str] = []
        palabras: list[tuple[int, int]] = []
        cabeceras: list[tuple[int, int, int]] = []
        pos = 0
        fps = seq.fps
        for p, par in enumerate(self._paragraphs):
            cab = timecode(par.start, fps)[:-3] if fps else f"{par.start:.1f}"
            cab = cab if not par.speaker else f"{cab}  ·  {par.speaker}"
            partes.append(cab + "\n")
            cabeceras.append((pos, pos + len(cab), p))
            pos += len(cab) + 1
            for w in par.words:
                palabras.append((pos, pos + len(w.text)))
                partes.append(w.text + " ")
                pos += len(w.text) + 1
            partes.append("\n\n")
            pos += 2
        self.view.set_layout("".join(partes), palabras, cabeceras)
        self.stack.setCurrentIndex(1 if self.words else 0)
        self._current = -1
        self._rebuild_subtitle_list()
        self._search_changed(self.search.text())
        self._highlight(self.win.timeline.playhead)
        con_voz = bool(self.words)
        for b in (self.delete_button, self.pauses_button, self.fillers_button,
                  self.create_button):
            b.setEnabled(con_voz)

    def _rebuild_subtitle_list(self) -> None:
        self.sub_list.clear()
        textos = sorted((t for p in self.win.sequence.text_tracks() if p.enabled
                         for t in p.clips if isinstance(t, Title) and t.text.strip()),
                        key=lambda t: t.start)
        fps = self.win.sequence.fps
        for t in textos:
            item = QListWidgetItem(f"{timecode(t.start, fps)[:-3]}   {t.text.replace(chr(10), ' / ')}")
            item.setData(Qt.UserRole, t.start)
            self.sub_list.addItem(item)

    # --- transcribir --------------------------------------------------------------------

    def _targets(self) -> list:
        """El archivo del clip seleccionado, o todos los que suenan en la secuencia."""
        from vortex_studio.model.project import Clip, NestedClip

        sel = self.win.timeline.selected
        if isinstance(sel, Clip) and not isinstance(sel, NestedClip):
            return [sel.source]
        return tr.used_sources(self.win.sequence)

    def transcribe(self, language: str | None = None, run=None) -> bool:
        """Empieza a transcribir en segundo plano. Devuelve False si no se pudo empezar.

        `run` (para pruebas) reemplaza a `transcribe_file`.
        """
        if self.worker.busy:
            return False
        modelo = load_settings().get("whisper_modelo")
        if run is None:
            estado = transcribe.availability(modelo)
            if not estado.ok:
                self._show_notice(estado.message)
                return False
        destinos = self._targets()
        if not destinos:
            self._show_notice("No hay audio que transcribir: pon un clip con voz en la "
                              "secuencia (o selecciónalo) y vuelve a intentarlo.")
            return False
        self.show()
        self.raise_()
        self.tabs.setCurrentIndex(0)
        self.transcribe_button.setEnabled(False)
        self.progress_row.show()
        self.progress_bar.setValue(0)
        self.progress_label.setText("Preparando…")
        self.worker.start(destinos, language or self.language.currentData() or "auto",
                          modelo, run)
        return True

    def _show_notice(self, texto: str, show: bool = True) -> None:
        """Aviso en el panel y en la barra. Si el usuario lo cerró mientras trabajaba, no se reabre."""
        self.empty.setText(texto)
        if not self.words:
            self.stack.setCurrentIndex(0)
        self.win.statusBar().showMessage(texto.split(". ")[0] + ".", 8000)
        if show:
            self.show()
            self.raise_()

    def _on_progress(self, fraccion: float, nombre: str) -> None:
        self.progress_bar.setValue(int(fraccion * 100))
        self.progress_label.setText(f"Transcribiendo {nombre}… {int(fraccion * 100)} %")

    def _on_file_ready(self, ruta, resultado) -> None:
        self.transcripts[Path(ruta)] = resultado
        self.refresh()

    def _on_failed(self, mensaje: str) -> None:
        self._show_notice(mensaje, show=False)

    def _on_finished(self, cancelado: bool) -> None:
        self.progress_row.hide()
        self.transcribe_button.setEnabled(True)
        if cancelado:
            self.win.statusBar().showMessage("Transcripción cancelada.", 4000)
        elif self.words:
            self.win.statusBar().showMessage(f"Transcripción lista: {len(self.words)} palabras.",
                                             5000)
        elif self.transcripts:
            self._show_notice("No se oyó ninguna palabra en ese audio. Si hay voz, prueba "
                              "eligiendo el idioma en vez de «Automático».", show=False)

    # --- resaltado, clic y búsqueda -------------------------------------------------------

    def current_word_index(self, t: float) -> int:
        """La palabra que suena en `t`: la última que empezó, mientras no pase de ella."""
        i = bisect.bisect_right(self._word_start_times, t + 1e-6) - 1
        if i < 0:
            return -1
        w = self.words[i]
        return i if t <= w.end + 0.35 else -1

    def _highlight(self, t: float) -> None:
        i = self.current_word_index(t)
        if i == self._current:
            return
        self._current = i
        self._paint(scroll=i >= 0)

    def _paint(self, scroll: bool = False) -> None:
        extras = [self._extra(m, QColor(MATCH), None) for m in self._matches]
        if 0 <= self._current < len(self.view.word_spans):
            extras.append(self._extra(self._current, CURRENT, CURRENT_TEXT))
        self.view.setExtraSelections(extras)
        if scroll and 0 <= self._current < len(self.view.word_spans):
            # Sin tocar el cursor: así no se pierde lo que el usuario está seleccionando.
            cursor = QTextCursor(self.view.document())
            cursor.setPosition(self.view.word_spans[self._current][0])
            y = self.view.cursorRect(cursor).center().y()
            alto = self.view.viewport().height()
            if y < alto * 0.15 or y > alto * 0.8:
                barra = self.view.verticalScrollBar()
                barra.setValue(barra.value() + y - alto // 3)

    def _extra(self, palabra: int, fondo: QColor, texto: QColor | None):
        sel = QTextEdit.ExtraSelection()
        cursor = QTextCursor(self.view.document())
        a, b = self.view.word_spans[palabra]
        cursor.setPosition(a)
        cursor.setPosition(b, QTextCursor.KeepAnchor)
        sel.cursor = cursor
        sel.format.setBackground(fondo)
        if texto is not None:
            sel.format.setForeground(texto)
        return sel

    def _word_clicked(self, i: int) -> None:
        if 0 <= i < len(self.words):
            self.win._seek(self.words[i].start)

    def _paragraph_clicked(self, p: int) -> None:
        if 0 <= p < len(self._paragraphs):
            self.win._seek(self._paragraphs[p].start)

    def _search_changed(self, texto: str) -> None:
        consulta = [q for q in (tr.normalized(x) for x in texto.split()) if q]
        self._match_starts = []
        self._match_at = -1
        if consulta and self.words:
            normas = [tr.normalized(w.text) for w in self.words]
            n = len(consulta)
            self._match_starts = [i for i in range(len(normas) - n + 1)
                                  if all(consulta[k] in normas[i + k] for k in range(n))]
        n = len(consulta)
        self._matches = [i + k for i in self._match_starts for k in range(n)]
        total = len(self._match_starts)
        self.match_label.setText("" if not consulta else
                                 (f"{total} coincidencia{'s' if total != 1 else ''}"
                                  if total else "Sin resultados"))
        self._paint()

    def find_next(self, direccion: int = 1) -> int:
        """Salta a la siguiente (o anterior) coincidencia; devuelve su palabra o -1."""
        inicios = self._match_starts
        if not inicios or not self.search.text().strip():
            return -1
        self._match_at = (self._match_at + direccion) % len(inicios)
        i = inicios[self._match_at]
        self.match_label.setText(f"{self._match_at + 1} de {len(inicios)}")
        self.win._seek(self.words[i].start)
        return i

    # --- editar por texto ------------------------------------------------------------------

    def selected_indices(self) -> list[int]:
        return self.view.selected_words()

    def _cut(self, ranges, nombre: str, vacio: str) -> int:
        if not ranges:
            self.win.statusBar().showMessage(vacio, 5000)
            return 0
        comando = tr.CutWords(ranges=ranges, name=nombre)
        if not self.win._run(comando):
            if comando.blocked:
                self.win.statusBar().showMessage(
                    f"{comando.blocked} está bloqueada: desbloquéala para cortar video y "
                    "audio juntos.", 7000)
            else:
                self.win.statusBar().showMessage("No se pudo cortar lo seleccionado.", 5000)
            return 0
        self.win._fit_zoom()
        self.refresh()
        self.win.statusBar().showMessage(
            f"{nombre}: {comando.count} corte{'s' if comando.count != 1 else ''} "
            f"({comando.removed:.1f} s menos).", 6000)
        return comando.count

    def delete_words(self, indices) -> int:
        """Corta esas palabras (por índice) de video y audio, cerrando el hueco."""
        return self._cut(tr.word_ranges(self.words, indices), "Eliminar del texto",
                         "Selecciona en la transcripción lo que quieres quitar.")

    def delete_selection(self) -> int:
        return self.delete_words(self.selected_indices())

    def remove_pauses(self, min_gap: float | None = None, keep: float = 0.25) -> int:
        gap = self.pause_min.value() if min_gap is None else min_gap
        return self._cut(tr.pause_ranges(self.words, gap, keep), "Quitar pausas",
                         f"No hay pausas de más de {gap:g} s.")

    def remove_fillers(self) -> int:
        return self._cut(tr.word_ranges(self.words, tr.filler_indices(self.words)),
                         "Quitar muletillas", "No se encontraron muletillas.")

    # --- subtítulos ------------------------------------------------------------------------

    def subtitle_options(self) -> tr.SubtitleOptions:
        return tr.SubtitleOptions(max_chars=self.sub_chars.value(),
                                  lines=int(self.sub_lines.currentData()),
                                  min_duration=self.sub_min.value(), gap=self.sub_gap.value())

    def create_subtitles(self) -> int:
        """Crea los subtítulos de la selección, o de toda la transcripción."""
        indices = self.selected_indices()
        palabras = [self.words[i] for i in indices] if indices else self.words
        cues = tr.make_cues(palabras, self.subtitle_options())
        if not cues:
            self.win.statusBar().showMessage("Primero transcribe el audio.", 5000)
            return 0
        comando = tr.AddSubtitles(cues=cues)
        if not self.win._run(comando):
            return 0
        self.win._fit_zoom()
        self.refresh()
        self.tabs.setCurrentIndex(1)
        self.win.statusBar().showMessage(
            f"{len(cues)} subtítulos en {comando.track.name}.", 5000)
        return len(cues)

    def _subtitle_clicked(self, item) -> None:
        self.win._seek(float(item.data(Qt.UserRole)))

"""Voz a texto, todo local: `whisper-cli` (whisper.cpp) con marcas de tiempo por palabra.

Premiere manda el audio a la nube de Adobe; aquí nada sale de la PC. El
trabajo son cuatro pasos:

1. sacar el audio del archivo a un WAV de 16 kHz mono (lo que pide whisper),
   con PyAV, sin depender de que `ffmpeg` esté instalado;
2. correr `whisper-cli` con `-ojf` (JSON completo, con los tokens) y `-ml 1`:
   sin `-ml` whisper.cpp no calcula los tiempos de cada token;
3. leer el JSON y juntar los tokens en **palabras** con inicio y fin (un
   token que empieza con espacio abre una palabra nueva; los demás se le
   pegan);
4. guardar el resultado en caché, porque transcribir una hora de plática
   son minutos y abrir el proyecto otra vez no debe repetirlos.

Los tiempos de aquí son **del archivo**. Pasarlos a la línea de tiempo (con
velocidad, recortes y varios clips) es de `model/transcript.py`, que lo
recalcula siempre desde los clips: así sobrevive a cortar, deshacer y mover.

Sin Qt. Si falta `whisper-cli` o el modelo, `availability()` dice qué
falta, en español y con lo que hay que hacer, y nada se rompe.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import queue
import shutil
import subprocess
import tempfile
import threading
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from vortex_studio.media.encoder import Cancelled

SAMPLE_RATE = 16000
MODEL_EXTENSION = ".bin"
# Hilos de whisper: los que pide `-t`. Pocos, para no ocupar la PC entera
# mientras se sigue editando.
DEFAULT_THREADS = 4
LANGUAGES = {"auto": "Automático", "es": "Español", "en": "English", "pt": "Português",
             "fr": "Français", "it": "Italiano", "de": "Deutsch"}

_ESPECIAL = re.compile(r"^\[_.*_\]$")           # [_BEG_], [_TT_150]…
_ANOTACION = re.compile(r"^[\[(♪*].*[\])♪*]$")  # [Música], (aplausos), ♪
_PROGRESO = re.compile(r"progress\s*=\s*(\d+)\s*%")


class TranscribeError(Exception):
    """Algo salió mal al transcribir; el mensaje ya está listo para mostrarse."""


class TranscribeUnavailable(TranscribeError):
    """Falta `whisper-cli` o el modelo."""


# --- datos ---------------------------------------------------------------------------------

@dataclass
class Word:
    text: str
    start: float          # segundos del archivo
    end: float
    prob: float = 1.0


@dataclass
class Segment:
    text: str
    start: float
    end: float


@dataclass
class Transcript:
    source: str = ""
    language: str = ""
    model: str = ""
    words: list[Word] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    _starts: list | None = field(default=None, repr=False, compare=False)

    def starts(self) -> list[float]:
        """Los inicios de las palabras, para buscar por tiempo con `bisect`."""
        if self._starts is None or len(self._starts) != len(self.words):
            self._starts = [w.start for w in self.words]
        return self._starts

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    def to_dict(self) -> dict:
        return {"version": 1, "source": self.source, "language": self.language,
                "model": self.model,
                "words": [[w.text, w.start, w.end, w.prob] for w in self.words],
                "segments": [[s.text, s.start, s.end] for s in self.segments]}

    @classmethod
    def from_dict(cls, d: dict) -> "Transcript":
        return cls(source=str(d.get("source", "")), language=str(d.get("language", "")),
                   model=str(d.get("model", "")),
                   words=[Word(str(t), float(a), float(b), float(p)) for t, a, b, p in d["words"]],
                   segments=[Segment(str(t), float(a), float(b)) for t, a, b in d["segments"]])


# --- leer el JSON de whisper ---------------------------------------------------------------

def _ms(entrada: dict) -> tuple[float, float]:
    return float(entrada.get("offsets", {}).get("from", 0)) / 1000.0, \
        float(entrada.get("offsets", {}).get("to", 0)) / 1000.0


def parse_whisper_json(datos, source: str = "", model: str = "") -> Transcript:
    """Lee lo que escribe `whisper-cli -ojf`: texto, ruta de un archivo o el dict.

    Los tokens especiales (`[_BEG_]`, `[_TT_150]`) y las anotaciones que
    whisper inventa en los silencios (`[Música]`, `(aplausos)`, `♪`) no son
    palabras de nadie: se quitan, o la transcripción se llenaría de ruido.
    """
    if isinstance(datos, Path) or (isinstance(datos, str) and not datos.lstrip().startswith("{")):
        datos = Path(datos).read_text(encoding="utf-8")
    if isinstance(datos, (str, bytes)):
        datos = json.loads(datos)

    resultado = Transcript(source=str(source), model=model,
                           language=str(datos.get("result", {}).get("language", "")))
    actual: list | None = None            # [texto, inicio, fin, suma_prob, n_tokens]

    def cerrar() -> None:
        nonlocal actual
        if actual is not None:
            texto = actual[0].strip()
            if texto and not _ANOTACION.match(texto) and not texto == "…":
                resultado.words.append(Word(texto, round(actual[1], 3),
                                            round(max(actual[2], actual[1]), 3),
                                            actual[3] / max(1, actual[4])))
        actual = None

    for segmento in datos.get("transcription", []):
        for token in segmento.get("tokens", []):
            texto = str(token.get("text", ""))
            if _ESPECIAL.match(texto.strip()) or not texto.strip():
                continue
            inicio, fin = _ms(token)
            prob = float(token.get("p", 1.0))
            if actual is None or texto[0].isspace():
                cerrar()
                actual = [texto, inicio, fin, prob, 1]
            else:
                actual[0] += texto
                actual[2] = max(actual[2], fin)
                actual[3] += prob
                actual[4] += 1
        cerrar()    # con `-ml 1 -sow` cada segmento es una palabra; sin eso, una frase

        texto = str(segmento.get("text", "")).strip()
        a, b = _ms(segmento)
        if texto and not _ANOTACION.match(texto):
            resultado.segments.append(Segment(texto, a, b))
    cerrar()
    return resultado


# --- qué hay en la PC ----------------------------------------------------------------------

@dataclass
class Availability:
    ok: bool
    whisper: str | None
    model: Path | None
    message: str = ""


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def model_candidates(user_model: str | os.PathLike | None = None) -> list[Path]:
    """Dónde se busca el modelo, en orden: el del usuario, el propio y el de Miku."""
    lista: list[Path] = []
    if user_model:
        lista.append(Path(user_model).expanduser())
    for carpeta in (data_home() / "vortex-studio" / "whisper",
                    data_home() / "vortex" / "miku" / "oido"):
        try:
            lista.extend(sorted(carpeta.glob(f"*{MODEL_EXTENSION}")))
        except OSError:
            pass
    return lista


def find_model(user_model: str | os.PathLike | None = None) -> Path | None:
    for ruta in model_candidates(user_model):
        try:
            if ruta.is_file():
                return ruta
        except OSError:
            continue
    return None


def find_whisper() -> str | None:
    return shutil.which("whisper-cli")


def availability(user_model: str | os.PathLike | None = None) -> Availability:
    """¿Se puede transcribir? Si no, qué falta y cómo arreglarlo."""
    whisper, modelo = find_whisper(), find_model(user_model)
    if whisper and modelo:
        return Availability(True, whisper, modelo)
    faltan = []
    if not whisper:
        faltan.append("el programa «whisper-cli» (paquete whisper.cpp; en Arch: "
                      "«sudo pacman -S whisper.cpp»)")
    if not modelo:
        faltan.append("un modelo de voz «.bin» (por ejemplo ggml-small.bin): ponlo en "
                      "~/.local/share/vortex-studio/whisper/ o elígelo en los ajustes")
    return Availability(False, whisper, modelo,
                        "Para pasar la voz a texto en tu PC falta " + " y ".join(faltan)
                        + ". Todo se queda en tu equipo: nada se manda a internet.")


# --- audio ---------------------------------------------------------------------------------

def extract_wav(path: str | os.PathLike, out: str | os.PathLike, start: float = 0.0,
                duration: float | None = None,
                progress: Callable[[int, int], bool] | None = None) -> float:
    """Escribe el audio de `path` como WAV 16 kHz mono de 16 bits; devuelve cuántos segundos son.

    `start` y `duration` en segundos del archivo. `progress(hecho, total)`
    puede devolver False para cancelar.
    """
    import av

    muestras: list[np.ndarray] = []
    primero: float | None = None
    try:
        contenedor = av.open(str(path))
    except Exception as error:
        raise TranscribeError(f"No se pudo abrir {Path(path).name}: {error}") from error
    with contenedor:
        flujo = next((s for s in contenedor.streams if s.type == "audio"), None)
        if flujo is None:
            raise TranscribeError(f"{Path(path).name} no tiene audio que transcribir.")
        total = float(contenedor.duration / 1_000_000) if contenedor.duration else 0.0
        if start > 0:
            try:
                contenedor.seek(int(start * 1_000_000))
            except Exception:
                pass
        fin = start + duration if duration is not None else float("inf")
        remuestreo = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        t_cuadro = start
        for cuadro in contenedor.decode(flujo):
            if cuadro.time is not None:
                t_cuadro = float(cuadro.time)
            if primero is None:
                primero = t_cuadro
            if t_cuadro >= fin:
                break
            for salida in remuestreo.resample(cuadro):
                muestras.append(salida.to_ndarray().reshape(-1))
            if progress and total and not progress(int(min(t_cuadro, total) * 100),
                                                    int(total * 100)):
                raise Cancelled()
        for salida in remuestreo.resample(None) or []:
            muestras.append(salida.to_ndarray().reshape(-1))
    if not muestras:
        raise TranscribeError(f"No se encontró audio en {Path(path).name}.")
    datos = np.concatenate(muestras).astype(np.int16)
    # El seek cae en el cuadro de antes: se recorta lo que sobra al inicio.
    if start > 0 and primero is not None and primero < start:
        datos = datos[int(round((start - primero) * SAMPLE_RATE)):]
    if duration is not None:
        datos = datos[:int(round(duration * SAMPLE_RATE))]
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(datos.tobytes())
    return len(datos) / SAMPLE_RATE


# --- whisper -------------------------------------------------------------------------------

def whisper_command(whisper: str, model: Path, wav: Path, out_base: Path,
                    language: str = "auto", threads: int = DEFAULT_THREADS,
                    gpu: bool = False) -> list[str]:
    """La línea de comando. Sin GPU por omisión: la tarjeta es de lo que se está editando
    (y, en esta PC, de Miku)."""
    orden = [whisper, "-m", str(model), "-f", str(wav), "-l", language or "auto",
             "-t", str(max(1, int(threads))), "-ojf", "-ml", "1", "-sow", "-pp",
             "-of", str(out_base)]
    if not gpu:
        orden.append("-ng")
    return orden


def run_whisper(command: list[str], out_base: Path,
                progress: Callable[[int, int], bool] | None = None,
                cancel: Callable[[], bool] | None = None) -> dict:
    """Corre whisper y devuelve el JSON. Cancelar (`progress` → False o `cancel()`) mata el proceso."""
    try:
        proceso = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   text=True, bufsize=1)
    except OSError as error:
        raise TranscribeUnavailable(f"No se pudo iniciar whisper-cli: {error}") from error
    cola: list[str] = []
    lineas: queue.Queue = queue.Queue()

    def leer() -> None:
        # Un hilo aparte: `readline` puede quedarse esperando una línea sin
        # fin, y con eso Cancelar no se atendería nunca.
        try:
            for linea in proceso.stderr:
                lineas.put(linea)
        except (OSError, ValueError):
            pass
        lineas.put(None)

    lector = threading.Thread(target=leer, name="vortex-whisper-lector", daemon=True)
    lector.start()
    try:
        while True:
            if cancel and cancel():
                raise Cancelled()
            try:
                linea = lineas.get(timeout=0.1)
            except queue.Empty:
                continue
            if linea is None:
                break
            cola.append(linea.rstrip())
            del cola[:-30]
            m = _PROGRESO.search(linea)
            if m and progress and not progress(int(m.group(1)), 100):
                raise Cancelled()
        proceso.wait()
    except BaseException:
        proceso.kill()
        proceso.wait()
        raise
    ruta = Path(f"{out_base}.json")
    if proceso.returncode != 0 or not ruta.is_file():
        detalle = next((l for l in reversed(cola) if "error" in l.lower()), cola[-1] if cola else "")
        raise TranscribeError(f"whisper-cli no pudo transcribir (código {proceso.returncode}). "
                              f"{detalle}".strip())
    return json.loads(ruta.read_text(encoding="utf-8"))


# --- caché ---------------------------------------------------------------------------------

def cache_path(path: str | os.PathLike, model: Path, language: str,
               cache_dir: Path | None = None) -> Path:
    from vortex_studio.media.waveform import cache_dir as carpeta_cache

    base = Path(cache_dir) if cache_dir is not None else carpeta_cache() / "transcripciones"
    try:
        info = Path(path).stat()
        firma = f"{Path(path).resolve()}|{info.st_mtime_ns}|{info.st_size}"
    except OSError:
        firma = str(path)
    firma += f"|{Path(model).name}|{language}"
    return base / (hashlib.sha1(firma.encode()).hexdigest()[:20] + ".json")


def transcribe_file(path: str | os.PathLike, language: str = "auto",
                    user_model: str | os.PathLike | None = None,
                    threads: int = DEFAULT_THREADS,
                    progress: Callable[[int, int], bool] | None = None,
                    cache_dir: Path | None = None, use_cache: bool = True,
                    gpu: bool = False,
                    cancel: Callable[[], bool] | None = None) -> Transcript:
    """Transcribe todo el audio del archivo. `progress(hecho, total)` → False cancela.

    El avance va de 0 a 100: el primer 10 % es sacar el audio y el resto
    es whisper.
    """
    estado = availability(user_model)
    if not estado.ok:
        raise TranscribeUnavailable(estado.message)
    ruta_cache = cache_path(path, estado.model, language, cache_dir)
    if use_cache and ruta_cache.is_file():
        try:
            leido = Transcript.from_dict(json.loads(ruta_cache.read_text(encoding="utf-8")))
            leido.source = str(path)
            if progress:
                progress(100, 100)
            return leido
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def parte(base: int, ancho: int):
        if progress is None:
            return None
        return lambda hecho, total: progress(base + int(ancho * max(0, hecho) / max(1, total)), 100)

    with tempfile.TemporaryDirectory(prefix="vortex-voz-") as carpeta:
        carpeta = Path(carpeta)
        wav = carpeta / "audio.wav"
        extract_wav(path, wav, progress=parte(0, 10))
        orden = whisper_command(estado.whisper, estado.model, wav, carpeta / "salida",
                                language, threads, gpu)
        datos = run_whisper(orden, carpeta / "salida", parte(10, 90), cancel)
    resultado = parse_whisper_json(datos, source=str(path), model=estado.model.name)
    if use_cache:
        try:
            ruta_cache.parent.mkdir(parents=True, exist_ok=True)
            ruta_cache.write_text(json.dumps(resultado.to_dict(), ensure_ascii=False),
                                  encoding="utf-8")
        except OSError:
            pass        # sin caché solo tarda más la próxima vez
    if progress:
        progress(100, 100)
    return resultado

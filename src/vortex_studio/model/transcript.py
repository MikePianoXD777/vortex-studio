"""La transcripción sobre la línea de tiempo: editar por texto y crear subtítulos.

`media/transcribe.py` entrega palabras con tiempos **del archivo**. Aquí se
pasan a tiempos **de la secuencia** y se calculan cada vez desde los clips,
no se guardan: así cortar, mover, cambiar la velocidad o deshacer nunca las
deja desfasadas, y una palabra cuyo tramo ya se cortó simplemente deja de
salir. (Si el mismo tramo del archivo se usa dos veces, sale dos veces.)

Lo que se puede hacer con ellas, como en el panel Texto de Premiere:

- **Eliminar palabras**: cortar ese tramo de video y audio y cerrar el
  hueco, en una sola entrada del historial (`CutWords`);
- **Quitar pausas** y **quitar muletillas** (eh, mmm, o sea…): lo mismo,
  pero eligiendo las palabras o los silencios solo;
- **Crear subtítulos**: agrupar las palabras en líneas que se leen
  cómodas (`make_cues`) y ponerlas como textos de subtítulo (`AddSubtitles`).

Python puro, sin Qt.
"""

from __future__ import annotations

import bisect
import re
import unicodedata
from dataclasses import dataclass, field

from vortex_studio.media.transcribe import Transcript
from vortex_studio.model import timeremap
from vortex_studio.model.commands import Command
from vortex_studio.model.cuts import CutRanges
from vortex_studio.model.overlays import ANCHORS, Title
from vortex_studio.model.project import Clip, NestedClip, Sequence, Track
from vortex_studio.model.subtitles import Cue

END_MARKS = (".", "?", "!", "…")
CLAUSE_MARKS = (",", ";", ":")


@dataclass(eq=False)
class SeqWord:
    """Una palabra ya puesta en la línea de tiempo."""

    text: str
    start: float          # segundos de la secuencia
    end: float
    clip: Clip            # el clip de audio de donde sale
    track: str = ""
    index: int = 0        # lugar en la lista ordenada (lo pone `sequence_words`)
    # Pedazos de la palabra que caen en un clip vecino (cuando el corte entre
    # dos clips la parte): `[(clip, inicio, fin)]`. Al borrarla se cortan también.
    spill: list = field(default_factory=list)
    _file: tuple = field(default=(0.0, 0.0), repr=False)   # tramo de archivo del clip dueño

    @property
    def duration(self) -> float:
        return self.end - self.start


def transcribable_clips(sequence: Sequence) -> list[Clip]:
    """Los clips de audio de archivo que suenan. Los remapeados no: no hay cuenta confiable."""
    salida = []
    for pista in sequence.audible_tracks():
        for clip in pista.clips:
            if (isinstance(clip, Clip) and not isinstance(clip, NestedClip)
                    and not timeremap.is_remapped(clip) and clip.speed > 0):
                salida.append(clip)
    return salida


def used_sources(sequence: Sequence) -> list:
    """Los archivos que suenan en la secuencia, sin repetir y en orden de aparición."""
    vistos, salida = set(), []
    for clip in sorted(transcribable_clips(sequence), key=lambda c: c.start):
        if clip.source not in vistos:
            vistos.add(clip.source)
            salida.append(clip.source)
    return salida


def file_to_sequence(clip: Clip, t: float) -> float:
    """Un tiempo del archivo pasado a la secuencia, con recorte y velocidad."""
    return clip.start + (t - clip.in_point) / clip.speed


def sequence_words(sequence: Sequence, transcripts: dict) -> list[SeqWord]:
    """Las palabras de todos los clips de audio, en tiempos de la secuencia y ordenadas.

    `transcripts`: ruta del archivo → `Transcript`. Una palabra cuenta en un
    clip si su **mitad** cae dentro del tramo que el clip usa; sus tiempos se
    recortan a los bordes del clip, para que nunca salgan del clip.
    """
    salida: list[SeqWord] = []
    validos = {id(c) for c in transcribable_clips(sequence)}
    duenos: dict[tuple, list[SeqWord]] = {}
    restos: list[tuple] = []          # (clave, clip, a, b): lo que sobra fuera del clip dueño
    for pista in sequence.audible_tracks():
        for clip in pista.clips:
            if id(clip) not in validos:
                continue
            tr: Transcript | None = transcripts.get(clip.source) or transcripts.get(str(clip.source))
            if tr is None or not tr.words:
                continue
            desde = clip.in_point
            hasta = clip.in_point + clip.duration * clip.speed
            i = bisect.bisect_left(tr.starts(), desde - 5.0)    # una palabra no dura 5 s
            while i < len(tr.words) and tr.words[i].start <= hasta + 1e-9:
                w = tr.words[i]
                clave = (id(tr), i)
                i += 1
                a = max(file_to_sequence(clip, w.start), clip.start)
                b = min(file_to_sequence(clip, w.end), clip.end)
                if desde <= (w.start + w.end) / 2 < hasta:
                    nueva = SeqWord(w.text, a, max(b, a), clip, pista.name)
                    nueva._file = (clip.in_point, hasta)
                    duenos.setdefault(clave, []).append(nueva)
                    salida.append(nueva)
                elif b - a > 0.005:
                    restos.append((clave, clip, a, b, (desde, hasta)))
    # La parte de una palabra que cae en el clip de al lado (contiguo en el archivo).
    for clave, clip, a, b, (desde, hasta) in restos:
        for dueno in duenos.get(clave, []):
            d0, d1 = dueno._file
            if dueno.clip is not clip and (abs(d1 - desde) < 0.05 or abs(hasta - d0) < 0.05):
                dueno.spill.append((clip, a, b))
    salida.sort(key=lambda w: (w.start, w.track))
    for n, w in enumerate(salida):
        w.index = n
    return salida


# --- párrafos ---------------------------------------------------------------------------------

@dataclass
class Paragraph:
    words: list
    speaker: str = ""

    @property
    def start(self) -> float:
        return self.words[0].start

    @property
    def end(self) -> float:
        return self.words[-1].end

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


def paragraphs(words: list[SeqWord], pause: float = 1.0, max_words: int = 60) -> list[Paragraph]:
    """Agrupa las palabras: un párrafo nuevo con una pausa larga, con otra pista (otro
    hablante, si cada uno tiene su micrófono) o al cerrar una frase si ya van muchas.
    """
    pistas = {w.track for w in words}
    salida: list[Paragraph] = []
    actual: list[SeqWord] = []
    for w in words:
        if actual:
            previa = actual[-1]
            corte = (w.start - previa.end >= pause
                     or (len(pistas) > 1 and w.track != previa.track)
                     or (len(actual) >= max_words and previa.text.endswith(END_MARKS)))
            if corte:
                salida.append(Paragraph(actual, actual[0].track if len(pistas) > 1 else ""))
                actual = []
        actual.append(w)
    if actual:
        salida.append(Paragraph(actual, actual[0].track if len(pistas) > 1 else ""))
    return salida


# --- qué cortar --------------------------------------------------------------------------------

def normalized(texto: str) -> str:
    """Minúsculas y sin signos, para comparar muletillas."""
    texto = unicodedata.normalize("NFKD", texto.lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^\w]+", "", texto)


FILLERS = frozenset({"eh", "ehh", "eeh", "eeeh", "em", "emm", "eem", "ehm", "mm", "mmm", "mmmm",
                     "hmm", "hm", "um", "umm", "uh", "uhm", "aaa", "aa", "ah", "ajam"})


def filler_indices(words: list[SeqWord], soft_pause: float = 0.25) -> list[int]:
    """Los índices de las muletillas: «eh», «mmm», «o sea» y «este» cuando se arrastra.

    «este» (y «pues») son palabras de verdad, así que solo cuentan si Whisper
    las escribió con coma o puntos suspensivos, o si hay una pausa pegada.
    «o sea» sí cuenta siempre: es lo que Mike pidió y se deshace con Ctrl+Z.
    """
    salida: list[int] = []
    n = len(words)
    i = 0
    while i < n:
        w = words[i]
        limpio = normalized(w.text)
        if limpio in FILLERS:
            salida.append(i)
        elif limpio == "o" and i + 1 < n and normalized(words[i + 1].text) == "sea" \
                and words[i + 1].clip is w.clip:
            salida.extend((i, i + 1))
            i += 1
        elif limpio in {"este", "esteee", "pues"}:
            con_signo = w.text.rstrip().endswith((",", "…", "...")) and \
                (i == 0 or words[i - 1].text.rstrip().endswith(END_MARKS + CLAUSE_MARKS))
            antes = i > 0 and words[i - 1].clip is w.clip and w.start - words[i - 1].end >= soft_pause
            despues = i + 1 < n and words[i + 1].clip is w.clip \
                and words[i + 1].start - w.end >= soft_pause
            if con_signo or (antes and despues):
                salida.append(i)
        i += 1
    return salida


def word_ranges(words: list[SeqWord], indices, pad: float = 0.06) -> list[tuple]:
    """`[(clip, inicio, fin)]` en tiempos de la secuencia para quitar esas palabras.

    Las palabras seguidas (del mismo clip) forman un solo corte. Cada corte se
    abre hasta `pad` hacia el silencio de los lados —sin pasar de la mitad del
    hueco—, para no dejar un pedacito de respiración ni comerse la consonante
    de la palabra de al lado.
    """
    elegidos = sorted(set(int(i) for i in indices if 0 <= int(i) < len(words)))
    rangos: list[tuple] = []
    i = 0
    while i < len(elegidos):
        j = i
        while j + 1 < len(elegidos) and elegidos[j + 1] == elegidos[j] + 1 \
                and words[elegidos[j + 1]].clip is words[elegidos[i]].clip:
            j += 1
        primera, ultima = words[elegidos[i]], words[elegidos[j]]
        clip = primera.clip
        antes = words[elegidos[i] - 1] if elegidos[i] > 0 else None
        despues = words[elegidos[j] + 1] if elegidos[j] + 1 < len(words) else None
        hueco_a = (primera.start - antes.end) if antes is not None and antes.clip is clip \
            else primera.start - clip.start
        hueco_d = (despues.start - ultima.end) if despues is not None and despues.clip is clip \
            else clip.end - ultima.end
        a = primera.start - min(pad, max(0.0, hueco_a) / 2)
        b = ultima.end + min(pad, max(0.0, hueco_d) / 2)
        rangos.append((clip, max(a, clip.start), min(b, clip.end)))
        for k in range(i, j + 1):
            for vecino, va, vb in words[elegidos[k]].spill:
                rangos.append((vecino, va, vb))
        i = j + 1
    return rangos


def pause_ranges(words: list[SeqWord], min_gap: float = 0.6, keep: float = 0.25) -> list[tuple]:
    """Las pausas largas entre palabras de un mismo clip, dejando `keep` s de respiro.

    Una pausa de más de `min_gap` se acorta a `keep`: se corta del medio, así
    queda la mitad del respiro de cada lado y el ritmo se oye natural.
    """
    rangos = []
    for previa, w in zip(words, words[1:]):
        if previa.clip is not w.clip:
            continue
        hueco = w.start - previa.end
        if hueco >= min_gap and hueco - keep > 0.02:
            rangos.append((previa.clip, previa.end + keep / 2, w.start - keep / 2))
    return rangos


@dataclass
class CutWords(Command):
    """Quita tramos de la secuencia (por clip) cerrando el hueco, todo en un solo paso.

    `ranges`: `[(clip, inicio, fin)]` en tiempos de la secuencia, como los
    dan `word_ranges` y `pause_ranges`. Se va de atrás para adelante: cerrar
    un hueco recorre lo que sigue y los tiempos de lo anterior no se mueven.
    """

    ranges: list = field(default_factory=list)
    removed: float = 0.0
    count: int = 0
    name: str = "Eliminar del texto"
    blocked: str = ""      # nombre de la pista bloqueada que impidió el corte

    def apply(self, sequence: Sequence) -> bool:
        self.removed, self.count, self.blocked = 0.0, 0, ""
        # Si una parte del grupo enlazado (video o audio) está en una pista
        # bloqueada, `RippleDelete` la saltaría y el resto quedaría desfasado:
        # mejor no cortar nada.
        for clip, _, _ in self.ranges:
            for parte in sequence.with_linked([clip]):
                pista = sequence.track_of(parte)
                if pista is not None and pista.locked:
                    self.blocked = pista.name
                    return False
        por_clip: dict[int, tuple] = {}
        for clip, a, b in self.ranges:
            por_clip.setdefault(id(clip), (clip, []))[1].append((a, b))
        for clip, tramos in sorted(por_clip.values(), key=lambda p: p[0].start, reverse=True):
            comando = CutRanges(item=clip, ranges=tramos)
            if comando.apply(sequence):
                self.removed += comando.removed
                self.count += comando.count
        return self.count > 0


# --- subtítulos --------------------------------------------------------------------------------

@dataclass
class SubtitleOptions:
    max_chars: int = 42           # por línea
    lines: int = 2                # 1 o 2
    min_duration: float = 1.0     # un subtítulo no dura menos
    max_duration: float = 6.0
    gap: float = 0.08             # separación mínima entre un subtítulo y el siguiente
    pause: float = 0.8            # una pausa así parte el subtítulo


def split_lines(texto: str, max_chars: int, lines: int) -> str:
    """Parte el texto en 1 o 2 renglones; con 2, balanceados, en un espacio."""
    texto = " ".join(texto.split())
    if lines < 2 or len(texto) <= max_chars:
        return texto
    espacios = [m.start() for m in re.finditer(" ", texto)]
    mejor = None
    for e in espacios:
        a, b = texto[:e], texto[e + 1:]
        if len(a) > max_chars or len(b) > max_chars:
            continue
        # Se prefiere cortar tras una coma o punto, y el balance parejo.
        costo = abs(len(a) - len(b)) - (6 if a.endswith(CLAUSE_MARKS + END_MARKS) else 0)
        if mejor is None or costo < mejor[0]:
            mejor = (costo, e)
    if mejor is None:       # una palabra enorme: se corta donde se pueda
        e = min(espacios, key=lambda x: abs(x - len(texto) / 2)) if espacios else None
        return texto if e is None else texto[:e] + "\n" + texto[e + 1:]
    return texto[:mejor[1]] + "\n" + texto[mejor[1] + 1:]


def make_cues(words: list[SeqWord], options: SubtitleOptions | None = None) -> list[Cue]:
    """Agrupa las palabras en subtítulos que respetan los límites de `options`.

    Un subtítulo se cierra al terminar una frase (si ya lleva algo de texto),
    con una pausa, al pasar de clip o cuando la siguiente palabra ya no cabe
    en el máximo de caracteres (`max_chars` × `lines`) o de duración. Luego
    se ajustan los tiempos: duración mínima y separación con el siguiente.
    """
    o = options or SubtitleOptions()
    capacidad = o.max_chars * max(1, o.lines)
    grupos: list[list[SeqWord]] = []
    actual: list[SeqWord] = []

    def largo(ws) -> int:
        return len(" ".join(w.text for w in ws))

    def cabe(ws) -> bool:
        """¿Se puede escribir en `lines` renglones de `max_chars`? Una palabra sola siempre cabe."""
        if len(ws) == 1:
            return True
        texto = split_lines(" ".join(w.text for w in ws), o.max_chars, o.lines)
        return all(len(r) <= o.max_chars for r in texto.split("\n"))

    for w in words:
        if actual:
            previa = actual[-1]
            cierra = (w.start - previa.end >= o.pause
                      or w.clip is not previa.clip
                      or not cabe(actual + [w])
                      or w.end - actual[0].start > o.max_duration
                      or (previa.text.rstrip().endswith(END_MARKS)
                          and largo(actual) >= capacidad * 0.4))
            if cierra:
                grupos.append(actual)
                actual = []
        actual.append(w)
    if actual:
        grupos.append(actual)

    # Con 2 líneas y poco texto no vale partir: se queda en un solo renglón.
    cues: list[Cue] = []
    for g in grupos:
        texto = " ".join(w.text for w in g)
        cues.append(Cue(g[0].start, g[-1].end, split_lines(texto, o.max_chars, o.lines)))

    for i, cue in enumerate(cues):
        siguiente = cues[i + 1].start - o.gap if i + 1 < len(cues) else float("inf")
        fin = max(cue.end, cue.start + o.min_duration)
        cue.end = max(min(fin, siguiente), min(cue.end, siguiente))
        if cue.end <= cue.start:
            cue.end = cue.start + 0.05
    return cues


@dataclass
class AddSubtitles(Command):
    """Pone los subtítulos como textos en una pista de texto libre (o una nueva arriba).

    Mismo aspecto que los de «Importar subtítulos»: abajo al centro, letra
    de 6 % del cuadro, sin negrita. La pista elegida es la primera sin
    bloquear que esté libre en todo el tramo; si no hay, se crea otra.
    """

    cues: list = field(default_factory=list)
    track: Track | None = None
    created: list = field(default_factory=list)
    name: str = "Crear subtítulos"

    def apply(self, sequence: Sequence) -> bool:
        if not self.cues:
            return False
        inicio, fin = min(c.start for c in self.cues), max(c.end for c in self.cues)
        pista = next((p for p in sequence.text_tracks() if not p.locked and
                      all(c.end <= inicio + 1e-9 or c.start >= fin - 1e-9 for c in p.clips)), None)
        if pista is None:
            pista = Track(f"T{len(sequence.text_tracks()) + 1}", kind="texto")
            sequence.tracks.insert(0, pista)
        x, y = ANCHORS["Subtítulo"]
        self.created = []
        for cue in self.cues:
            titulo = Title(start=cue.start, duration=cue.end - cue.start, text=cue.text,
                           x=x, y=y, size=0.06, bold=False)
            pista.add(titulo)
            self.created.append(titulo)
        self.track = pista
        return True

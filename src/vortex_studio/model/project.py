"""Modelo del proyecto.

Python puro a propósito: aquí no se importa Qt ni PyAV, para poder probar
la lógica de edición sin abrir una ventana ni tocar un archivo de video.
Los tiempos van en segundos (float) salvo donde se diga lo contrario.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path

from vortex_studio.model.bins import Organizer
from vortex_studio.model.blend import NORMAL, is_normal
from vortex_studio.model.strips import Strip, db_to_gain
from vortex_studio.model.audio_essential import DIALOGUE, EssentialSound
from vortex_studio.model.audio_fx import DUCKED, NORMAL as ROLE_NORMAL, VOICE, AudioFx
from vortex_studio.model.chroma import ChromaKey
from vortex_studio.model.color import ColorAdjust
from vortex_studio.model.mask import Mask
from vortex_studio.model.media import MediaInfo, duration_in
from vortex_studio.model.overlays import AdjustmentLayer, ImageOverlay, Title
from vortex_studio.model.transform import FIT, Transform
from vortex_studio.model.transitions import (
    AUDIO_CONSTANT_GAIN, CROSS, DIP_BLACK, DIP_WHITE, TRANSITIONS, TransitionOp, is_fx, valid_direction,
)

SPEED_MIN = 0.25
SPEED_MAX = 4.0

# Transiciones. La cruzada mezcla los dos clips; las otras dos pasan por un
# color: el clip de salida se funde al color y de ahí sale el de entrada.
DIP_COLORS = {DIP_BLACK: "#000000", DIP_WHITE: "#ffffff"}
# Con menos material que esto de los dos lados, el audio de una cruzada no se
# encima: pasa por silencio como en un fundido a color. Ver
# `Sequence._with_audio_transitions`.
MIN_AUDIO_OVERLAP = 0.010

# Qué pasa con el sonido de un clip que no va a velocidad normal.
KEEP_PITCH = "Mantener tono"     # como Premiere: la voz se oye natural
SHIFT_PITCH = "Cambiar tono"     # como una cinta: más agudo si va rápido
MUTE_AUDIO = "Silenciar"
AUDIO_MODES = (KEEP_PITCH, SHIFT_PITCH, MUTE_AUDIO)

# Qué cuadro se ve cuando el clip va más lento que el material y el instante
# cae entre dos cuadros del archivo. Los nombres de Premiere.
SAMPLE_NEAREST = "Cuadro más cercano"   # se repite el cuadro: se ve a saltos
SAMPLE_BLEND = "Mezcla de cuadros"      # los dos vecinos, mezclados
SAMPLE_FLOW = "Flujo óptico"            # se inventa el de en medio siguiendo el movimiento
SAMPLINGS = (SAMPLE_NEAREST, SAMPLE_BLEND, SAMPLE_FLOW)

MARKER_COLORS = {
    "Amarillo": "#e8c15a",
    "Rojo": "#e0574a",
    "Naranja": "#e8904a",
    "Verde": "#5cb85c",
    "Azul": "#5f9bd8",
    "Morado": "#a07ad8",
    "Rosa": "#e07ab8",
    "Blanco": "#e8ebef",
}


@dataclass
class Marker:
    """Una nota clavada en un punto del tiempo.

    En la secuencia, `time` es el tiempo de la línea de tiempo. Dentro de un
    clip es relativo al inicio del clip, igual que los keyframes: así el
    marcador viaja con el clip cuando lo mueves.
    """

    time: float
    name: str = ""
    color: str = "#e8c15a"
    note: str = ""


@dataclass(frozen=True)
class Fill:
    """Una capa de color liso: el negro o el blanco de un fundido a color.

    Va en la pila de capas como si fuera un clip, para que quede exactamente
    en el lugar de la pista donde ocurre la transición.
    """

    color: str


@dataclass(eq=False)
class Clip:
    """Un pedazo de un archivo fuente colocado en una pista.

    `eq=False` a propósito: dos clips con los mismos datos siguen siendo
    cosas distintas en la línea de tiempo. Con la igualdad por valor que da
    un dataclass, el clip de video y el de audio que salen del mismo archivo
    resultaban iguales, y `lista.remove(x)`, `x in lista` y `lista.index(x)`
    —que usan `==`— agarraban el equivocado: borrabas el audio y se iba el
    video. Con `eq=False` la comparación es por identidad y cada uno es él.
    """

    source: Path
    start: float  # dónde empieza dentro de la pista
    duration: float
    in_point: float = 0.0  # desde qué segundo del archivo fuente se toma
    name: str = ""
    speed: float = 1.0       # 0.25 = cámara lenta, 4.0 = cámara rápida
    color: ColorAdjust = field(default_factory=ColorAdjust)
    fade_in: float = 0.0
    fade_out: float = 0.0
    gain: float = 1.0        # volumen del clip, solo aplica en pistas de audio
    dissolve: float = 0.0    # transición cruzada con el clip de la izquierda
    transform: Transform = field(default_factory=Transform)
    blend: str = NORMAL     # cómo se combina con la pista de abajo
    mask: Mask = field(default_factory=Mask)
    transition: str = CROSS  # de qué tipo es la transición de `dissolve`
    transition_dir: str = ""  # hacia dónde va (empujar, barrido…); "" = la de omisión
    audio_mode: str = KEEP_PITCH
    # Clips con el mismo `link` se mueven, recortan, cortan y borran juntos:
    # el video y su audio. Vacío = suelto.
    link: str = ""
    markers: list = field(default_factory=list)
    # Keyframes de todo lo que no es transformación: ruta -> keyframes.
    # Ver `model/animate.py`.
    anim: dict = field(default_factory=dict)
    chroma: ChromaKey = field(default_factory=ChromaKey)
    audio_fx: AudioFx = field(default_factory=AudioFx)
    # «Audio esencial» (Diálogo, Música, Efectos, Ambiente). Ver `model/audio_essential.py`.
    essential: EssentialSound = field(default_factory=EssentialSound)
    stabilize: int = 0       # fuerza de 0 (apagada) a 100. Ver `media/stabilize.py`
    interpolation: str = SAMPLE_NEAREST   # cuadros intermedios en cámara lenta
    # Identidad para fusionar dos copias del proyecto. Ver `model/merge.py`.
    uid: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def __post_init__(self) -> None:
        self.source = Path(self.source)
        if not self.name:
            self.name = self.source.stem

    @property
    def end(self) -> float:
        return self.start + self.duration

    def contains(self, t: float) -> bool:
        return self.start <= t < self.end

    def source_time(self, t: float) -> float:
        """Convierte un tiempo de la pista al tiempo del archivo fuente.

        Con velocidad distinta de 1, el archivo se recorre más rápido o más
        lento que la línea de tiempo: dos segundos de pista a 2× consumen
        cuatro segundos de material.

        Con remapeo de tiempo manda la curva y no la velocidad. Ver
        `model/timeremap.py`.
        """
        puntos = self.anim.get("time") if self.anim else None
        if puntos:
            from vortex_studio.model.keyframes import LINEAR, evaluate
            return self.in_point + max(0.0, evaluate(puntos, t - self.start, LINEAR))
        return self.in_point + (t - self.start) * self.speed

    def local(self, t: float) -> float:
        """Segundos transcurridos desde el inicio del clip."""
        return max(0.0, t - self.start)

    def fade_at(self, t: float) -> float:
        """La misma cuenta que en los demás elementos con tiempo."""
        entrada, salida = self.fade_in, self.fade_out
        if entrada <= 0 and salida <= 0:
            return 1.0

        total = entrada + salida
        if total > self.duration > 0:
            factor = self.duration / total
            entrada, salida = entrada * factor, salida * factor

        dentro = t - self.start
        alfa = 1.0
        if entrada > 0 and dentro < entrada:
            alfa = min(alfa, max(0.0, dentro / entrada))
        if salida > 0 and dentro > self.duration - salida:
            alfa = min(alfa, max(0.0, (self.duration - dentro) / salida))
        return alfa

    def retime(self, speed: float) -> None:
        """Cambia la velocidad ajustando la duración para no perder material.

        De 0.25× a 4×, el rango de CapCut y el que se oye bien: más allá, la
        voz con el tono corregido se vuelve un arrastre de sílabas. Para
        congelar se usa velocidad 0 directo, no esto.
        """
        speed = max(SPEED_MIN, min(SPEED_MAX, speed))
        material = self.duration * self.speed      # segundos de archivo que usa
        self.speed = speed
        # Un clip congelado (velocidad 0) no consume material: la regla de
        # tres daba duración cero y el clip desaparecía del timeline.
        if material > 0:
            self.duration = material / speed


def accepts(track, item) -> bool:
    """¿Cabe este elemento en esa pista? Video e imágenes en video, texto en
    texto, y clips de archivo en audio."""
    tipos = {"video": (Clip, ImageOverlay, AdjustmentLayer), "texto": (Title,), "audio": (Clip,)}
    return isinstance(item, tipos.get(track.kind, ()))


@dataclass(eq=False)
class NestedClip(Clip):
    """Una secuencia usada como clip dentro de otra.

    Hereda todo lo de un clip —transformación, color, máscara, fundidos,
    velocidad, recorte— y en vez de un archivo lee de otra secuencia del
    proyecto, por su id. `in_point` es desde qué segundo de esa secuencia.
    """

    sequence_id: str = ""

    def __post_init__(self) -> None:
        self.source = Path(self.source)
        if not self.name:
            self.name = "Secuencia anidada"


@dataclass
class Track:
    """Una pista de la secuencia.

    Guarda `Clip`, `ImageOverlay` o `Title` según su tipo. Los tres exponen
    `start`, `duration`, `end`, `name` y `contains()`, así que todo lo que
    ordena y dibuja pistas funciona igual para los tres.

    Los cuatro interruptores de la cabecera, como en Premiere:

    - `enabled`: la pista se ve (en video y texto). Apagada no se pinta ni
      se exporta, pero sus clips siguen ahí;
    - `locked`: nada de lo que tiene se puede mover, recortar ni borrar;
    - `muted` y `solo`: en audio. Si alguna pista está en solo, solo esas
      suenan; silenciar gana siempre.
    """

    name: str
    kind: str = "video"  # "video" | "audio" | "texto"
    clips: list = field(default_factory=list)
    enabled: bool = True
    locked: bool = False
    muted: bool = False
    solo: bool = False
    # En audio: "Voz", o "Música" que se agacha cuando suena la voz.
    role: str = ROLE_NORMAL
    # Pista de destino (el V1/A1 resaltado de Premiere): ahí caen insertar y
    # sobrescribir, y sus cortes cuentan para Q, W, ↑ y ↓.
    target: bool = True
    # La tira del mezclador de pistas (en audio): fader en dB (−60 o menos = −∞,
    # hasta +6) y paneo de −1 (izquierda) a +1 (derecha).
    volume_db: float = 0.0
    pan: float = 0.0
    # Alto de la pista en el timeline, en pixeles. 40 es el de siempre (los
    # proyectos viejos no traen el campo); de 20 se ve minimizada y desde 56
    # los clips muestran miniaturas de video y la onda grande de audio.
    height: int = 40
    # El usuario le puso nombre a mano: la renumeración (V1, V2…) no lo toca,
    # aunque se parezca a un nombre de fábrica.
    custom_name: bool = False

    @property
    def duration(self) -> float:
        return max((c.end for c in self.clips), default=0.0)

    def clip_at(self, t: float):
        for clip in self.clips:
            if clip.contains(t):
                return clip
        return None

    def items_at(self, t: float) -> list:
        """Todo lo que esté vivo en ese instante, en orden de la pista."""
        return [c for c in self.clips if c.contains(t)]

    def before(self, clip) -> "Clip | None":
        """El elemento inmediatamente anterior en la pista, si va pegado."""
        anterior = None
        for otro in self.clips:
            if otro is clip:
                return anterior if anterior and abs(anterior.end - clip.start) < 1e-6 else None
            anterior = otro
        return None

    def video_at(self, t: float) -> Clip | None:
        """Solo clips de archivo de video: ignora imágenes y textos."""
        for clip in self.clips:
            if isinstance(clip, Clip) and clip.contains(t):
                return clip
        return None

    def add(self, clip):
        self.clips.append(clip)
        self.clips.sort(key=lambda c: c.start)
        return clip

    def append(self, source: Path, duration: float, in_point: float = 0.0) -> Clip:
        """Pega un clip al final de la pista, sin hueco."""
        return self.add(Clip(source, self.duration, duration, in_point))


@dataclass
class Sequence:
    """Una secuencia (timeline) con sus pistas."""

    name: str = "Secuencia 1"
    fps: float = 30.0
    width: int = 1920
    height: int = 1080
    tracks: list[Track] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    duck_depth: float = 12.0      # cuántos dB baja la música cuando habla la voz
    master_db: float = 0.0        # el fader Master del mezclador
    # Identidad estable: una secuencia anidada se refiere a otra por su id,
    # no por su nombre (que se puede cambiar) ni por su lugar en la lista.
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    @classmethod
    def default(cls) -> Sequence:
        """Distribución estándar: texto arriba, video en medio, audio abajo."""
        seq = cls()
        seq.tracks = [
            Track("T1", kind="texto"),
            Track("V2"),
            Track("V1"),
            Track("A1", kind="audio"),
            Track("A2", kind="audio"),
            Track("A3", kind="audio"),
        ]
        return seq

    @property
    def duration(self) -> float:
        return max((t.duration for t in self.tracks), default=0.0)

    @property
    def safe_fps(self) -> float:
        """El fps, o 30 si no sirve: nunca se divide entre cero por un proyecto dañado."""
        return self.fps if self.fps and self.fps > 0 else 30.0

    @property
    def frame_duration(self) -> float:
        return 1.0 / self.safe_fps

    def snap_to_frame(self, t: float) -> float:
        return round(t * self.safe_fps) / self.safe_fps

    def video_tracks(self) -> list[Track]:
        return [t for t in self.tracks if t.kind == "video"]

    def visible_video_tracks(self) -> list[Track]:
        return [t for t in self.video_tracks() if t.enabled]

    def audio_tracks(self) -> list[Track]:
        return [t for t in self.tracks if t.kind == "audio"]

    def audible_tracks(self) -> list[Track]:
        """Las pistas de audio que suenan: solo manda, y silencio gana."""
        pistas = [t for t in self.audio_tracks() if t.enabled]
        if any(t.solo for t in pistas):
            pistas = [t for t in pistas if t.solo]
        return [t for t in pistas if not t.muted]

    def audio_clips(self, resolve=None, source_duration=None, _depth: int = 0) -> list:
        """Lo que va a la mezcla: los clips de las pistas que suenan.

        Con `resolve(id) -> Sequence`, las secuencias anidadas aportan su
        audio: copias de sus clips, corridas a donde cae la anidada y
        recortadas a su tramo. Las copias no tocan la secuencia original.

        `source_duration(ruta) -> segundos | None` dice cuánto dura cada
        archivo (`Project.source_duration`). Sin eso, una transición no sabe
        cuánto material le queda al clip que sale después de su final.
        """
        propios = [c for t in self.audible_tracks() for c in t.clips
                   if getattr(c, "audio_mode", KEEP_PITCH) != MUTE_AUDIO]
        propios = self._with_audio_transitions(propios, source_duration)
        if resolve is None or _depth > 8:
            return propios
        for track in self.visible_video_tracks():
            for anidada in track.clips:
                if not isinstance(anidada, NestedClip):
                    continue
                hija = resolve(anidada.sequence_id)
                if hija is None or hija is self:
                    continue
                for clip in hija.audio_clips(resolve, source_duration, _depth + 1):
                    if track.muted:
                        continue            # la pista que la contiene está silenciada
                    copia = _shifted_into(clip, anidada)
                    if copia is not None:
                        copia._strip = _nested_strip(hija, clip, track)
                        propios.append(copia)
        return propios

    def _with_audio_transitions(self, clips: list, source_duration=None) -> list:
        """El audio enlazado sigue a la transición de su video.

        Antes el video se cruzaba y el sonido cortaba seco en el corte. Ahora,
        para cada transición de video cuyo par de clips tiene audio enlazado y
        pegado en la misma pista:

        - **cruzada**: el audio que sale se alarga y el que entra empieza
          antes, hasta media transición cada uno, y se mezclan con curvas de
          potencia constante —seno y coseno—, que suman la misma energía en
          todo el cruce: con rampas lineales el volumen se hundía 3 dB a la
          mitad. Cada lado se alarga solo lo que tiene de material: el que
          entra, hasta el principio de su archivo; el que sale, hasta el final
          del suyo, si `source_duration` sabe cuánto dura. Las dos curvas van
          en la misma ventana, la que de verdad se encima: si cada una tuviera
          la suya, en el corte sumarían menos energía;
        - **a negro o a blanco**: no se enciman. El que sale se apaga en la
          primera mitad y el que entra se enciende en la segunda, que es lo
          que se oye cuando la imagen pasa por un color. Es también lo que se
          hace en una cruzada sin material de ningún lado para encimar.

        Los clips del timeline no se tocan: van copias a la mezcla. Las
        copias conservan `uid`, que es por lo que el ducking los reconoce, y
        recuerdan el tramo del clip original (`level_span`): sus fundidos y
        sus keyframes de volumen se miden contra él, no contra la copia.
        """
        import copy as _copy

        # Primero qué transición le toca a cada par de audios, y luego se
        # aplica una sola vez por par. Un grupo enlazado con video en dos
        # pistas —un cuadro dentro del cuadro— y transición en las dos en el
        # mismo corte cruzaba el audio una vez por pista: el doble de alargue
        # y dos curvas multiplicadas, que ya no suman la misma energía. Gana
        # la más larga.
        pares: dict[tuple[int, int], tuple] = {}
        for track in self.video_tracks():
            for entrante in track.clips:
                d = float(getattr(entrante, "dissolve", 0.0) or 0.0)
                if d <= 0 or not isinstance(entrante, Clip) or not entrante.link:
                    continue
                saliente = track.before(entrante)
                if not isinstance(saliente, Clip) or not saliente.link:
                    continue
                d = min(d, entrante.duration, saliente.duration)    # un recorte la pudo dejar larga
                corte = entrante.start
                tipo_audio = getattr(entrante, "transition", CROSS)
                cruzada = not isinstance(tipo_audio, str) or DIP_COLORS.get(tipo_audio) is None

                for a_in in clips:
                    if getattr(a_in, "link", "") != entrante.link or abs(a_in.start - corte) > 1e-6:
                        continue
                    pista = self.track_of(a_in)
                    a_out = next((c for c in clips
                                  if getattr(c, "link", "") == saliente.link
                                  and abs(c.end - corte) < 1e-6
                                  and pista is not None and self.track_of(c) is pista), None)
                    if a_out is None:
                        continue
                    clave = (id(a_out), id(a_in))
                    if clave not in pares or d > pares[clave][0]:
                        pares[clave] = (d, cruzada, corte, a_out, a_in,
                                        getattr(a_in, "transition", "") == AUDIO_CONSTANT_GAIN)

        # Cruces de audio puro: una transición de audio puesta directamente en
        # el corte de dos clips de una pista de audio (Efectos → Transiciones
        # de audio). Si ya hay una por el video enlazado, esa manda.
        for pista in self.audio_tracks():
            for a_in in pista.clips:
                d = float(getattr(a_in, "dissolve", 0.0) or 0.0)
                a_out = pista.before(a_in)
                if (d <= 0 or not isinstance(a_in, Clip) or not isinstance(a_out, Clip)
                        or not any(c is a_in for c in clips)
                        or not any(c is a_out for c in clips)):
                    continue
                d = min(d, a_in.duration, a_out.duration)
                clave = (id(a_out), id(a_in))
                if clave not in pares:
                    pares[clave] = (d, True, a_in.start, a_out, a_in,
                                    getattr(a_in, "transition", "") == AUDIO_CONSTANT_GAIN)


        reemplazos: dict[int, object] = {}
        for d, cruzada, corte, a_out, a_in, lineal in pares.values():
            mitad = d / 2
            extra = (True,) if lineal else ()    # ganancia constante: rampa recta
            nuevo_out = _copy.copy(reemplazos.get(id(a_out), a_out))
            nuevo_in = _copy.copy(reemplazos.get(id(a_in), a_in))
            for nuevo, original in ((nuevo_out, a_out), (nuevo_in, a_in)):
                nuevo._xfade = list(getattr(nuevo, "_xfade", ()))
                nuevo._level_start, nuevo._level_duration = level_span(original)

            antes = despues = 0.0
            velocidad = max(float(a_in.speed), 1e-6)
            if cruzada and _plays_straight(a_out) and _plays_straight(a_in):
                # Solo hay material de antes del punto de entrada hasta el
                # principio del archivo, y después del de salida hasta el final.
                antes = min(mitad, max(0.0, a_in.in_point) / velocidad)
                despues = _material_after(a_out, mitad, source_duration)

            if max(antes, despues) >= MIN_AUDIO_OVERLAP:
                nuevo_out.duration += despues
                nuevo_in.start -= antes
                nuevo_in.in_point -= antes * velocidad
                nuevo_in.duration += antes
                nuevo_out._xfade.append((corte - antes, corte + despues, False) + extra)
                nuevo_in._xfade.append((corte - antes, corte + despues, True) + extra)
            else:
                nuevo_out._xfade.append((corte - mitad, corte, False) + extra)
                nuevo_in._xfade.append((corte, corte + mitad, True) + extra)

            reemplazos[id(a_out)] = nuevo_out
            reemplazos[id(a_in)] = nuevo_in

        if not reemplazos:
            return clips
        return [reemplazos.get(id(c), c) for c in clips]

    def audio_mix_options(self) -> dict:
        """Lo que el mezclador necesita para el ducking: quién es voz y quién se agacha.

        Por `uid` y no por `id()`: a la mezcla pueden llegar copias de los
        clips —las de una transición de audio— y tienen que agacharse igual.
        """
        pistas = self.audible_tracks()
        voces = {c.uid for t in pistas if t.role == VOICE for c in t.clips}
        agachados = {c.uid for t in pistas if t.role == DUCKED for c in t.clips}
        # El «Audio esencial» de cada clip suma a lo de la pista: un clip
        # etiquetado Diálogo manda, y uno de Música con atenuación se agacha.
        hondos = []
        for t in pistas:
            for c in t.clips:
                es = getattr(c, "essential", None)
                if es is None:
                    continue
                if es.active_tag == DIALOGUE:
                    voces.add(c.uid)
                elif es.wants_duck:
                    agachados.add(c.uid)
                    hondos.append(abs(es.duck_depth))
        profundidad = max(hondos) if hondos else self.duck_depth
        # Una tira por clip, según la pista de donde viene: el mezclador no
        # trabaja por pista sino por carril (ver `media/mixer.py`).
        franjas = {}
        for t in pistas:
            # Por identidad: `Track` es un dataclass con `==` por valor, y dos
            # pistas vacías con el mismo nombre darían el índice de la primera.
            llave = next(i for i, x in enumerate(self.tracks) if x is t)
            franja = Strip(db_to_gain(t.volume_db), max(-1.0, min(1.0, t.pan)), llave)
            for c in t.clips:
                franjas[c.uid] = franja
        return {"voices": voces, "ducked": agachados, "depth": profundidad,
                "strips": franjas, "master_db": self.master_db}

    def track_of(self, item) -> Track | None:
        """La pista que tiene a ese elemento, comparando por identidad."""
        return next((t for t in self.tracks if any(c is item for c in t.clips)), None)

    def linked(self, item) -> list:
        """Los compañeros de enlace del elemento, sin incluirlo a él."""
        grupo = getattr(item, "link", "")
        if not grupo:
            return []
        return [c for t in self.tracks for c in t.clips
                if c is not item and getattr(c, "link", "") == grupo]

    def with_linked(self, items) -> list:
        """Los elementos más sus compañeros de enlace, sin repetir."""
        salida: list = []
        for item in items:
            for candidato in [item, *self.linked(item)]:
                if not any(candidato is x for x in salida):
                    salida.append(candidato)
        return salida

    def text_tracks(self) -> list[Track]:
        return [t for t in self.tracks if t.kind == "texto"]

    def top_clip_at(self, t: float) -> Clip | None:
        """El video de fondo: el de la pista de video más alta que tenga uno."""
        for track in self.visible_video_tracks():
            clip = track.video_at(t)
            if clip is not None:
                return clip
        return None

    def track_dissolve_at(self, track: Track, t: float):
        """La transición viva en esa pista, o None.

        La transición se reparte mitad antes y mitad después del corte, que
        es como la coloca Premiere: el corte queda al centro del cruce, no
        al principio.
        """
        for clip in track.clips:
            d = getattr(clip, "dissolve", 0.0)
            if d <= 0:
                continue

            saliente = track.before(clip)
            if saliente is None:
                continue

            # Un recorte pudo dejar a uno de los dos más corto que la
            # transición: no puede durar más que el material de ninguno.
            d = min(d, clip.duration, saliente.duration)
            if d <= 0:
                continue
            desde, hasta = clip.start - d / 2, clip.start + d / 2
            if desde <= t < hasta:
                return saliente, clip, (t - desde) / d
        return None

    def dissolve_at(self, t: float):
        """La primera transición viva, mirando de la pista más alta abajo."""
        for track in self.visible_video_tracks():
            cruce = self.track_dissolve_at(track, t)
            if cruce is not None:
                return cruce
        return None

    def video_stack_at(self, t: float, aspect_of=None) -> list[tuple]:
        """Lo que hay que pintar en ese instante, de la pista más baja arriba.

        Cada entrada es `(clip, peso)`. Normalmente el peso es 1; durante
        una transición cruzada la pista aporta dos entradas: el que sale
        a peso 1 y el que entra encima con `avance`, como la Disolución
        cruzada de Premiere (con pesos que sumaran 1 la mitad se oscurecía).

        Antes solo se pintaba la pista más alta con material, así que poner
        algo en V2 hacía desaparecer V1 por completo — no había manera de
        hacer un cuadro dentro del cuadro, y un modo de fusión no tenía con
        qué fusionarse.

        Las pistas de abajo se dejan de mirar en cuanto una de arriba las
        tapa del todo. Sin ese corte, tener dos pistas costaría el doble de
        decodificación aunque la de abajo quedara invisible.

        Un fundido a color aporta el clip que se ve más una capa `Fill`
        encima: en la primera mitad se cubre de color el que sale, y en la
        segunda se descubre el que entra. Un solo clip a la vez, a opacidad
        completa: si se mezclaran los dos, en medio se vería una cruzada
        oscura y no un paso por negro.

        `aspect_of(clip)` dice la proporción del material, si se sabe. Hace
        falta para saber si un clip en modo Ajustar tapa lo de abajo.
        """
        capas: list[tuple] = []
        for track in self.visible_video_tracks():  # de la más alta a la más baja
            cruce = self.track_dissolve_at(track, t)
            if cruce is not None:
                saliente, entrante, avance = cruce
                tipo = getattr(entrante, "transition", CROSS)
                if not isinstance(tipo, str):
                    tipo = CROSS            # un archivo dañado no debe tronar el render
                if is_fx(tipo):
                    # Mezcla píxel por píxel: la marca va encima de las dos
                    # capas (al revertir, queda después de ellas). Cada una a
                    # opacidad completa; el compositor las junta.
                    capas.append((TransitionOp(
                        tipo, valid_direction(tipo, getattr(entrante, "transition_dir", "")),
                        avance), 1.0))
                    capas.append((entrante, 1.0))
                    capas.append((saliente, 1.0))
                    if (self.covers(saliente, t, aspect_of)
                            and self.covers(entrante, t, aspect_of)):
                        break
                    continue
                color = DIP_COLORS.get(tipo)
                if color is None:
                    capas.append((entrante, avance))
                    capas.append((saliente, 1.0))
                    continue
                if avance < 0.5:
                    visible, cubierta = saliente, avance * 2.0
                else:
                    visible, cubierta = entrante, (1.0 - avance) * 2.0
                capas.append((Fill(color), cubierta))
                capas.append((visible, 1.0))
                if cubierta >= 0.999 or self.covers(visible, t, aspect_of):
                    break
                continue

            ajuste = next((c for c in track.items_at(t) if isinstance(c, AdjustmentLayer)), None)
            if ajuste is not None:
                capas.append((ajuste, 1.0))     # nunca tapa: corrige lo de abajo
                continue

            clip = track.video_at(t)
            if clip is None:
                continue
            capas.append((clip, 1.0))
            if self.covers(clip, t, aspect_of):
                break

        capas.reverse()
        return capas

    def covers(self, clip, t: float, aspect_of=None) -> bool:
        """¿Este clip tapa por completo lo que tenga debajo?

        Tapa si está entero: opaco, sin máscara, sin modo de fusión, sin
        fundido a medias, sin recorte, sin haberse encogido ni movido del
        cuadro, y —en modo Ajustar— con la misma proporción que la
        secuencia. Si no se sabe la proporción del material se supone que
        coincide, que es el caso común.
        """
        transform = getattr(clip, "transform", None)
        if transform is None:
            # Un texto, una imagen o una capa de ajuste no tapan por sí solos:
            # antes esto tronaba en cada cuadro de una transición a negro.
            return False
        if transform.has_crop or transform.has_perspective:
            return False
        if getattr(getattr(clip, "chroma", None), "is_on", False):
            return False
        if getattr(clip, "stabilize", 0) > 0:
            return False        # la corrección mueve la imagen: puede destapar orillas
        if transform.fit == FIT and aspect_of is not None and self.height > 0:
            aspecto = aspect_of(clip)
            if aspecto and abs(aspecto - self.width / self.height) > 0.01:
                return False
        if not is_normal(getattr(clip, "blend", NORMAL)):
            return False
        mask = getattr(clip, "mask", None)
        if mask is not None and not mask.is_off:
            return False
        if clip.fade_at(t) < 0.999:
            return False

        v = clip.transform.values_at(clip.local(t))
        return (v["opacity"] >= 0.999 and v["scale"] >= 1.0
                and abs(v["x"]) < 1e-9 and abs(v["y"]) < 1e-9
                and abs(v["rotation"]) < 1e-9)

    def overlays_at(self, t: float) -> list[ImageOverlay]:
        """Imágenes activas, de la pista más baja a la más alta.

        Ese orden es el orden de pintado: lo de la pista de arriba queda
        encima, igual que en el timeline.
        """
        found: list[ImageOverlay] = []
        for track in reversed(self.visible_video_tracks()):
            found += [c for c in track.items_at(t) if isinstance(c, ImageOverlay)]
        return found

    def titles_at(self, t: float) -> list[Title]:
        """Textos activos. Siempre van hasta arriba de todo."""
        found: list[Title] = []
        for track in reversed([t for t in self.text_tracks() if t.enabled]):
            found += [c for c in track.items_at(t) if isinstance(c, Title)]
        return found

    def track_named(self, name: str) -> Track | None:
        return next((t for t in self.tracks if t.name == name), None)

    # --- marcadores -------------------------------------------------------

    def add_marker(self, t: float, name: str = "", color: str | None = None,
                   note: str = "") -> Marker:
        """Pone un marcador, o reemplaza el que ya hubiera en ese cuadro."""
        self.markers = [m for m in self.markers
                        if abs(m.time - t) > self.frame_duration / 2]
        marker = Marker(time=t, name=name, note=note)
        if color:
            marker.color = color
        self.markers.append(marker)
        self.markers.sort(key=lambda m: m.time)
        return marker

    def marker_near(self, t: float, tolerance: float = 0.0) -> Marker | None:
        margen = tolerance or self.frame_duration / 2
        return next((m for m in self.markers if abs(m.time - t) <= margen), None)

    def next_marker(self, t: float) -> Marker | None:
        return next((m for m in self.markers if m.time > t + 1e-6), None)

    def previous_marker(self, t: float) -> Marker | None:
        anteriores = [m for m in self.markers if m.time < t - 1e-6]
        return anteriores[-1] if anteriores else None


@dataclass
class Project:
    name: str = "Sin título"
    sequences: list[Sequence] = field(default_factory=lambda: [Sequence.default()])
    # Ruta absoluta -> lo que se sabe del archivo. Ver `model/media.py`.
    media: dict[str, MediaInfo] = field(default_factory=dict)
    active_id: str = ""
    # De qué versión guardada salió esta copia. Ver `model/versions.py`.
    version_base: str = ""
    # Carpetas y etiquetas del panel Proyecto. Ver `model/bins.py`.
    organizer: Organizer = field(default_factory=Organizer)

    # Las composiciones del modo Diseño (gráficos animados) que usan los clips
    # de composición. Ver `design/CONTRATO.md`.
    comps: list = field(default_factory=list)

    def comp_by_id(self, ident: str):
        return next((c for c in self.comps if c.id == ident), None) if ident else None

    @property
    def active(self) -> Sequence:
        return self.sequence_by_id(self.active_id) or self.sequences[0]

    def sequence_by_id(self, ident: str) -> Sequence | None:
        return next((s for s in self.sequences if s.id == ident), None) if ident else None

    def active_index(self) -> int:
        activa = self.active
        return next(i for i, s in enumerate(self.sequences) if s is activa)

    def source_duration(self, path) -> float | None:
        """Cuánto dura el archivo según su sondeo, o None si no se sabe.

        Es lo que `Sequence.audio_clips` necesita para no alargar el audio de
        una transición más allá del final de su archivo.
        """
        return duration_in(self.media, path)


def level_span(clip) -> tuple[float, float]:
    """`(inicio, duración)` contra los que se miden los fundidos y el volumen
    con keyframes de un clip de audio.

    Es el tramo del clip en el timeline. Las copias que van a la mezcla —las
    de una transición, que empiezan antes o acaban después, y las de una
    anidada, recortadas a su tramo— lo guardan aparte: medido contra la
    copia, el fundido y los keyframes se corrían con ella, y una bajada para
    tapar una tos se oía media transición antes de la tos.
    """
    return (getattr(clip, "_level_start", clip.start),
            getattr(clip, "_level_duration", clip.duration))


def _plays_straight(clip) -> bool:
    """¿El audio corre parejo? Sin congelar y sin remapeo de tiempo: solo así
    tiene sentido sacarle material de más para encimarlo en un cruce."""
    return (float(getattr(clip, "speed", 1.0)) > 0
            and not (getattr(clip, "anim", None) or {}).get("time"))


def _material_after(clip, mitad: float, source_duration=None) -> float:
    """Cuánto puede alargarse el audio que sale de un cruce: hasta media
    transición, y nunca más allá del final de su archivo.

    Antes se alargaba siempre media transición. Con dos clips enteros
    pegados —lo más común— el que sale ya llegaba al final de su archivo: el
    render rellenaba con silencio, el sonido se cortaba seco a −3 dB en pleno
    cruce y luego venía un hueco, peor que un corte. Sin saber cuánto dura el
    archivo se alarga como antes.
    """
    largo = source_duration(clip.source) if source_duration is not None else None
    if not largo or largo <= 0:
        return mitad
    velocidad = max(float(clip.speed), 1e-6)
    sobra = largo - (clip.in_point + clip.duration * velocidad)
    return min(mitad, max(0.0, sobra) / velocidad)


def _nested_strip(hija: "Sequence", clip, contenedora: "Track") -> Strip:
    """La tira de una copia de la hija: la de su pista de adentro y la de la que contiene la anidada.

    Las ganancias se multiplican; el paneo de adentro va primero y el de
    afuera después (ver `Strip.extra`). Sin medidor (`key=-1`): las pistas de
    una hija no son pistas de esta secuencia.
    """
    interna = getattr(clip, "_strip", None)      # ya combinada, si venía de otra anidada
    if interna is None:
        pista = next((t for t in hija.audible_tracks()
                      if any(c.uid == clip.uid for c in t.clips)), None)
        interna = (Strip(db_to_gain(pista.volume_db), max(-1.0, min(1.0, pista.pan)), -1)
                   if pista is not None else Strip(key=-1))
    pan_fuera = max(-1.0, min(1.0, contenedora.pan))
    extra = interna.extra + ((pan_fuera,) if abs(pan_fuera) > 1e-6 else ())
    return Strip(interna.gain * db_to_gain(contenedora.volume_db), interna.pan, -1, extra)


def _shifted_into(clip, anidada: "NestedClip"):
    """Copia de un clip de la secuencia hija, puesta en el tiempo de la madre."""
    import copy as _copy

    # La anidada puede ir a otra velocidad: un segundo de la hija dura menos
    # —o más— en la madre. Antes la resta era pelada y el sonido se quedaba a
    # velocidad normal mientras la imagen corría al doble.
    velocidad = max(float(getattr(anidada, "speed", 1.0) or 0.0), 1e-6)
    if (getattr(anidada, "anim", None) or {}).get("time"):
        return None         # con remapeo el audio va mudo, como en los clips
    a_madre = lambda t: anidada.start + (t - anidada.in_point) / velocidad
    inicio = a_madre(clip.start)
    fin = inicio + clip.duration / velocidad
    if fin <= anidada.start + 1e-9 or inicio >= anidada.end - 1e-9:
        return None
    copia = _copy.copy(clip)
    # Su propio uid: el mismo clip de la hija puede sonar desde dos anidadas, y
    # el mapa de tiras es por uid.
    copia.uid = f"{clip.uid}@{anidada.uid}"
    copia.speed = max(0.0, getattr(clip, "speed", 1.0)) * velocidad
    if inicio < anidada.start:
        recorte = anidada.start - inicio
        copia.in_point = clip.in_point + recorte * copia.speed
        inicio = anidada.start
    copia.start = inicio
    copia.duration = min(fin, anidada.end) - inicio
    # Fundidos y keyframes, contra el tramo entero del clip puesto en la
    # madre. Si la anidada lo recorta, la copia empieza más tarde, y el
    # fundido de entrada —que en la hija ya había pasado— se volvía a oír.
    nivel_inicio, nivel_duracion = level_span(clip)
    copia._level_start = a_madre(nivel_inicio)
    copia._level_duration = nivel_duracion / velocidad
    cruces = getattr(clip, "_xfade", None)
    if cruces:
        copia._xfade = [(a_madre(a), a_madre(b), sube) for a, b, sube in cruces]
    return copia


def timecode(seconds: float, fps: float = 30.0) -> str:
    """Formatea segundos como HH:MM:SS:FF.

    Un fps en cero —o menor que 0.5, que redondea a cero— dividía entre cero
    en la barra de estado apenas se abría un proyecto dañado.
    """
    fps = fps if fps and fps > 0 else 30.0
    base = max(1, round(fps))
    seconds = max(0.0, seconds) if seconds == seconds else 0.0
    total_frames = round(seconds * fps)
    frames = int(total_frames % base)
    total_seconds = int(total_frames // base)
    return (
        f"{total_seconds // 3600:02d}:"
        f"{total_seconds // 60 % 60:02d}:"
        f"{total_seconds % 60:02d}:"
        f"{frames:02d}"
    )

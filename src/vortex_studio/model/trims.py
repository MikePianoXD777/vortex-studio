"""Las ediciones de Premiere que mueven lo demás: ripple, rolling, slide, stretch…

Python puro, sin Qt: la ventana y el timeline solo deciden *cuándo* se
llaman. Todo trabaja sobre la secuencia en vivo (el historial guarda una
foto después) y respeta las pistas bloqueadas.

Lo que comparten casi todas es el **sync lock** de Premiere, que aquí viene
siempre puesto: si una edición abre o cierra tiempo en una pista, todas las
demás pistas desbloqueadas se recorren lo mismo, para que el video, su audio
y la música sigan en su lugar unos respecto de otros. Una pista donde
recorrerse haría encimar dos clips —una música que pasa por debajo del corte,
por ejemplo— se queda quieta en vez de pisar nada.

- `ripple_trim`: recortar un borde y que lo de después se recorra (`B`).
- `roll_edit`: mover un corte entre dos clips pegados sin cambiar la
  duración total (`N`).
- `slide`: mover un clip entre sus vecinos, que se acortan y alargan (`U`).
- `rate_stretch`: estirar un clip cambiando su velocidad (`R`).
- `extract_range` / `lift_range`: quitar un tramo cerrando el hueco o
  dejándolo (las `'` y `;` de Premiere). Sobre esto se arman `Q` y `W`.
- `insert_items` / `overwrite_items`: poner material en el playhead
  empujando lo de después o pisándolo (las `,` y `.`).
- `edit_points`, `next_edit`, `previous_edit`: los cortes, para `↑` y `↓`.
"""

from __future__ import annotations

import copy

from vortex_studio.model.commands import new_link, overwrite, split_item, trim_head
from vortex_studio.model.project import SPEED_MAX, SPEED_MIN, Clip, Sequence

EPS = 1e-6


# --- pistas ---------------------------------------------------------------

def _tracks(sequence: Sequence, tracks=None) -> list:
    """Las pistas desbloqueadas, o solo las pedidas (por objeto)."""
    if tracks is None:
        return [t for t in sequence.tracks if not t.locked]
    return [t for t in sequence.tracks if not t.locked and any(t is x for x in tracks)]


def targeted(sequence: Sequence) -> list:
    """Las pistas de destino (el resaltado V1/A1 de Premiere), desbloqueadas.

    Si el usuario apagó todas, se toman todas: una edición que no hace nada
    porque no hay destino se siente como un error, no como una decisión.
    """
    destino = [t for t in sequence.tracks if getattr(t, "target", True) and not t.locked]
    return destino or [t for t in sequence.tracks if not t.locked]


def _is_in(item, grupo) -> bool:
    return any(item is x for x in grupo)


def _with_linked(sequence: Sequence, pistas: list, a: float, b: float) -> list:
    """Las pistas pedidas más las de los enlazados de lo que tocan entre `a` y `b`.

    Sin esto, con A1 apagada como destino, extraer o insertar en V1 cortaba
    el video y dejaba su audio entero: quedaban desfasados para siempre.
    Premiere edita el par junto; aquí igual (si la pista no está bloqueada).
    """
    salida = list(pistas)
    for track in pistas:
        for clip in track.clips:
            toca = (clip.start < b - EPS and clip.end > a + EPS) if b > a else \
                   (clip.start < a - EPS < clip.end - 2 * EPS)
            if not toca or not getattr(clip, "link", ""):
                continue
            for otro in sequence.linked(clip):
                pista = sequence.track_of(otro)
                if pista is not None and not pista.locked and not _is_in(pista, salida):
                    salida.append(pista)
    return salida


def _room_left(track, t: float, skip=()) -> float:
    """Cuánto se puede recorrer a la izquierda lo que empieza en `t` o después.

    Es el hueco entre `t` y el final del último clip que se queda quieto.
    """
    quietos = [c for c in track.clips if c.start < t - EPS and not _is_in(c, skip)]
    fin = max((c.end for c in quietos), default=0.0)
    return max(0.0, t - fin)


def shift_after(sequence: Sequence, t: float, delta: float, skip=(), tracks=None) -> list:
    """Recorre `delta` todo lo que empieza en `t` o después, pista por pista.

    Devuelve las pistas que se recorrieron. Hacia la izquierda, una pista sin
    hueco suficiente se queda quieta (ver el docstring del módulo).
    """
    movidas = []
    if abs(delta) < 1e-12:
        return movidas
    for track in _tracks(sequence, tracks):
        siguientes = [c for c in track.clips if c.start >= t - EPS and not _is_in(c, skip)]
        if not siguientes:
            continue
        if delta < 0 and _room_left(track, t, skip) < -delta - EPS:
            continue
        for clip in siguientes:
            clip.start = max(0.0, clip.start + delta)
        track.clips.sort(key=lambda c: c.start)
        movidas.append(track)
    return movidas


# --- cortes ---------------------------------------------------------------

def edit_points(sequence: Sequence, tracks=None) -> list[float]:
    """Todos los inicios y finales de clip, sin repetir, en orden."""
    puntos: set[float] = set()
    for track in (sequence.tracks if tracks is None else tracks):
        for clip in track.clips:
            puntos.add(round(clip.start, 6))
            puntos.add(round(clip.end, 6))
    return sorted(puntos)


def next_edit(sequence: Sequence, t: float, tracks=None) -> float | None:
    return next((p for p in edit_points(sequence, tracks) if p > t + EPS), None)


def previous_edit(sequence: Sequence, t: float, tracks=None) -> float | None:
    return next((p for p in reversed(edit_points(sequence, tracks)) if p < t - EPS), None)


# --- material -------------------------------------------------------------

def _material_left(clip, source_duration) -> float:
    """Segundos de línea de tiempo que le quedan al clip después de su final."""
    if not isinstance(clip, Clip) or clip.speed <= 0:
        return 0.0 if isinstance(clip, Clip) else float("inf")
    if source_duration is None:
        return float("inf")
    usado = clip.in_point + clip.duration * clip.speed
    return max(0.0, (source_duration - usado) / clip.speed)


def _material_before(clip) -> float:
    """Segundos de línea de tiempo que hay antes de la cabeza del clip."""
    if not isinstance(clip, Clip):
        return float("inf")       # textos e imágenes se estiran lo que sea
    if clip.speed <= 0:
        return 0.0
    return clip.in_point / clip.speed


def _duration_of(source_duration, clip):
    if source_duration is None or not isinstance(clip, Clip):
        return None
    try:
        return source_duration(clip)
    except Exception:
        return None


# --- ripple ---------------------------------------------------------------

def ripple_trim(sequence: Sequence, item, edge: str, edge_time: float,
                partners=(), source_duration=None) -> float:
    """Recorta un borde hasta `edge_time` y recorre lo que sigue.

    `edge` es "inicio" o "fin". En la cabeza, el clip se queda donde empieza
    y lo que cambia es desde qué punto del archivo se lee: igual que la
    herramienta ripple de Premiere, el hueco nunca aparece. `partners` son
    los enlazados que comparten ese borde y se recortan igual.

    Devuelve cuánto cambió la duración (negativo = se acortó).
    """
    minimo = sequence.frame_duration
    grupo = [item, *[p for p in partners if p is not item]]
    fin_viejo = item.end

    if edge == "fin":
        nuevo = edge_time - item.start
        nuevo = max(minimo, nuevo)
        for clip in grupo:
            limite = clip.duration + _material_left(clip, _duration_of(source_duration, clip))
            nuevo = min(nuevo, limite)
        delta = nuevo - item.duration
        if abs(delta) < 1e-9:
            return 0.0
        for clip in grupo:
            clip.duration = max(minimo, clip.duration + delta)
        shift_after(sequence, fin_viejo, delta, skip=grupo)
        return delta

    # Cabeza: quitar `quitar` segundos (negativo = alargar hacia atrás).
    quitar = edge_time - item.start
    quitar = min(quitar, item.duration - minimo)
    for clip in grupo:
        quitar = max(quitar, -_material_before(clip))
        quitar = min(quitar, clip.duration - minimo)
    if abs(quitar) < 1e-9:
        return 0.0
    for clip in grupo:
        inicio = clip.start
        trim_head(clip, quitar)
        clip.start = inicio
    shift_after(sequence, fin_viejo, -quitar, skip=grupo)
    return -quitar


# --- rolling --------------------------------------------------------------

def neighbors(track, item) -> tuple:
    """(el de antes pegado, el de después pegado) dentro de la pista."""
    antes = despues = None
    for otro in track.clips:
        if otro is item:
            continue
        if abs(otro.end - item.start) < 1e-4:
            antes = otro
        elif abs(otro.start - item.end) < 1e-4:
            despues = otro
    return antes, despues


def roll_edit(sequence: Sequence, left, right, edit_time: float,
              pairs=(), source_duration=None) -> float:
    """Mueve el corte entre `left` y `right` a `edit_time`.

    Uno se alarga lo que el otro se acorta: la secuencia dura lo mismo y nada
    más se mueve. `pairs` son otros pares (izquierdo, derecho) que comparten
    el mismo corte —el audio enlazado— y se ruedan igual. Devuelve cuánto se
    movió el corte.
    """
    minimo = sequence.frame_duration
    corte = left.end
    todos = [(left, right), *[p for p in pairs if p[0] is not left]]
    delta = edit_time - corte
    for izq, der in todos:
        if izq is not None:
            delta = max(delta, minimo - izq.duration)
            delta = min(delta, _material_left(izq, _duration_of(source_duration, izq)))
        if der is not None:
            delta = min(delta, der.duration - minimo)
            delta = max(delta, -_material_before(der))
    if abs(delta) < 1e-9:
        return 0.0
    for izq, der in todos:
        if izq is not None:
            izq.duration += delta
        if der is not None:
            trim_head(der, delta)
    return delta


# --- slide ----------------------------------------------------------------

def _slide_range(sequence: Sequence, track, item, source_duration) -> tuple[float, float]:
    """Cuánto se puede deslizar `item` a la izquierda (negativo) y a la derecha."""
    minimo = sequence.frame_duration
    antes, despues = neighbors(track, item)
    if antes is not None:
        izquierda = -(antes.duration - minimo)
    else:
        previos = [c for c in track.clips if c is not item and c.end <= item.start + EPS]
        izquierda = -(item.start - max((c.end for c in previos), default=0.0))
    if despues is not None:
        izquierda = max(izquierda, -_material_before(despues))
        derecha = despues.duration - minimo
    else:
        siguientes = [c for c in track.clips if c is not item and c.start >= item.end - EPS]
        derecha = (min(c.start for c in siguientes) - item.end) if siguientes else float("inf")
    if antes is not None:
        derecha = min(derecha, _material_left(antes, _duration_of(source_duration, antes)))
    return izquierda, derecha


def slide(sequence: Sequence, item, delta: float, partners=(), source_duration=None) -> float:
    """Desliza el clip entre sus vecinos sin cambiar lo que se ve de él.

    El de la izquierda se alarga o se acorta, el de la derecha empieza antes
    o después, y la duración total no cambia: la herramienta slide (`U`) de
    Premiere. Devuelve cuánto se movió.
    """
    grupo = [item, *[p for p in partners if p is not item]]
    for clip in grupo:
        track = sequence.track_of(clip)
        if track is None:
            continue
        izquierda, derecha = _slide_range(sequence, track, clip, source_duration)
        delta = max(izquierda, min(derecha, delta))
    if abs(delta) < 1e-9:
        return 0.0
    for clip in grupo:
        track = sequence.track_of(clip)
        if track is None:
            continue
        antes, despues = neighbors(track, clip)
        clip.start += delta
        if antes is not None:
            antes.duration += delta
        if despues is not None:
            trim_head(despues, delta)
        track.clips.sort(key=lambda c: c.start)
    return delta


# --- rate stretch ---------------------------------------------------------

def rate_stretch(sequence: Sequence, item, edge: str, edge_time: float, partners=()) -> float:
    """Estira o encoge el clip cambiando su velocidad: entra el mismo material.

    Es la herramienta de ajuste de velocidad (`R`) de Premiere: lo que se ve
    empieza y termina en el mismo cuadro del archivo, solo que más rápido o
    más lento. No pasa de los vecinos. Devuelve la velocidad nueva.
    """
    if not isinstance(item, Clip) or item.speed <= 0:
        return getattr(item, "speed", 1.0)
    grupo = [item, *[p for p in partners if p is not item and isinstance(p, Clip)]]
    material = item.duration * item.speed
    minimo, maximo = material / SPEED_MAX, material / SPEED_MIN

    if edge == "fin":
        nueva = edge_time - item.start
    else:
        nueva = item.end - edge_time
    nueva = max(minimo, min(maximo, nueva))

    # Sin pisar a los vecinos.
    for clip in grupo:
        track = sequence.track_of(clip)
        if track is None:
            continue
        if edge == "fin":
            siguientes = [c.start for c in track.clips if c is not clip and c.start >= clip.end - EPS]
            if siguientes:
                nueva = min(nueva, min(siguientes) - clip.start)
        else:
            previos = [c.end for c in track.clips if c is not clip and c.end <= clip.start + EPS]
            nueva = min(nueva, clip.end - max(previos, default=0.0))
    nueva = max(sequence.frame_duration, nueva)

    velocidad = max(SPEED_MIN, min(SPEED_MAX, material / nueva))
    for clip in grupo:
        fin = clip.end
        clip.retime(velocidad)
        if edge != "fin":
            clip.start = max(0.0, fin - clip.duration)
    return velocidad


# --- extender -------------------------------------------------------------

def extend_to(sequence: Sequence, item, t: float, partners=(), source_duration=None) -> bool:
    """Lleva el borde más cercano del clip hasta `t`, sin recorrer nada (`E`).

    No pasa de los vecinos ni del material que hay en el archivo.
    """
    track = sequence.track_of(item)
    if track is None:
        return False
    grupo = [item, *[p for p in partners if p is not item]]
    minimo = sequence.frame_duration
    if abs(t - item.end) <= abs(t - item.start):
        nuevo = max(minimo, t - item.start)
        for clip in grupo:
            pista = sequence.track_of(clip)
            siguientes = [c.start for c in pista.clips if c is not clip and c.start >= clip.end - EPS]
            tope = (min(siguientes) - clip.start) if siguientes else float("inf")
            nuevo = min(nuevo, tope, clip.duration + _material_left(
                clip, _duration_of(source_duration, clip)))
        delta = nuevo - item.duration
        if abs(delta) < 1e-9:
            return False
        for clip in grupo:
            clip.duration += delta
        return True
    quitar = min(t - item.start, item.duration - minimo)
    for clip in grupo:
        pista = sequence.track_of(clip)
        previos = [c.end for c in pista.clips if c is not clip and c.end <= clip.start + EPS]
        quitar = max(quitar, max(previos, default=0.0) - clip.start, -_material_before(clip))
    if abs(quitar) < 1e-9:
        return False
    for clip in grupo:
        trim_head(clip, quitar)
    return True


# --- tramos ---------------------------------------------------------------

def _cut_range(sequence: Sequence, a: float, b: float, tracks) -> bool:
    """Parte en `a` y en `b` y quita lo que queda en medio. Dice si quitó algo."""
    quitado = False
    enlaces: dict[str, str] = {}
    for track in tracks:
        for clip in list(track.clips):
            if clip.end <= a + EPS or clip.start >= b - EPS:
                continue
            medio = clip
            if clip.start < a - EPS:
                medio = split_item(sequence, clip, a)
            if medio is not None and medio.end > b + EPS:
                cola = split_item(sequence, medio, b)
                if cola is not None and getattr(cola, "link", ""):
                    # Las colas de un mismo par siguen enlazadas entre sí.
                    cola.link = enlaces.setdefault(cola.link, new_link())
            if medio is not None:
                track.clips = [c for c in track.clips if c is not medio]
                quitado = True
    return quitado


def lift_range(sequence: Sequence, a: float, b: float, tracks=None) -> bool:
    """Quita lo que hay entre `a` y `b` y deja el hueco (Elevar, `;`)."""
    if b - a < EPS:
        return False
    pistas = _tracks(sequence, tracks)
    return _cut_range(sequence, a, b, _with_linked(sequence, pistas, a, b))


def extract_range(sequence: Sequence, a: float, b: float, tracks=None) -> bool:
    """Quita lo que hay entre `a` y `b` y cierra el hueco (Extraer, `'`).

    Las pistas que no se cortaron también se recorren —el sync lock—, salvo
    las que no tengan hueco para hacerlo.
    """
    if b - a < EPS:
        return False
    pistas = _with_linked(sequence, _tracks(sequence, tracks), a, b)
    quitado = _cut_range(sequence, a, b, pistas)
    # Tras cortar, lo que empieza en `b` o después baja a `a`. En las pistas
    # cortadas el hueco ya existe; en las demás, `shift_after` lo comprueba.
    for track in _tracks(sequence):
        siguientes = [c for c in track.clips if c.start >= b - EPS]
        if not siguientes:
            continue
        if _room_left(track, b) < (b - a) - EPS:
            continue
        for clip in siguientes:
            clip.start -= (b - a)
        track.clips.sort(key=lambda c: c.start)
        quitado = True
    return quitado


def ripple_to_playhead(sequence: Sequence, t: float, which: str, tracks=None) -> float | None:
    """`Q` (which="previo") y `W` ("siguiente") de Premiere.

    Q quita desde el corte anterior hasta el playhead; W, desde el playhead
    hasta el corte siguiente. Los cortes que cuentan son los de las pistas de
    destino. Devuelve dónde debe quedar el playhead, o None si no hizo nada.
    """
    pistas = tracks if tracks is not None else targeted(sequence)
    if which == "previo":
        corte = previous_edit(sequence, t, pistas)
        if corte is None or not extract_range(sequence, corte, t, pistas):
            return None
        return corte
    corte = next_edit(sequence, t, pistas)
    if corte is None or not extract_range(sequence, t, corte, pistas):
        return None
    return t


# --- poner material -------------------------------------------------------

def insert_items(sequence: Sequence, placements, t: float) -> bool:
    """Pone los elementos en `t` empujando todo lo que sigue (Insertar, `,`).

    `placements` es una lista de (pista, elemento) con los elementos ya
    armados, empezando en 0 relativo a `t`. Lo que cruza el playhead en las
    pistas que reciben material se parte en dos, y todas las pistas
    desbloqueadas se recorren lo que dura lo insertado.
    """
    if not placements:
        return False
    largo = max(item.start + item.duration for _, item in placements)
    if largo <= EPS:
        return False
    destino = [track for track, _ in placements]
    # Lo que se parte: las pistas que reciben y las de los enlazados de lo partido.
    destino = _with_linked(sequence, _tracks(sequence, destino), t, t)
    enlaces: dict[str, str] = {}
    for track in destino:
        for clip in list(track.clips):
            if clip.start < t - EPS < clip.end - 2 * EPS:
                cola = split_item(sequence, clip, t)
                if cola is not None and getattr(cola, "link", ""):
                    cola.link = enlaces.setdefault(cola.link, new_link())
    # Recorrer: en todas las pistas desbloqueadas, lo que empieza en `t`.
    for track in _tracks(sequence):
        partidos = [c for c in track.clips if c.start < t - EPS < c.end - 2 * EPS]
        if partidos and not _is_in(track, destino):
            continue        # una música que cruza el punto no se parte ni se mueve
        for clip in track.clips:
            if clip.start >= t - EPS:
                clip.start += largo
        track.clips.sort(key=lambda c: c.start)
    for track, item in placements:
        item.start = t + item.start
        track.add(item)
    _drop_slivers(sequence, destino)
    return True


def overwrite_items(sequence: Sequence, placements, t: float) -> bool:
    """Pone los elementos en `t` pisando lo que haya (Sobrescribir, `.`)."""
    if not placements:
        return False
    for track, item in placements:
        item.start = t + item.start
        track.add(item)
        overwrite(track, item)
    _drop_slivers(sequence, [track for track, _ in placements])
    return True


def _drop_slivers(sequence: Sequence, pistas) -> None:
    """Quita los restos de menos de medio cuadro que deja pisar casi en un corte.

    Un clip de 3 ms no se ve, no se puede agarrar y estorba a Q, W y ↑/↓.
    """
    minimo = sequence.frame_duration / 2
    for track in pistas:
        track.clips = [c for c in track.clips if c.duration >= minimo]


# --- seleccionar ----------------------------------------------------------

def select_forward(sequence: Sequence, t: float, track=None, backward: bool = False) -> list:
    """Todo lo que está desde `t` en adelante (o hacia atrás), como `A`/`Shift+A`.

    Con `track`, solo en esa pista (Premiere: Mayús+clic con la herramienta).
    """
    if track is not None and track.locked:
        return []           # una pista bloqueada no se arrastra
    pistas = [track] if track is not None else [p for p in sequence.tracks if not p.locked]
    salida = []
    for pista in pistas:
        for clip in pista.clips:
            if (clip.start <= t + EPS) if backward else (clip.end > t + EPS):
                salida.append(clip)
    salida.sort(key=lambda c: c.start)
    return salida


def copy_for_insert(item):
    """Una copia del elemento lista para `insert_items`: empezando en 0."""
    nuevo = copy.deepcopy(item)
    nuevo.start = 0.0
    if hasattr(nuevo, "uid"):
        import uuid
        nuevo.uid = uuid.uuid4().hex[:12]
    return nuevo

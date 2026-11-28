"""El enlace entre las composiciones y quien las pinta (un «Dynamic Link»).

El editor de video pinta un clip de composición desde varios lados: la vista
previa, la exportación, la cola de render y la caché, algunos en otros hilos.
En vez de pasarle las composiciones a cada uno, todos piden el cuadro aquí:

- `publish(comp)` deja una **copia congelada** de la composición, con su
  revisión (una huella del contenido). Lo llama quien la crea o la edita.
- `frame(comp_id, t, ancho)` devuelve el cuadro de esa copia. Cada hilo tiene
  su propio compositor (las cachés no se comparten entre hilos).
- `revision(comp_id)` cambia cuando cambia la composición: es lo que usa el
  editor para saber que un clip se ve distinto aunque el clip no cambió.
- `freeze()` / `pin()` fijan en un hilo las copias de un momento dado: una
  exportación en la cola pinta la composición como estaba al encolarla.

Las imágenes de todas las composiciones viven en `STORE`, un almacén por
contenido (el id es la huella de los píxeles): dos proyectos con la misma
imagen la comparten y nunca chocan.

Este módulo no importa Qt hasta que se pide un cuadro.
"""

from __future__ import annotations

import hashlib
import json
import threading

from vortex_studio.design.model import Composition, comp_to_dict
from vortex_studio.photo.assets import AssetStore

STORE = AssetStore()

_lock = threading.RLock()
_comps: dict[str, tuple[Composition, str]] = {}
_resolved: dict[tuple, Composition] = {}
_local = threading.local()
_listeners: list = []


def _rev(comp: Composition) -> str:
    datos = json.dumps(comp_to_dict(comp), sort_keys=True, default=str)
    return hashlib.sha1(datos.encode("utf-8")).hexdigest()[:12]


def publish(comp: Composition) -> str:
    """Deja disponible el estado actual de la composición. Devuelve su revisión."""
    rev = _rev(comp)
    with _lock:
        actual = _comps.get(comp.id)
        if actual is not None and actual[1] == rev:
            return rev
        _comps[comp.id] = (comp.copy(), rev)
        for clave in [k for k in _resolved if k[0] == comp.id]:
            del _resolved[clave]
    for aviso in list(_listeners):
        try:
            aviso(comp.id)
        except Exception:
            pass
    return rev


def forget(comp_id: str) -> None:
    with _lock:
        _comps.pop(comp_id, None)
        for clave in [k for k in _resolved if k[0] == comp_id]:
            del _resolved[clave]


def listen(callback) -> None:
    """`callback(comp_id)` cada vez que una composición cambia (en el hilo que publica)."""
    if callback not in _listeners:
        _listeners.append(callback)


def unlisten(callback) -> None:
    if callback in _listeners:
        _listeners.remove(callback)


def _entry(comp_id: str):
    fijas = getattr(_local, "pinned", None)
    if fijas is not None and comp_id in fijas:
        return fijas[comp_id]
    with _lock:
        return _comps.get(comp_id)


def get(comp_id: str) -> Composition | None:
    """La copia congelada. No se modifica: para editar, `.copy()`."""
    e = _entry(comp_id)
    return e[0] if e else None


def revision(comp_id: str) -> str:
    e = _entry(comp_id)
    return e[1] if e else ""


def duration(comp_id: str) -> float:
    e = _entry(comp_id)
    return e[0].duration if e else 0.0


def freeze() -> dict:
    """Las copias de este momento, para fijarlas en otro hilo con `pin`."""
    with _lock:
        return dict(_comps)


def pin(frozen: dict | None, cache_bytes: int | None = None) -> None:
    """Fija (o suelta, con None) las composiciones que ve este hilo.

    `cache_bytes` le pone tope a la caché del compositor de este hilo: una
    exportación por segmentos abre varios hilos a la vez, y con la caché
    completa en cada uno (288 MB) seis hilos se comerían la memoria."""
    _local.pinned = frozen
    _local.budget = cache_bytes
    _local.renderer = None


def published_ids() -> set[str]:
    with _lock:
        return set(_comps)


def assets_in_use() -> set[str]:
    with _lock:
        usados: set[str] = set()
        for comp, _ in _comps.values():
            usados |= comp.assets()
        return usados


def resolved(comp_id: str, overrides: dict | None = None) -> Composition | None:
    """La composición con los cambios de un clip aplicados y sus cajas
    ajustadas al texto. Se recuerda por (revisión, cambios)."""
    e = _entry(comp_id)
    if e is None:
        return None
    comp, rev = e
    from vortex_studio.design import layout

    clave = (comp_id, rev, json.dumps(overrides or {}, sort_keys=True, default=str))
    with _lock:
        lista = _resolved.get(clave)
    if lista is not None:
        return lista
    lista = comp
    if overrides or layout.needs_layout(comp):
        lista = comp.copy()
        layout.apply_overrides(lista, overrides or {})
        layout.apply_hug(lista)
    with _lock:
        if len(_resolved) > 256:
            _resolved.clear()
        _resolved[clave] = lista
    return lista


CACHE_BYTES = 160 * 1024 * 1024         # contenido de capas, por hilo
FRAME_BYTES = 128 * 1024 * 1024         # cuadros enteros, por hilo
SEGMENT_CACHE_BYTES = 64 * 1024 * 1024  # todo junto, en un hilo de segmento


def renderer():
    """El compositor de este hilo."""
    r = getattr(_local, "renderer", None)
    if r is None:
        from vortex_studio.design.render import CompRenderer

        tope = getattr(_local, "budget", None)
        if tope:
            # El compositor le da además la mitad de `capas` al motor de Photo:
            # 50 % + 25 % + 25 % de cuadros = el tope completo, no más.
            capas, cuadros = int(tope * 0.5), int(tope * 0.25)
        else:
            capas, cuadros = CACHE_BYTES, FRAME_BYTES
        r = _local.renderer = CompRenderer(STORE, max_cache_bytes=capas, max_frame_bytes=cuadros)
    return r


def frame(comp_id: str, t: float, width: int, overrides: dict | None = None):
    """El cuadro de la composición en `t`, con `width` píxeles de ancho.
    `None` si la composición no está. La imagen no se modifica (viene de caché)."""
    comp = resolved(comp_id, overrides)
    if comp is None:
        return None
    # El último cuadro se sostiene: un clip más largo que su composición no parpadea.
    t = min(max(0.0, t), max(0.0, comp.duration - comp.frame * 0.5))
    escala = max(1, int(width)) / max(1, comp.width)
    return renderer().render(comp, t, escala, frozen=True)

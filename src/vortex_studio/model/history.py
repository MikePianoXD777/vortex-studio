"""Historial de deshacer y rehacer.

Guarda instantáneas completas de la secuencia en vez de operaciones
reversibles. Con proyectos de este tamaño una instantánea son unos pocos
kilobytes, y a cambio es imposible que deshacer deje el proyecto en un
estado que nunca existió — que es el error clásico de los historiales que
invierten operación por operación.

Reutiliza la misma serialización del archivo .vortex: si algo se guarda,
se deshace igual.
"""

from __future__ import annotations

from vortex_studio.model.project import Sequence
from vortex_studio.model.serialize import sequence_from_dict, sequence_to_dict

LIMIT = 100


class History:
    def __init__(self, limit: int = LIMIT) -> None:
        # Cada estado: etiqueta, instantánea y las secuencias que nacieron con él.
        self._states: list[tuple[str, dict, frozenset]] = []
        self._index = -1
        self._limit = limit
        # Lo que no es de la secuencia pero también se deshace (las carpetas del
        # panel Proyecto). `extra()` da lo que cambió en este paso (un dict
        # `{"antes": …, "despues": …}` o None) y `extra_apply(lado)` aplica uno
        # de los dos lados. Solo es el cambio del paso, no el estado completo:
        # las carpetas son del proyecto y cada secuencia tiene su historial, y
        # deshacer en una no puede borrar lo que se hizo en otra.
        self.extra = None
        self.extra_apply = None
        self._extras: list = [None]

    def reset(self, sequence: Sequence) -> None:
        """Arranca el historial desde este estado, sin nada que deshacer."""
        self._states = [("Inicio", sequence_to_dict(sequence), frozenset())]
        self._extra_now()            # lo pendiente queda como estado de partida
        self._extras = [None]
        self._index = 0

    def push(self, sequence: Sequence, label: str, creates=()) -> None:
        """Registra un cambio ya aplicado.

        Si veníamos de deshacer, lo que estaba adelante se descarta: acaba
        de nacer una rama nueva y la vieja ya no es alcanzable.

        `creates` son los ids de las secuencias que nacieron con este cambio
        —Anidar, Multicámara—. La instantánea es de una sola secuencia y no
        las trae: el historial solo recuerda que son de este paso, para que
        deshacerlo las aparte y rehacerlo las regrese (ver
        `MainWindow._restore`), y ningún otro paso las toque.
        """
        snapshot = sequence_to_dict(sequence)
        creadas = frozenset(creates)
        extra = self._extra_now()
        if self._index >= 0 and snapshot == self._states[self._index][1] and not creadas \
                and extra is None:
            return  # nada cambió de verdad

        del self._states[self._index + 1:]
        del self._extras[self._index + 1:]
        self._states.append((label, snapshot, creadas))
        self._extras.append(extra)

        if len(self._states) > self._limit:
            self._states.pop(0)
            self._extras.pop(0)
        self._index = len(self._states) - 1

    def _extra_now(self):
        return self.extra() if self.extra is not None else None

    def _apply_extra(self, indice: int, lado: str) -> None:
        delta = self._extras[indice] if 0 <= indice < len(self._extras) else None
        if delta and self.extra_apply is not None:
            self.extra_apply(delta[lado])

    @property
    def can_undo(self) -> bool:
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        return self._index < len(self._states) - 1

    @property
    def undo_label(self) -> str:
        return self._states[self._index][0] if self.can_undo else ""

    @property
    def redo_label(self) -> str:
        return self._states[self._index + 1][0] if self.can_redo else ""

    @property
    def undo_creates(self) -> frozenset:
        """Las secuencias que nacieron con el paso que deshacer quitaría."""
        return self._states[self._index][2] if self.can_undo else frozenset()

    @property
    def redo_creates(self) -> frozenset:
        """Las secuencias que nacieron con el paso que rehacer volvería a poner."""
        return self._states[self._index + 1][2] if self.can_redo else frozenset()

    def undo(self) -> Sequence | None:
        if not self.can_undo:
            return None
        self._apply_extra(self._index, "antes")
        self._index -= 1
        return sequence_from_dict(self._states[self._index][1])

    def redo(self) -> Sequence | None:
        if not self.can_redo:
            return None
        self._index += 1
        self._apply_extra(self._index, "despues")
        return sequence_from_dict(self._states[self._index][1])

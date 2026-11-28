"""El historial de una composición: instantáneas de `comp_to_dict`.

La misma interfaz que `photo.history.PhotoHistory`, para que la sesión de
Diseño lo use donde la de Photo usa el suyo. Las imágenes no se copian: están
en el almacén, y las instantáneas solo guardan sus ids.
"""

from __future__ import annotations

import copy

from vortex_studio.design.model import Composition, comp_from_dict, comp_to_dict

LIMIT = 100


class CompHistory:
    def __init__(self, limit: int = LIMIT) -> None:
        self.limit = max(1, int(limit))
        self._steps: list[tuple[str, dict]] = []
        self._pos = -1

    def reset(self, comp: Composition) -> None:
        self._steps = [("Inicio", comp_to_dict(comp))]
        self._pos = 0

    def push(self, comp: Composition, label: str = "") -> bool:
        """Registra el estado actual. Un estado idéntico no agrega paso."""
        estado = comp_to_dict(comp)
        if self._pos < 0:
            self.reset(comp)
            return False
        if estado == self._steps[self._pos][1]:
            return False
        del self._steps[self._pos + 1:]
        self._steps.append((label, estado))
        while len(self._steps) > self.limit + 1:
            self._steps.pop(0)
        self._pos = len(self._steps) - 1
        return True

    @property
    def can_undo(self) -> bool:
        return self._pos > 0

    @property
    def can_redo(self) -> bool:
        return 0 <= self._pos < len(self._steps) - 1

    @property
    def undo_label(self) -> str:
        return self._steps[self._pos][0] if self.can_undo else ""

    @property
    def redo_label(self) -> str:
        return self._steps[self._pos + 1][0] if self.can_redo else ""

    def undo(self) -> Composition | None:
        if not self.can_undo:
            return None
        self._pos -= 1
        return comp_from_dict(copy.deepcopy(self._steps[self._pos][1]))

    def redo(self) -> Composition | None:
        if not self.can_redo:
            return None
        self._pos += 1
        return comp_from_dict(copy.deepcopy(self._steps[self._pos][1]))

    def assets_in_use(self) -> set[str]:
        usados: set[str] = set()
        for _, estado in self._steps:
            for capa in estado.get("layers", []):
                interna = capa.get("layer") or {}
                for campo in ("asset", "mask"):
                    if interna.get(campo):
                        usados.add(interna[campo])
        return usados

    def __len__(self) -> int:
        return len(self._steps)

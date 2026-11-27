"""Carpetas (bins) y etiquetas de color del panel Proyecto.

Como en Premiere: los medios se acomodan en carpetas anidadas y cada uno
puede llevar una etiqueta de color. Es solo organización: el archivo en el
disco no se mueve, y los clips del timeline no se enteran.

Todo se guarda en el proyecto (`carpetas` en el .vortex) con valor por
omisión, así que los proyectos viejos abren con todo en la raíz.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from vortex_studio.model.media import library_key

ROOT = ""        # el id de la «carpeta» raíz: el proyecto mismo

# Las etiquetas de Premiere, con sus colores. El índice es lo que se guarda;
# 0 es «sin etiqueta».
LABELS = (
    ("Sin etiqueta", ""),
    ("Violeta", "#9b6bd6"),
    ("Iris", "#5b7be0"),
    ("Caribe", "#2fb3c4"),
    ("Lavanda", "#b49ae0"),
    ("Cereza", "#d94b6a"),
    ("Mango", "#e8963c"),
    ("Bosque", "#4f9d5d"),
    ("Rosa", "#e87fb0"),
    ("Tango", "#e0643a"),
    ("Maíz", "#d8c24a"),
    ("Azul", "#3f6fd8"),
)


def label_name(indice: int) -> str:
    return LABELS[indice][0] if 0 <= indice < len(LABELS) else LABELS[0][0]


def label_color(indice: int) -> str:
    return LABELS[indice][1] if 0 <= indice < len(LABELS) else ""


@dataclass
class Folder:
    id: str
    name: str
    parent: str = ROOT


@dataclass
class Organizer:
    folders: dict[str, Folder] = field(default_factory=dict)
    placement: dict[str, str] = field(default_factory=dict)    # clave del medio -> carpeta
    labels: dict[str, int] = field(default_factory=dict)       # clave del medio -> etiqueta

    # --- consultas ------------------------------------------------------
    def folder_of(self, path) -> str:
        carpeta = self.placement.get(library_key(path), ROOT)
        return carpeta if carpeta in self.folders else ROOT

    def label_of(self, path) -> int:
        return self.labels.get(library_key(path), 0)

    def children(self, parent: str) -> list[Folder]:
        return sorted((f for f in self.folders.values() if f.parent == parent),
                      key=lambda f: f.name.lower())

    def path_of(self, folder_id: str) -> list[Folder]:
        """De la raíz a la carpeta, para la ruta de migas."""
        ruta, visto = [], set()
        while folder_id and folder_id in self.folders and folder_id not in visto:
            visto.add(folder_id)
            ruta.append(self.folders[folder_id])
            folder_id = self.folders[folder_id].parent
        return list(reversed(ruta))

    def descendants(self, folder_id: str) -> set[str]:
        salida, pendientes = set(), [folder_id]
        while pendientes:
            actual = pendientes.pop()
            for hija in self.children(actual):
                if hija.id not in salida:
                    salida.add(hija.id)
                    pendientes.append(hija.id)
        return salida

    @staticmethod
    def folder_key(folder_id: str) -> str:
        """La clave de la etiqueta de una carpeta (las de medios llevan su ruta)."""
        return f"carpeta:{folder_id}"

    def folder_label(self, folder_id: str) -> int:
        return self.labels.get(self.folder_key(folder_id), 0)

    def set_folder_label(self, folder_ids, indice: int) -> int:
        cambiados = 0
        for ident in folder_ids:
            clave = self.folder_key(ident)
            if ident not in self.folders or self.labels.get(clave, 0) == indice:
                continue
            if indice <= 0:
                self.labels.pop(clave, None)
            else:
                self.labels[clave] = indice
            cambiados += 1
        return cambiados

    # --- cambios --------------------------------------------------------
    def unique_name(self, parent: str, base: str, ignore: str = "") -> str:
        usados = {f.name.lower() for f in self.folders.values()
                  if f.parent == parent and f.id != ignore}
        nombre, n = base, 2
        while nombre.lower() in usados:
            nombre, n = f"{base} {n}", n + 1
        return nombre

    def new_folder(self, parent: str = ROOT, name: str = "Carpeta") -> Folder:
        if parent not in self.folders:
            parent = ROOT
        carpeta = Folder(uuid.uuid4().hex[:8], self.unique_name(parent, name.strip() or "Carpeta"),
                         parent)
        self.folders[carpeta.id] = carpeta
        return carpeta

    def rename(self, folder_id: str, name: str) -> bool:
        carpeta = self.folders.get(folder_id)
        name = name.strip()
        if carpeta is None or not name or name == carpeta.name:
            return False
        carpeta.name = self.unique_name(carpeta.parent, name, ignore=folder_id)
        return True

    def delete(self, folder_id: str) -> bool:
        """Borra la carpeta; lo que tenía (medios y carpetas) sube a su padre."""
        carpeta = self.folders.pop(folder_id, None)
        if carpeta is None:
            return False
        self.labels.pop(self.folder_key(folder_id), None)
        for otra in self.folders.values():
            if otra.parent == folder_id:
                otra.parent = carpeta.parent
        for clave, donde in list(self.placement.items()):
            if donde == folder_id:
                if carpeta.parent == ROOT:
                    del self.placement[clave]
                else:
                    self.placement[clave] = carpeta.parent
        return True

    def move_media(self, paths, folder_id: str) -> int:
        if folder_id and folder_id not in self.folders:
            folder_id = ROOT
        movidos = 0
        for path in paths:
            clave = library_key(path)
            if self.placement.get(clave, ROOT) == folder_id:
                continue
            if folder_id == ROOT:
                self.placement.pop(clave, None)
            else:
                self.placement[clave] = folder_id
            movidos += 1
        return movidos

    def move_folder(self, folder_id: str, parent: str) -> bool:
        carpeta = self.folders.get(folder_id)
        if carpeta is None or parent == folder_id or parent in self.descendants(folder_id):
            return False
        if parent and parent not in self.folders:
            parent = ROOT
        if carpeta.parent == parent:
            return False
        carpeta.parent = parent
        carpeta.name = self.unique_name(parent, carpeta.name, ignore=folder_id)
        return True

    def set_label(self, paths, indice: int) -> int:
        cambiados = 0
        for path in paths:
            clave = library_key(path)
            if self.labels.get(clave, 0) == indice:
                continue
            if indice <= 0:
                self.labels.pop(clave, None)
            else:
                self.labels[clave] = indice
            cambiados += 1
        return cambiados

    # --- guardado -------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "carpetas": [{"id": f.id, "name": f.name, "parent": f.parent}
                         for f in self.folders.values()],
            "ubicacion": dict(self.placement),
            "etiquetas": dict(self.labels),
        }

    @classmethod
    def from_dict(cls, data) -> "Organizer":
        """Tolerante: lo dañado se tira, nunca truena (un proyecto viejo trae None)."""
        org = cls()
        if not isinstance(data, dict):
            return org
        for fila in data.get("carpetas") or []:
            if isinstance(fila, dict) and fila.get("id") and fila.get("name"):
                org.folders[str(fila["id"])] = Folder(str(fila["id"]), str(fila["name"]),
                                                      str(fila.get("parent") or ROOT))
        for carpeta in org.folders.values():     # un padre que no existe sube a la raíz
            if carpeta.parent not in org.folders:
                carpeta.parent = ROOT
        for clave, donde in (data.get("ubicacion") or {}).items() \
                if isinstance(data.get("ubicacion"), dict) else []:
            if donde in org.folders:
                org.placement[str(clave)] = str(donde)
        for clave, valor in (data.get("etiquetas") or {}).items() \
                if isinstance(data.get("etiquetas"), dict) else []:
            try:
                valor = int(valor)
            except (TypeError, ValueError):
                continue
            if 0 < valor < len(LABELS):
                org.labels[str(clave)] = valor
        return org

    def copy(self) -> "Organizer":
        return Organizer.from_dict(self.to_dict())

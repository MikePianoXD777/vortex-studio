"""Guardar y abrir composiciones: dentro del proyecto y como plantillas.

Las composiciones viajan **dentro del `.vortex`**, en la llave `diseno`: una
lista de composiciones y las imágenes que usan. Un proyecto anterior no trae
esa llave y abre igual (sin composiciones); una versión anterior del editor
que abra un proyecto nuevo simplemente no la ve.

Las imágenes van comprimidas con zlib y en base64 (no PNG: comprimir así es
varias veces más rápido y no hace falta Qt, que el modelo no puede importar).
Como el id de una imagen es la huella de sus píxeles, lo ya comprimido se
recuerda y el autoguardado no vuelve a comprimir nada.

Una plantilla (`.vdiseno`) es el mismo formato con una sola composición.
"""

from __future__ import annotations

import base64
import json
import os
import re
import zlib
from pathlib import Path

import numpy as np

from vortex_studio.design import link
from vortex_studio.design.model import Composition, comp_from_dict, comp_to_dict

TEMPLATE_EXT = ".vdiseno"
_packed: dict[str, dict] = {}          # id de imagen → su forma comprimida


def _pack_asset(asset_id: str) -> dict | None:
    hecho = _packed.get(asset_id)
    if hecho is not None:
        return hecho
    try:
        px = link.STORE.get(asset_id)
    except KeyError:
        return None
    hecho = {"shape": list(px.shape),
             "z": base64.b64encode(zlib.compress(np.ascontiguousarray(px).tobytes(), 1))
             .decode("ascii")}
    if len(_packed) > 512:
        _packed.clear()
    _packed[asset_id] = hecho
    return hecho


def _unpack_asset(asset_id: str, datos) -> bool:
    if link.STORE.has(asset_id):
        return True
    try:
        forma = tuple(int(n) for n in datos["shape"])
        crudo = zlib.decompress(base64.b64decode(datos["z"]))
        px = np.frombuffer(crudo, np.uint8).reshape(forma)
    except Exception:
        return False            # imagen dañada: la capa no se dibuja, lo demás abre
    link.STORE.adopt(asset_id, px)
    return True


def pack(comps: list[Composition]) -> dict:
    """Las composiciones y sus imágenes, listas para JSON."""
    usados: set[str] = set()
    for c in comps:
        usados |= c.assets()
    recursos = {}
    for ident in sorted(usados):
        empacado = _pack_asset(ident)
        if empacado is not None:
            recursos[ident] = empacado
    return {"comps": [comp_to_dict(c) for c in comps], "recursos": recursos}


def unpack(data, publish: bool = True) -> list[Composition]:
    """Lo contrario de `pack`: deja las imágenes en el almacén y publica las
    composiciones en el enlace. Lo dañado se salta."""
    if not isinstance(data, dict):
        return []
    recursos = data.get("recursos")
    if isinstance(recursos, dict):
        for ident, datos in recursos.items():
            _unpack_asset(str(ident), datos)
    comps = []
    vistos: set[str] = set()
    crudas = data.get("comps")
    for cruda in crudas if isinstance(crudas, list) else []:
        if not isinstance(cruda, dict):
            continue
        comp = comp_from_dict(cruda)
        if comp.id in vistos:
            continue
        vistos.add(comp.id)
        comps.append(comp)
        if publish:
            link.publish(comp)
    return comps


# --- plantillas propias -----------------------------------------------------------

def templates_dir() -> Path:
    """La carpeta de las plantillas del usuario, en su configuración."""
    # La misma carpeta de los atajos y los ajustes (respeta `VORTEX_CONFIG_DIR`).
    from vortex_studio.ui.shortcuts import config_dir

    raiz = config_dir()
    carpeta = raiz / "plantillas-diseno"
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def _slug(nombre: str) -> str:
    limpio = re.sub(r"[^\w\- ]+", "", nombre, flags=re.UNICODE).strip().replace(" ", "-")
    return limpio[:60] or "plantilla"


def save_template(comp: Composition, name: str | None = None, folder: Path | None = None) -> Path:
    """«Exportar como plantilla»: guarda una copia de la composición, con sus
    imágenes, en la carpeta de plantillas. No pisa una que ya exista."""
    copia = comp.copy(new_identity=True)
    copia.name = (name or comp.name).strip() or "Plantilla"
    copia.category = copia.category or "Mis plantillas"
    carpeta = Path(folder) if folder is not None else templates_dir()
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{_slug(copia.name)}{TEMPLATE_EXT}"
    n = 2
    while ruta.exists():
        ruta = carpeta / f"{_slug(copia.name)}-{n}{TEMPLATE_EXT}"
        n += 1
    texto = json.dumps({"formato": 1, **pack([copia])}, ensure_ascii=False)
    temporal = ruta.with_name(f".{ruta.name}.{os.getpid()}.tmp")
    try:
        temporal.write_text(texto, encoding="utf-8")
        os.replace(temporal, ruta)
    finally:
        temporal.unlink(missing_ok=True)
    return ruta


def load_template(path) -> Composition | None:
    """Una plantilla del disco (sin publicarla: es un molde, se instancia)."""
    try:
        datos = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None
    comps = unpack(datos, publish=False)
    return comps[0] if comps else None


def user_templates(folder: Path | None = None) -> list[tuple[Path, Composition]]:
    carpeta = Path(folder) if folder is not None else templates_dir()
    salida = []
    for ruta in sorted(carpeta.glob(f"*{TEMPLATE_EXT}")):
        comp = load_template(ruta)
        if comp is not None:
            salida.append((ruta, comp))
    return salida


def delete_template(path) -> bool:
    try:
        Path(path).unlink()
        return True
    except OSError:
        return False

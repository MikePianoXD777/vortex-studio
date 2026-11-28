"""Guardar y abrir composiciones: dentro del proyecto y como plantillas.

Las composiciones viajan **dentro del `.vortex`**, en la llave `diseno`: una
lista de composiciones y las imágenes que usan. Un proyecto anterior no trae
esa llave y abre igual (sin composiciones); una versión anterior del editor
que abra un proyecto nuevo simplemente no la ve.

Las imágenes van como archivos de imagen comprimidos en base64: PNG, o
WebP/JPG de alta calidad si es una foto opaca grande, y reducidas si son más
grandes de lo que la composición puede mostrar (ver `MAX_SIDE`). Qt se importa
solo al codificar o decodificar una imagen: un proyecto sin imágenes en sus
composiciones no lo necesita. Lo ya codificado se recuerda (el id de una
imagen es la huella de sus píxeles), así que el autoguardado no recodifica.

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
# Tope de una imagen guardada: el doble del lado mayor de la composición que la
# usa (alcanza para acercarla al 200 %) y nunca más de 4096 px. Una foto de
# cámara de 6000 px en un gráfico de 1080p solo engordaba el proyecto.
MAX_SIDE = 4096
# Las fotos opacas grandes se guardan con pérdida (WebP, o JPG si el Qt de la
# máquina no trae WebP): pesan como diez veces menos y no se nota. Lo que tiene
# transparencia, los logos y las máscaras van siempre sin pérdida (PNG).
LOSSY_MIN_PIXELS = 1_000_000
LOSSY_QUALITY = 95

_packed: dict[str, dict] = {}                       # id de imagen → su forma codificada
_shrunk: dict[tuple[str, int], tuple[str, float]] = {}   # (id, tope) → (id reducido, factor)


def _encode_image(img, formato: str, calidad: int = -1) -> bytes | None:
    from PySide6.QtCore import QBuffer, QIODevice

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not img.save(buf, formato, calidad):
        return None
    return bytes(buf.data())


def _encode(px: np.ndarray) -> dict:
    """Los píxeles como archivo de imagen comprimido, en base64."""
    from PySide6.QtGui import QImage

    from vortex_studio.photo.io import _png_bytes
    from vortex_studio.photo.render import to_qimage

    gris = px.ndim == 2
    formato, datos = "png", _png_bytes(px)
    if (not gris and px.shape[0] * px.shape[1] >= LOSSY_MIN_PIXELS
            and int(px[..., 3].min()) == 255):
        rgb = to_qimage(px).convertToFormat(QImage.Format.Format_RGB888)
        for nombre in ("webp", "jpg"):
            con_perdida = _encode_image(rgb, nombre.upper(), LOSSY_QUALITY)
            if con_perdida:
                if len(con_perdida) < len(datos):
                    formato, datos = nombre, con_perdida
                break
    return {"fmt": formato, "gris": gris, "d": base64.b64encode(datos).decode("ascii")}


def _decode(datos) -> np.ndarray | None:
    if not isinstance(datos, dict):
        return None
    if "z" in datos:
        # Como se guardó en las primeras versiones: píxeles crudos con zlib.
        forma = tuple(int(n) for n in datos["shape"])
        return np.frombuffer(zlib.decompress(base64.b64decode(datos["z"])), np.uint8).reshape(forma)
    from PySide6.QtCore import QByteArray
    from PySide6.QtGui import QImage

    from vortex_studio.photo.render import from_qimage

    img = QImage.fromData(QByteArray(base64.b64decode(datos["d"])))
    if img.isNull():
        return None
    px = from_qimage(img)
    return np.ascontiguousarray(px[..., 0]) if datos.get("gris") else px


def _shrink(asset_id: str, tope: int) -> tuple[str, float]:
    """Si la imagen pasa de `tope` px de lado, deja empacada una copia reducida
    (con **otro id**: el id es la huella de los píxeles) y devuelve ese id y
    el factor. La imagen de la sesión no se toca."""
    hecho = _shrunk.get((asset_id, tope))
    if hecho is not None and (hecho[0] == asset_id or hecho[0] in _packed):
        return hecho
    px = link.STORE.get(asset_id)
    alto, ancho = px.shape[:2]
    if max(alto, ancho) <= tope:
        hecho = (asset_id, 1.0)
    else:
        from PySide6.QtCore import Qt

        from vortex_studio.photo.render import from_qimage, to_qimage

        factor = tope / max(alto, ancho)
        nw, nh = max(1, round(ancho * factor)), max(1, round(alto * factor))
        if px.ndim == 2:
            rgba = np.repeat(px[..., None], 4, axis=2)
            rgba[..., 3] = 255
        else:
            rgba = px
        chica = from_qimage(to_qimage(np.ascontiguousarray(rgba)).scaled(
            nw, nh, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        if px.ndim == 2:
            chica = np.ascontiguousarray(chica[..., 0])
        nuevo_id = link.STORE.hash_of(chica)
        _packed[nuevo_id] = _encode(chica)
        hecho = (nuevo_id, nw / ancho)
    if len(_shrunk) > 512:
        _shrunk.clear()
    _shrunk[(asset_id, tope)] = hecho
    return hecho


def _pack_asset(asset_id: str) -> dict | None:
    hecho = _packed.get(asset_id)
    if hecho is not None:
        return hecho
    try:
        px = link.STORE.get(asset_id)
    except KeyError:
        return None
    hecho = _encode(px)
    if len(_packed) > 512:
        _packed.clear()
        _shrunk.clear()
    _packed[asset_id] = hecho
    return hecho


def _unpack_asset(asset_id: str, datos) -> bool:
    if link.STORE.has(asset_id):
        return True
    try:
        px = _decode(datos)
    except Exception:
        px = None
    if px is None:
        return False            # imagen dañada: la capa no se dibuja, lo demás abre
    link.STORE.adopt(asset_id, px)
    # Al volver a guardar va el mismo archivo, sin recodificar: si no, una foto
    # guardada con pérdida perdería un poco más en cada guardado.
    if isinstance(datos, dict) and "d" in datos:
        _packed[asset_id] = datos
    return True


def pack(comps: list[Composition]) -> dict:
    """Las composiciones y sus imágenes, listas para JSON. Las imágenes más
    grandes de lo que hace falta se guardan reducidas (ver `MAX_SIDE`)."""
    topes: dict[str, int] = {}
    for c in comps:
        tope = min(MAX_SIDE, 2 * max(c.width, c.height))
        for ident in c.assets():
            topes[ident] = max(topes.get(ident, 0), tope)
    cambio: dict[str, tuple[str, float]] = {}
    recursos = {}
    for ident in sorted(topes):
        try:
            final, factor = _shrink(ident, topes[ident])
        except KeyError:
            continue                    # la imagen ya no está: la capa se guarda sin ella
        empacado = _pack_asset(final)
        if empacado is None:
            continue
        recursos[final] = empacado
        if final != ident:
            cambio[ident] = (final, factor)
    datos = [comp_to_dict(c) for c in comps]
    if cambio:
        for comp in datos:
            for capa in comp["layers"]:
                d = capa["layer"]
                if d.get("asset") in cambio:
                    d["asset"], factor = cambio[d["asset"]]
                    if d.get("crop"):
                        # El recorte va en píxeles de la imagen: se reduce con ella.
                        d["crop"] = [v * factor for v in d["crop"]]
                if d.get("mask") in cambio:
                    d["mask"] = cambio[d["mask"]][0]
    return {"comps": datos, "recursos": recursos}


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

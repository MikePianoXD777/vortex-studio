"""Ajustes del editor que no son del proyecto: se quedan entre sesiones.

Por ahora solo el interruptor de proxies. Es del editor y no del proyecto
porque depende de la máquina: el mismo proyecto se edita con proxies en la
laptop y sin ellos en la de escritorio.
"""

from __future__ import annotations

import json
import os
import shutil

from vortex_studio.ui.shortcuts import config_dir


def settings_path():
    return config_dir() / "ajustes.json"


def _read() -> tuple[dict, bool]:
    """Lo guardado y si se pudo leer bien. Sin archivo todavía es «bien» y vacío."""
    try:
        texto = settings_path().read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, True
    except OSError:
        return {}, False
    try:
        datos = json.loads(texto)
    except ValueError:
        return {}, False
    return (datos, True) if isinstance(datos, dict) else ({}, False)


def load_settings() -> dict:
    return _read()[0]


def save_settings(cambios: dict) -> None:
    datos, bien = _read()
    ruta = settings_path()
    if not bien and ruta.exists():
        # Un archivo que no se pudo leer se respalda antes de escribir encima:
        # puede tener algo que arreglar a mano.
        try:
            shutil.copy2(ruta, ruta.with_name(ruta.name + ".dañado"))
        except OSError:
            pass
    datos.update(cambios)
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        # Atómico: se escribe a un temporal y se pone en su lugar de un jalón,
        # así un corte a media escritura no deja el archivo cortado.
        temporal = ruta.with_name(ruta.name + ".tmp")
        temporal.write_text(json.dumps(datos, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temporal, ruta)
    except OSError:
        pass        # sin permiso de escritura, el ajuste vale solo esta sesión

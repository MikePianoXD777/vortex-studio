"""Las pruebas del modo Diseño comparten la aplicación Qt del banco, y cada
una deja el registro de composiciones (`design/link.py`, que es global) como
lo encontró."""

import pytest

from vortex_studio.design import link


@pytest.fixture(autouse=True, scope="session")
def _qt_del_banco(qapp):
    return qapp


@pytest.fixture(autouse=True)
def _registro_limpio():
    antes = set(link.published_ids())
    yield
    for ident in set(link.published_ids()) - antes:
        link.forget(ident)

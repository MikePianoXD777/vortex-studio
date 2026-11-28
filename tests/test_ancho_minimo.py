"""La ventana cabe en una pantalla de 1920 en cualquier espacio de trabajo.

En la VM (fuentes un poco más anchas que las del banco) la ventana pedía más
ancho del que había: el inspector se salía por la derecha y el botón Exportar
desaparecía. Venía de cuatro cosas: el QMenuBar (MinimumExpanding: su ancho
entero era el mínimo), una fila de botones del panel Texto, la barra del
timeline y la barra de transporte. Aquí se vigila con margen: el mínimo del
banco tiene que dejar ~25 % libre en 1920 para las fuentes de cada sistema.
"""

import pytest
from PySide6.QtWidgets import QToolButton

from vortex_studio.design import templates
from vortex_studio.ui.timeline_tools import TimelineTools
from vortex_studio.ui.transport import TransportBar
from vortex_studio.ui.workspaces import FACTORY

TOPE = 1550     # 1920 / 1.24, con la fuente de la máquina donde se midió
REFERENCIA = "Selección de pista hacia adelante · Exportar medios"
REFERENCIA_PX = 288   # su ancho con esa fuente


def tope(ventana) -> int:
    """El tope escalado a la fuente de esta máquina (en el CI de Ubuntu es más ancha)."""
    from PySide6.QtGui import QFontMetrics
    ancho = QFontMetrics(ventana.font()).horizontalAdvance(REFERENCIA)
    return round(TOPE * max(1.0, ancho / REFERENCIA_PX))


@pytest.fixture
def config_propia(tmp_path, monkeypatch):
    monkeypatch.setenv("VORTEX_CONFIG_DIR", str(tmp_path / "config"))


def minimo(ventana, qapp) -> int:
    # Dos vueltas: las barras se compactan en su resizeEvent, después del primer acomodo.
    qapp.processEvents()
    qapp.processEvents()
    return ventana.minimumSizeHint().width()


@pytest.mark.parametrize("espacio", FACTORY)
def test_cada_espacio_cabe_con_el_monitor_de_origen_y_un_grafico(config_propia, ventana, qapp,
                                                                 espacio):
    ventana.resize(1894, 1004)
    clip = ventana.design.insert_comp(templates.titulo_barra())
    ventana.timeline.select(clip)
    ventana.workspaces.apply(espacio)
    ventana.toggle_source_monitor(True)
    assert minimo(ventana, qapp) <= tope(ventana), espacio


def test_la_barra_de_arriba_no_toma_el_menu_entero_como_minimo(ventana):
    assert ventana.top_bar.minimumSizeHint().width() < 700


def test_el_inspector_nunca_queda_aplastado(ventana):
    assert ventana.panel.minimumWidth() >= 280


def test_la_barra_del_timeline_se_compacta_y_vuelve(qapp):
    # Suelta: dentro de la ventana, su layout le devuelve el ancho que le toca.
    barra = TimelineTools()
    barra.resize(1400, 40)
    barra.show()
    qapp.processEvents()
    assert barra.split_button.toolButtonStyle().name == "ToolButtonTextBesideIcon"
    barra.resize(barra.minimumSizeHint().width(), barra.height())
    qapp.processEvents()
    assert barra._compact
    assert all(b.toolButtonStyle().name == "ToolButtonIconOnly" for b in barra._pills)
    assert all(isinstance(b, QToolButton) and b.toolTip() for b in barra._pills)
    barra.resize(1400, barra.height())
    qapp.processEvents()
    assert not barra._compact
    assert barra.split_button.toolButtonStyle().name == "ToolButtonTextBesideIcon"
    barra.close()
    barra.deleteLater()


def test_la_barra_de_transporte_esconde_el_volumen_si_no_cabe(qapp):
    barra = TransportBar()
    barra.resize(1200, 52)
    barra.show()
    qapp.processEvents()
    assert not barra._compact
    barra.resize(barra.minimumSizeHint().width(), barra.height())
    qapp.processEvents()
    assert barra._compact and barra._volume.isHidden()
    barra.resize(1200, barra.height())
    qapp.processEvents()
    assert not barra._compact and not barra._volume.isHidden()
    barra.close()
    barra.deleteLater()

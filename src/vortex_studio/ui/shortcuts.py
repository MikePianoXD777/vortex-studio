"""Mapa de atajos de teclado, guardado en un archivo que el usuario cambia.

Antes cada atajo estaba escrito a mano junto a su acción. Cambiar uno era
editar código, y las flechas ni siquiera eran acciones: vivían dentro de
`keyPressEvent`.

Ahora cada acción tiene una **clave** estable (`editar.cortar`) y la tecla
sale de este mapa. Los valores de fábrica viven aquí; lo que el usuario
cambie se guarda en `atajos.json`, en la carpeta de configuración del
sistema, y se valida al cargarlo:

- una tecla que no existe se ignora y se queda la de fábrica;
- nada con `Ctrl+Alt`, que en teclado latinoamericano es AltGr: escribir
  una `@` dispararía el atajo;
- los de fábrica tampoco usan `Alt+Mayús`: en Windows y en Vortexine's OS
  (`grp:alt_shift_toggle`) esa combinación cambia el idioma del teclado y la
  app nunca recibe la Mayús;
- nunca dos acciones con la misma tecla.

Un archivo mal escrito nunca impide abrir el editor: se avisa en la barra de
estado y se usan los atajos de fábrica.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

FILE_VERSION = 1
PORTABLE = QKeySequence.PortableText

GROUPS = {
    "archivo": "Archivo",
    "editar": "Editar",
    "herramienta": "Herramientas",
    "clip": "Clip",
    "capa": "Capa",
    "insertar": "Insertar",
    "reproducir": "Reproducción",
    "navegar": "Navegación",
    "marcar": "Marcar",
    "multicam": "Multicámara",
    "ver": "Ver",
    "ventana": "Ventana",
}

# clave -> (nombre que ve el usuario, tecla de fábrica). El orden es el de
# los menús, y es el orden en que aparecen en el editor de atajos.
#
# Las teclas de fábrica son **las de Premiere Pro**: quien viene de Premiere
# edita con las manos sin aprender nada (J/K/L, Q/W, B/N/R/U, `,` y `.`, `;`
# y `'`, Ctrl+K, Ctrl+D…). Donde Premiere usa Ctrl+Alt —que en teclado
# latinoamericano es AltGr— va la tecla más parecida sin Ctrl+Alt. Los de
# antes siguen a un clic: la distribución «Vortex clásico» (`CLASSIC`).
DEFAULTS: dict[str, tuple[str, str]] = {
    "archivo.nuevo": ("Nuevo proyecto", "Ctrl+N"),
    "archivo.abrir": ("Abrir proyecto", "Ctrl+O"),
    "archivo.guardar": ("Guardar", "Ctrl+S"),
    "archivo.guardar_como": ("Guardar como", "Ctrl+Shift+S"),
    "archivo.importar": ("Importar", "Ctrl+I"),
    "archivo.nueva_carpeta": ("Nueva carpeta en el panel Proyecto", "Ctrl+B"),
    "archivo.exportar_video": ("Exportar medios", "Ctrl+M"),
    "archivo.exportar_cuadro": ("Exportar cuadro", "Ctrl+Shift+E"),
    "archivo.salir": ("Salir", "Ctrl+Q"),

    "editar.deshacer": ("Deshacer", "Ctrl+Z"),
    "editar.rehacer": ("Rehacer", "Ctrl+Shift+Z"),
    "editar.cortar": ("Agregar edición (cortar en el playhead)", "Ctrl+K"),
    "editar.dividir": ("Agregar edición a todas las pistas", "Ctrl+Shift+K"),
    "editar.slip_atras": ("Desplazar contenido un cuadro atrás", "Alt+,"),
    "editar.slip_adelante": ("Desplazar contenido un cuadro adelante", "Alt+."),
    "editar.empujar_atras": ("Mover el clip un cuadro a la izquierda", "Alt+Left"),
    "editar.empujar_adelante": ("Mover el clip un cuadro a la derecha", "Alt+Right"),
    "editar.duplicar": ("Duplicar", ""),
    "editar.copiar": ("Copiar", "Ctrl+C"),
    "editar.cortar_copia": ("Cortar al portapapeles", "Ctrl+X"),
    "editar.pegar": ("Pegar", "Ctrl+V"),
    "editar.pegar_insertar": ("Pegar e insertar", "Ctrl+Shift+V"),
    "editar.pegar_atributos": ("Pegar atributos", "Shift+V"),
    "editar.seleccionar_todo": ("Seleccionar todo", "Ctrl+A"),
    "editar.deseleccionar": ("Anular la selección", "Ctrl+Shift+A"),
    "editar.enlazar": ("Enlazar o desenlazar", "Ctrl+L"),
    "editar.anidar": ("Anidar la selección en una secuencia", "Ctrl+Shift+N"),
    "editar.eliminar": ("Eliminar", "Del"),
    "editar.eliminar_hueco": ("Eliminar con rizo (cerrar hueco)", "Shift+Del"),
    "editar.recortar_previo": ("Recortar con rizo el corte anterior hasta el playhead", "Q"),
    "editar.recortar_siguiente": ("Recortar con rizo el corte siguiente hasta el playhead", "W"),
    "editar.extender": ("Extender la edición seleccionada hasta el playhead", "E"),
    "editar.insertar": ("Insertar (desde el monitor de origen)", ","),
    "editar.sobrescribir": ("Sobrescribir (desde el monitor de origen)", "."),
    "editar.elevar": ("Elevar (quitar entre marcas, deja el hueco)", ";"),
    "editar.extraer": ("Extraer (quitar entre marcas, cierra el hueco)", "'"),
    "editar.coincidir": ("Coincidir fotograma (abrir en el monitor de origen)", "F"),
    "editar.coincidir_inverso": ("Coincidir fotograma inverso", "Shift+R"),
    "editar.atajos": ("Atajos de teclado", "Ctrl+/"),

    "herramienta.seleccion": ("Herramienta de selección", "V"),
    "herramienta.adelante": ("Selección de pista hacia adelante", "A"),
    "herramienta.ripple": ("Herramienta de edición de rizo (ripple)", "B"),
    "herramienta.rolling": ("Herramienta de edición rodante (rolling)", "N"),
    "herramienta.velocidad": ("Herramienta de ajuste de velocidad", "R"),
    "herramienta.navaja": ("Herramienta cuchilla", "C"),
    "herramienta.slip": ("Herramienta desplazar (slip)", "Y"),
    "herramienta.slide": ("Herramienta deslizar (slide)", "U"),
    "herramienta.mano": ("Herramienta mano", "H"),
    "herramienta.zoom": ("Herramienta zoom", "Z"),
    "herramienta.pluma": ("Herramienta pluma (máscara libre en el monitor)", "P"),

    "clip.fundir": ("Fundir entrada y salida", ""),
    "clip.transicion": ("Aplicar la transición de video por defecto", "Ctrl+D"),
    "clip.transicion_audio": ("Aplicar la transición de audio por defecto", "Ctrl+Shift+D"),
    "clip.transiciones": ("Aplicar las transiciones por defecto (video y audio)", "Shift+D"),
    "clip.fundido_negro": ("Fundido a negro", "Ctrl+Shift+B"),
    "clip.congelar": ("Congelar cuadro", "Ctrl+Shift+F"),
    "clip.velocidad": ("Velocidad/duración…", "Ctrl+R"),
    "clip.ganancia": ("Ganancia de audio…", "G"),
    "clip.keyframe": ("Poner keyframe de todo", "Alt+K"),
    "clip.keyframes": ("Editor de keyframes", "Shift+K"),

    "capa.pip": ("Cuadro dentro de cuadro", "Ctrl+Shift+P"),

    "insertar.texto": ("Insertar texto", "Ctrl+T"),
    "insertar.subtitulo": ("Insertar subtítulo", "Ctrl+Shift+T"),
    "insertar.imagen": ("Insertar imagen", ""),

    "reproducir.play": ("Reproducir / detener", "Space"),
    "reproducir.lento": ("Reproducir hacia atrás (más rápido cada vez)", "J"),
    "reproducir.normal": ("Detener", "K"),
    "reproducir.rapido": ("Reproducir hacia adelante (más rápido cada vez)", "L"),
    "reproducir.lento_atras": ("Hacia atrás en cámara lenta", "Shift+J"),
    "reproducir.lento_adelante": ("Hacia adelante en cámara lenta", "Shift+L"),
    "reproducir.entrada_salida": ("Reproducir de la entrada a la salida", "Ctrl+Shift+Space"),
    "reproducir.repetir": ("Repetir", ""),
    "reproducir.renderizar": ("Renderizar zona", "Return"),

    "navegar.cuadro_atras": ("Cuadro anterior", "Left"),
    "navegar.cuadro_adelante": ("Cuadro siguiente", "Right"),
    "navegar.cinco_atras": ("Cinco cuadros atrás", "Shift+Left"),
    "navegar.cinco_adelante": ("Cinco cuadros adelante", "Shift+Right"),
    "navegar.segundo_atras": ("Un segundo atrás", ""),
    "navegar.segundo_adelante": ("Un segundo adelante", ""),
    "navegar.diez_atras": ("Diez segundos atrás", "Ctrl+Left"),
    "navegar.diez_adelante": ("Diez segundos adelante", "Ctrl+Right"),
    "navegar.corte_anterior": ("Ir al corte anterior", "Up"),
    "navegar.corte_siguiente": ("Ir al corte siguiente", "Down"),
    "navegar.corte_anterior_todas": ("Ir al corte anterior (todas las pistas)", "Shift+Up"),
    "navegar.corte_siguiente_todas": ("Ir al corte siguiente (todas las pistas)", "Shift+Down"),
    "navegar.inicio": ("Ir al inicio", "Home"),
    "navegar.final": ("Ir al final", "End"),

    "marcar.entrada": ("Marcar entrada", "I"),
    "marcar.salida": ("Marcar salida", "O"),
    "marcar.clip": ("Marcar el clip", "X"),
    "marcar.seleccion": ("Marcar la selección", "/"),
    "marcar.quitar_entrada": ("Quitar la entrada", "Ctrl+Shift+I"),
    "marcar.quitar_salida": ("Quitar la salida", "Ctrl+Shift+O"),
    "marcar.quitar": ("Quitar marcas", "Ctrl+Shift+X"),
    "marcar.marcador": ("Poner marcador (otra vez: editarlo)", "M"),
    "marcar.marcador_nombre": ("Editar marcador", ""),
    "marcar.marcador_clip": ("Poner marcador en el clip", "Shift+X"),
    "marcar.siguiente": ("Marcador siguiente", "Shift+M"),
    "marcar.anterior": ("Marcador anterior", "Ctrl+Shift+M"),
    "marcar.borrar": ("Borrar marcadores", ""),
    "marcar.ir_entrada": ("Ir a la entrada", "Shift+I"),
    "marcar.ir_salida": ("Ir a la salida", "Shift+O"),

    "multicam.camara_1": ("Cortar a la cámara 1", "1"),
    "multicam.camara_2": ("Cortar a la cámara 2", "2"),
    "multicam.camara_3": ("Cortar a la cámara 3", "3"),
    "multicam.camara_4": ("Cortar a la cámara 4", "4"),

    # La ` de Premiere es la tecla de arriba a la izquierda; en el teclado
    # latinoamericano esa tecla da «|» (la ` ahí es una tecla muerta), y la \\
    # pide AltGr. Por eso estas dos van en el mismo lugar físico que en
    # Premiere pero con el carácter que de verdad manda el teclado.
    "ver.pantalla_completa": ("Pantalla completa", "Ctrl+|"),
    "ver.iman": ("Ajustar (imán) en el timeline", "S"),
    "ver.ajustar": ("Ajustar timeline (que quepa todo)", "Shift+Z"),
    "ver.acercar": ("Acercar el timeline", "="),
    "ver.alejar": ("Alejar el timeline", "-"),
    # Alto de las pistas: Ctrl para video y Alt para audio (Mayús+= no llega: Qt recibe
    # Shift+Plus). La de audio es Alt++: en teclado latino el = pide Mayús, y Alt+Mayús
    # cambia el idioma del teclado; el + va sin Mayús.
    "ver.pistas_video_mas": ("Agrandar las pistas de video", "Ctrl+="),
    "ver.pistas_video_menos": ("Achicar las pistas de video", "Ctrl+-"),
    "ver.pistas_audio_mas": ("Agrandar las pistas de audio", "Alt++"),
    "ver.pistas_audio_menos": ("Achicar las pistas de audio", "Alt+-"),
    "ver.minimizar_pistas": ("Minimizar todas las pistas", ""),
    "ver.expandir_pistas": ("Expandir todas las pistas", ""),

    # Espacios de trabajo: Premiere usa Alt+Mayús+1…6, pero Alt+Mayús cambia el
    # idioma del teclado (Windows, Vortexine's OS) y la Mayús nunca llega. Alt+1…6
    # es lo más parecido. Ver `ui/workspaces.py`.
    "ventana.espacio_1": ("Espacio de trabajo 1 (Edición)", "Alt+1"),
    "ventana.espacio_2": ("Espacio de trabajo 2 (Color)", "Alt+2"),
    "ventana.espacio_3": ("Espacio de trabajo 3 (Audio)", "Alt+3"),
    "ventana.espacio_4": ("Espacio de trabajo 4 (Efectos)", "Alt+4"),
    "ventana.espacio_5": ("Espacio de trabajo 5 (Gráficos)", "Alt+5"),
    "ventana.espacio_6": ("Espacio de trabajo 6 (Montaje)", "Alt+6"),
}

# La distribución de antes de la 2.1, para quien ya se la sabía. Solo lo que
# cambia; lo que choque con estas teclas queda sin atajo (ver `classic()`).
CLASSIC: dict[str, str] = {
    "archivo.exportar_video": "Ctrl+E",
    "editar.cortar": "Ctrl+K",
    "editar.dividir": "S",
    "editar.duplicar": "Ctrl+D",
    "editar.pegar_atributos": "Ctrl+Shift+V",
    "herramienta.seleccion": "V",
    "herramienta.navaja": "C",
    "herramienta.slip": "Y",
    "clip.fundir": "Ctrl+Shift+D",
    "clip.transicion": "Ctrl+Shift+A",
    "clip.keyframe": "Ctrl+Shift+K",
    "insertar.imagen": "Ctrl+Shift+I",
    "reproducir.lento": "J",
    "reproducir.normal": "K",
    "reproducir.rapido": "Shift+L",
    "reproducir.repetir": "L",
    "navegar.segundo_atras": "Shift+Left",
    "navegar.segundo_adelante": "Shift+Right",
    "marcar.marcador": "M",
    "marcar.marcador_nombre": "Shift+M",
    "marcar.siguiente": "Shift+Down",
    "marcar.anterior": "Shift+Up",
    "marcar.borrar": "Ctrl+Shift+M",
    "ver.pantalla_completa": "F",
}

LAYOUTS = {"premiere": "Premiere Pro (de fábrica)", "clasico": "Vortex clásico"}


def classic() -> dict[str, str]:
    """El mapa completo de «Vortex clásico»: lo de fábrica con lo de antes encima.

    Lo que en Premiere usa una tecla que en el clásico es de otra acción se
    queda sin atajo, para que el mapa nunca tenga dos acciones en una tecla.
    """
    mapa = defaults()
    usadas = {normalize(t) for t in CLASSIC.values()}
    for clave, tecla in mapa.items():
        if clave not in CLASSIC and tecla in usadas:
            mapa[clave] = ""
    for clave, tecla in CLASSIC.items():
        mapa[clave] = normalize(tecla) or ""
    return mapa


def layout(nombre: str) -> dict[str, str]:
    return classic() if nombre == "clasico" else defaults()


# --- dónde se guarda ------------------------------------------------------

def config_dir() -> Path:
    """La carpeta de configuración del sistema, o `VORTEX_CONFIG_DIR`.

    La variable existe para las pruebas: sin ella, el banco reescribiría los
    atajos reales del usuario.
    """
    propia = os.environ.get("VORTEX_CONFIG_DIR")
    if propia:
        return Path(propia)
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "VortexStudio"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "VortexStudio"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "vortex-studio"


def shortcuts_path() -> Path:
    return config_dir() / "atajos.json"


# --- teclas ---------------------------------------------------------------

def label(clave: str) -> str:
    return DEFAULTS[clave][0] if clave in DEFAULTS else clave


def group(clave: str) -> str:
    return GROUPS.get(clave.split(".", 1)[0], "")


def normalize(texto) -> str | None:
    """La tecla en texto portable ("Ctrl+K"), "" si va vacía, None si no se entiende.

    Se guarda en texto portable y no como la muestra el sistema: en Mac
    "Ctrl" se ve como ⌘, y un archivo de atajos tiene que servir igual en
    las tres plataformas.
    """
    if not isinstance(texto, str):
        return None
    texto = texto.strip()
    if not texto:
        return ""
    secuencia = QKeySequence(texto, PORTABLE)
    if secuencia.isEmpty() or secuencia.count() != 1:
        return None
    if secuencia[0].key() in (Qt.Key_unknown, 0):
        return None
    return secuencia.toString(PORTABLE)


def uses_altgr(tecla: str) -> bool:
    """¿Lleva Ctrl y Alt juntos? En teclado latinoamericano eso es AltGr."""
    secuencia = QKeySequence(tecla, PORTABLE)
    if secuencia.isEmpty():
        return False
    mods = secuencia[0].keyboardModifiers()
    return bool(mods & Qt.ControlModifier) and bool(mods & Qt.AltModifier)


def defaults() -> dict[str, str]:
    return {clave: normalize(tecla) or "" for clave, (_, tecla) in DEFAULTS.items()}


def validate(pedidos: dict) -> tuple[dict[str, str], list[str]]:
    """Mezcla lo que pidió el usuario con los de fábrica, sin dejar basura.

    Devuelve el mapa completo —todas las claves, en el orden de los menús— y
    la lista de lo que no se pudo aplicar, redactada para el usuario.

    Lo pedido por el usuario va primero: si pone `C` en otra acción, la
    navaja se queda sin tecla, porque fue una decisión explícita. Si dos
    acciones pedidas chocan, gana la primera y se avisa.
    """
    problemas: list[str] = []
    elegidos: dict[str, str] = {}

    for clave, texto in (pedidos or {}).items():
        if clave not in DEFAULTS:
            problemas.append(f"«{clave}» no es ninguna acción: se ignoró.")
            continue
        tecla = normalize(texto)
        if tecla is None:
            problemas.append(f"«{label(clave)}»: no entiendo la tecla «{texto}». "
                             f"Se quedó la de siempre.")
            continue
        if tecla and uses_altgr(tecla):
            problemas.append(f"«{label(clave)}»: {tecla} lleva Ctrl+Alt, que en teclado "
                             f"latinoamericano es AltGr — escribir una @ lo dispararía. "
                             f"Se quedó la de siempre.")
            continue
        elegidos[clave] = tecla

    final: dict[str, str] = {}
    ocupadas: dict[str, str] = {}
    rechazados: set[str] = set()

    for clave, tecla in elegidos.items():
        if tecla and tecla in ocupadas:
            problemas.append(f"«{label(clave)}» y «{label(ocupadas[tecla])}» piden "
                             f"{tecla}. Se quedó «{label(ocupadas[tecla])}».")
            rechazados.add(clave)
            continue
        final[clave] = tecla
        if tecla:
            ocupadas[tecla] = clave

    fabrica = defaults()
    for clave in DEFAULTS:
        if clave in final:
            continue
        tecla = fabrica[clave]
        if tecla and tecla in ocupadas:
            if clave not in rechazados:
                problemas.append(f"«{label(clave)}» quedó sin atajo: {tecla} ahora "
                                 f"es de «{label(ocupadas[tecla])}».")
            tecla = ""
        final[clave] = tecla
        if tecla:
            ocupadas[tecla] = clave

    return {clave: final[clave] for clave in DEFAULTS}, problemas


# --- archivo --------------------------------------------------------------

def load_shortcuts(path: str | Path | None = None) -> tuple[dict[str, str], list[str]]:
    ruta = Path(path) if path else shortcuts_path()
    if not ruta.exists():
        return defaults(), []

    dañado = [f"El archivo de atajos ({ruta}) está dañado: se usaron los de siempre."]
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaults(), dañado

    pedidos = datos.get("atajos") if isinstance(datos, dict) else None
    if not isinstance(pedidos, dict):
        return defaults(), dañado
    return validate(pedidos)


def save_shortcuts(mapping: dict[str, str], path: str | Path | None = None) -> Path:
    """Guarda el mapa completo, no solo lo que cambió.

    Completo porque así el archivo sirve también de referencia: quien lo
    abra a mano ve todas las acciones y sus teclas, no un par de líneas
    sueltas. Se escribe a un temporal y se renombra.
    """
    ruta = Path(path) if path else shortcuts_path()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fabrica = defaults()
    contenido = {
        "version": FILE_VERSION,
        "atajos": {clave: mapping.get(clave, fabrica[clave]) for clave in DEFAULTS},
    }
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(json.dumps(contenido, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporal, ruta)
    return ruta


# --- el editor ------------------------------------------------------------

class ShortcutsDialog(QDialog):
    """Tabla de acciones con su tecla, un buscador, y nada más.

    Se guarda solo si todo el mapa es válido. Si dos acciones quedan con la
    misma tecla no se "arregla" solo: se dice cuáles chocan y se deja que el
    usuario decida cuál se la queda.
    """

    def __init__(self, parent, actuales: dict[str, str]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Atajos de teclado")
        self.resize(580, 640)
        self.mapping = dict(actuales)

        self._buscar = QLineEdit()
        self._buscar.setPlaceholderText("Buscar acción o tecla…")
        self._buscar.textChanged.connect(self._filtrar)

        self._tabla = QTableWidget(len(DEFAULTS), 3)
        self._tabla.setHorizontalHeaderLabels(["Grupo", "Acción", "Atajo"])
        self._tabla.verticalHeader().setVisible(False)
        self._tabla.setSelectionMode(QTableWidget.NoSelection)
        self._tabla.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)

        self._edits: dict[str, QKeySequenceEdit] = {}
        for fila, clave in enumerate(DEFAULTS):
            for columna, texto in ((0, group(clave)), (1, label(clave))):
                item = QTableWidgetItem(texto)
                item.setFlags(Qt.ItemIsEnabled)
                self._tabla.setItem(fila, columna, item)
            edit = QKeySequenceEdit(QKeySequence(actuales.get(clave, ""), PORTABLE))
            if hasattr(edit, "setMaximumSequenceLength"):
                edit.setMaximumSequenceLength(1)
            if hasattr(edit, "setClearButtonEnabled"):
                edit.setClearButtonEnabled(True)
            self._tabla.setCellWidget(fila, 2, edit)
            self._edits[clave] = edit

        self._problemas = QLabel()
        self._problemas.setWordWrap(True)
        self._problemas.setStyleSheet("color:#e0574a;")

        nota = QLabel("Clic en un atajo y presiona la tecla nueva. Nada con Ctrl+Alt: "
                      "en teclado latinoamericano es AltGr.")
        nota.setWordWrap(True)
        nota.setStyleSheet("color:#7d838c; font-size:11px;")

        restablecer = QPushButton("Restablecer todo")
        restablecer.clicked.connect(self.reset_defaults)

        # Distribución de teclas: Premiere Pro de fábrica, o la de antes.
        self.layouts = QComboBox()
        for clave, nombre in LAYOUTS.items():
            self.layouts.addItem(nombre, clave)
        self.layouts.setToolTip("Cambia todos los atajos de una vez. Se guarda al darle Guardar.")
        self.layouts.activated.connect(
            lambda i: self.apply_layout(self.layouts.itemData(i)))

        botones = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        botones.accepted.connect(self._aceptar)
        botones.rejected.connect(self.reject)

        abajo = QHBoxLayout()
        abajo.addWidget(QLabel("Distribución:"))
        abajo.addWidget(self.layouts)
        abajo.addWidget(restablecer)
        abajo.addStretch(1)
        abajo.addWidget(botones)

        layout = QVBoxLayout(self)
        layout.addWidget(self._buscar)
        layout.addWidget(self._tabla, 1)
        layout.addWidget(nota)
        layout.addWidget(self._problemas)
        layout.addLayout(abajo)

    def values(self) -> dict[str, str]:
        return {clave: edit.keySequence().toString(PORTABLE)
                for clave, edit in self._edits.items()}

    def set_value(self, clave: str, tecla: str) -> None:
        self._edits[clave].setKeySequence(QKeySequence(tecla, PORTABLE))

    def apply_layout(self, nombre: str) -> None:
        """Pone en la tabla todos los atajos de una distribución."""
        for clave, tecla in layout(nombre).items():
            self.set_value(clave, tecla)
        self._problemas.clear()

    def reset_defaults(self) -> None:
        for clave, tecla in defaults().items():
            self.set_value(clave, tecla)
        self._problemas.clear()

    def apply(self) -> bool:
        """Valida, y si todo está en orden guarda. Devuelve si guardó."""
        mapping, problemas = validate(self.values())
        if problemas:
            self._problemas.setText("\n".join(problemas))
            return False
        save_shortcuts(mapping)
        self.mapping = mapping
        self._problemas.clear()
        return True

    def visible_keys(self) -> list[str]:
        return [clave for fila, clave in enumerate(DEFAULTS)
                if not self._tabla.isRowHidden(fila)]

    def _aceptar(self) -> None:
        if self.apply():
            self.accept()

    def _filtrar(self, texto: str) -> None:
        buscado = texto.strip().lower()
        for fila, clave in enumerate(DEFAULTS):
            tecla = self._edits[clave].keySequence().toString(PORTABLE).lower()
            coincide = (not buscado or buscado in label(clave).lower()
                        or buscado in group(clave).lower() or buscado in tecla)
            self._tabla.setRowHidden(fila, not coincide)

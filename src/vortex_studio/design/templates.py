"""Las plantillas de fábrica de «Gráficos esenciales».

Cada plantilla es una función que arma una composición con las mismas piezas
que tiene el usuario (capas de Photo, animaciones de un clic, keyframes): nada
de lo que hay aquí es especial, así que cualquiera se puede abrir en Diseño y
cambiar a gusto. Los campos que se editan desde el editor de video llevan
`label` («Nombre», «Cargo»…), y las cajas que deben crecer con el texto lo
abrazan (`hug`, ver `design/layout.py`).

Todas son 1920 × 1080 a 30 fps y con fondo transparente: van encima del video.
"""

from __future__ import annotations

from vortex_studio.design import presets
from vortex_studio.design.model import Composition, CompLayer, set_value
from vortex_studio.model import keyframes as kf
from vortex_studio.photo.document import KIND_SHAPE, KIND_TEXT, Layer, Transform

W, H = 1920, 1080
FUENTE = "Inter"
MORADO, AMARILLO, ROJO, TINTA, BLANCO = "#7c5cff", "#ffd60a", "#ff2d2d", "#0e0e12", "#ffffff"

CATEGORIES = ("Títulos", "Tercios inferiores", "Rótulos de nombre", "Subtítulos llamativos",
              "Contadores", "Llamadas a la acción")

# Arranca de golpe y frena largo: la curva de casi todo lo que «llega».
LLEGA = [0.16, 1.0, 0.3, 1.0]


def _comp(nombre: str, categoria: str, nota: str, duracion: float = 5.0) -> Composition:
    return Composition(name=nombre, width=W, height=H, fps=30.0, duration=duracion,
                       background=None, category=categoria, note=nota)


def _text(comp: Composition, texto: str, x: float, y: float, ancho: float, letra: float, *,
          color: str = BLANCO, bold: bool = True, align: str = "left", label: str = "",
          espacio: float = 0.0, mayus: bool = False, inp: float = 0.0, italic: bool = False,
          out: float | None = None) -> CompLayer:
    """Texto con su orilla izquierda en `x` (o centrado en `x` si `align` es
    "center") y su centro vertical en `y`."""
    renglones = max(1, texto.count("\n") + 1)
    alto = letra * 1.2 * renglones
    cx = x if align == "center" else (x + ancho / 2 if align == "left" else x - ancho / 2)
    capa = Layer(kind=KIND_TEXT, text=texto, font_family=FUENTE, font_size=letra, bold=bold,
                 italic=italic, color=color, align=align, letter_spacing=espacio,
                 uppercase=mayus, line_height=1.2, name=label or texto[:24],
                 transform=Transform(cx, y, ancho, alto))
    cl = comp.add(capa, label=label)
    cl.inp, cl.out = inp, comp.duration if out is None else out
    return cl


def _shape(comp: Composition, forma: str, cx: float, cy: float, ancho: float, alto: float,
           relleno: str, *, radio: float = 0.0, label: str = "", nombre: str = "",
           inp: float = 0.0) -> CompLayer:
    capa = Layer(kind=KIND_SHAPE, shape=forma, fill=relleno, corner_radius=radio,
                 name=nombre or label or "Forma", transform=Transform(cx, cy, ancho, alto))
    cl = comp.add(capa, label=label)
    cl.inp = inp
    return cl


def _key(cl: CompLayer, prop: str, puntos, curva=None) -> None:
    """Keyframes de una propiedad: [(segundo, valor), …], con la curva «llega»."""
    for i, (t, v) in enumerate(puntos):
        ultimo = i == len(puntos) - 1
        set_value(cl, prop, v, t, force_key=True, interp=None if ultimo else kf.BEZIER)
        if not ultimo:
            from vortex_studio.design.model import set_interp
            set_interp(cl, prop, t, kf.BEZIER, list(curva or LLEGA))


def _grow(cl: CompLayer, t0: float, t1: float, desde_izquierda: bool = True) -> None:
    """La forma crece a lo ancho desde su orilla (posición y ancho a la par)."""
    tr = cl.layer.transform
    ancho, cx = tr.width, tr.cx
    borde = cx - ancho / 2 if desde_izquierda else cx + ancho / 2
    _key(cl, "size", [(t0, (1.0, tr.height)), (t1, (ancho, tr.height))])
    _key(cl, "position", [(t0, (borde, tr.cy)), (t1, (cx, tr.cy))])


def _salida(comp: Composition, nombre: str = "Aparecer", tiempo: float = 0.4) -> None:
    for cl in comp.layers:
        presets.apply_out(cl, nombre, tiempo)


# --- títulos ---------------------------------------------------------------------

def titulo_limpio() -> Composition:
    c = _comp("Título limpio", "Títulos", "Letras en cascada con una línea que crece")
    linea = _shape(c, "rect", W / 2, 628, 220, 6, MORADO, radio=3, label="Color de acento",
                   nombre="Línea", inp=0.35)
    _grow(linea, 0.35, 1.0)
    # Crece desde el centro: la posición no se mueve.
    linea.anim.pop("x", None), linea.anim.pop("y", None)
    linea.layer.transform.cx = W / 2
    t = _text(c, "Tu título aquí", W / 2, 540, 1500, 124, align="center", label="Título")
    presets.apply_in(t, "Subir", "char")
    s = _text(c, "Un subtítulo que acompaña", W / 2, 690, 1300, 44, align="center", bold=False,
              color="#d7d7de", label="Subtítulo", inp=0.7)
    presets.apply_in(s, "Aparecer", time=0.6)
    _salida(c)
    return c


def titulo_barra() -> Composition:
    c = _comp("Título con barra", "Títulos", "Barra de color y texto que entra de lado")
    barra = _shape(c, "rect", 190, 540, 14, 190, MORADO, radio=7, label="Color de acento",
                   nombre="Barra")
    presets.apply_in(barra, "Zoom", time=0.5)
    t = _text(c, "Capítulo uno", 236, 500, 1400, 112, label="Título", inp=0.12)
    presets.apply_in(t, "Deslizar desde la izquierda", time=0.7)
    s = _text(c, "Donde empieza todo", 240, 600, 1400, 46, bold=False, color="#cfcfd6",
              label="Subtítulo", inp=0.3)
    presets.apply_in(s, "Deslizar desde la izquierda", time=0.7)
    _salida(c)
    return c


def titulo_cine() -> Composition:
    c = _comp("Título cinemático", "Títulos", "Letras que se juntan mientras enfocan", 6.0)
    t = _text(c, "Vortex", W / 2, 540, 1800, 132, align="center", label="Título", mayus=True,
              bold=False, espacio=18)
    _key(t, "letter_spacing", [(0.0, 64.0), (2.6, 18.0)], [0.2, 0.7, 0.2, 1.0])
    presets.apply_in(t, "Desenfoque", time=1.6)
    s = _text(c, "una historia de Mike", W / 2, 650, 1400, 34, align="center", bold=False,
              color="#b9b9c2", label="Subtítulo", espacio=6, inp=1.2, mayus=True)
    presets.apply_in(s, "Aparecer", time=0.9)
    _salida(c, "Desenfoque", 0.7)
    return c


# --- tercios inferiores ---------------------------------------------------------------

def tercio_clasico() -> Composition:
    c = _comp("Tercio clásico", "Tercios inferiores", "Caja oscura que crece con el nombre")
    caja = _shape(c, "rect", 520, 880, 700, 150, TINTA, radio=18, nombre="Caja",
                  label="Color de la caja")
    caja.layer.opacity = 0.92
    acento = _shape(c, "rect", 146, 880, 12, 150, MORADO, radio=6, label="Color de acento",
                    nombre="Acento")
    nombre = _text(c, "Mike Vortexine", 200, 856, 1300, 60, label="Nombre", inp=0.15)
    cargo = _text(c, "Editor y creador", 202, 916, 1300, 32, bold=False, color="#c9c9d2",
                  label="Cargo", inp=0.28)
    caja.hug, caja.hug_pad = nombre.id, 48.0
    for cl in (caja, acento):
        presets.apply_in(cl, "Deslizar desde la izquierda", time=0.6)
    presets.apply_in(nombre, "Deslizar desde la izquierda", time=0.6)
    presets.apply_in(cargo, "Aparecer", time=0.5)
    _salida(c)
    return c


def tercio_minimal() -> Composition:
    c = _comp("Tercio minimal", "Tercios inferiores", "Una línea, el nombre y el cargo")
    linea = _shape(c, "rect", 460, 902, 520, 3, BLANCO, nombre="Línea", label="Color de la línea")
    _grow(linea, 0.0, 0.7)
    nombre = _text(c, "Ana Torres", 200, 858, 1300, 62, label="Nombre", inp=0.1)
    presets.apply_in(nombre, "Subir", "char")
    cargo = _text(c, "Directora de fotografía", 202, 936, 1300, 30, bold=False, espacio=3,
                  color="#d2d2da", label="Cargo", inp=0.45, mayus=True)
    presets.apply_in(cargo, "Aparecer", time=0.6)
    _salida(c)
    return c


def tercio_pildora() -> Composition:
    c = _comp("Tercio píldora", "Tercios inferiores", "Píldora blanca con punto de color")
    caja = _shape(c, "rect", 480, 890, 620, 96, BLANCO, radio=48, nombre="Píldora",
                  label="Color de la píldora")
    punto = _shape(c, "ellipse", 202, 890, 28, 28, ROJO, label="Color del punto", nombre="Punto",
                   inp=0.2)
    nombre = _text(c, "En vivo desde Monterrey", 236, 890, 1400, 44, color=TINTA, label="Texto",
                   inp=0.15)
    # El margen alcanza para que la píldora envuelva también al punto.
    caja.hug, caja.hug_pad = nombre.id, 66.0
    presets.apply_in(caja, "Pop", time=0.45)
    presets.apply_in(punto, "Rebote", time=0.8)
    presets.apply_in(nombre, "Aparecer", time=0.4)
    _salida(c, "Zoom", 0.3)
    return c


# --- rótulos de nombre -------------------------------------------------------------------

def rotulo_etiqueta() -> Composition:
    c = _comp("Etiqueta de nombre", "Rótulos de nombre", "Etiqueta de color que abraza el nombre")
    caja = _shape(c, "rect", 960, 760, 420, 84, MORADO, radio=12, label="Color de la etiqueta",
                  nombre="Etiqueta")
    nombre = _text(c, "Irving", 960, 760, 1200, 50, align="center", label="Nombre", inp=0.1)
    caja.hug, caja.hug_pad = nombre.id, 36.0
    presets.apply_in(caja, "Pop", time=0.45)
    presets.apply_in(nombre, "Subir", "char")
    _salida(c, "Zoom", 0.3)
    return c


def rotulo_flecha() -> Composition:
    c = _comp("Nombre con línea", "Rótulos de nombre", "Nombre y dato con una línea vertical")
    linea = _shape(c, "rect", 760, 540, 4, 130, AMARILLO, radio=2, label="Color de acento",
                   nombre="Línea")
    presets.apply_in(linea, "Zoom", time=0.5)
    nombre = _text(c, "Fósil", 786, 510, 1000, 64, label="Nombre", inp=0.12)
    presets.apply_in(nombre, "Deslizar desde la izquierda", time=0.55)
    dato = _text(c, "@fosil · programador", 788, 578, 1000, 30, bold=False, color="#d6d6de",
                 label="Dato", inp=0.25)
    presets.apply_in(dato, "Deslizar desde la izquierda", time=0.55)
    _salida(c)
    return c


# --- subtítulos llamativos ---------------------------------------------------------------

def subtitulo_destacado() -> Composition:
    c = _comp("Subtítulo destacado", "Subtítulos llamativos", "Caja amarilla, palabras que saltan",
              3.0)
    caja = _shape(c, "rect", 960, 900, 800, 104, AMARILLO, radio=16, label="Color de la caja",
                  nombre="Caja")
    t = _text(c, "ESTO NADIE TE LO DICE", 960, 900, 1700, 64, align="center", color=TINTA,
              label="Texto", inp=0.05)
    caja.hug, caja.hug_pad = t.id, 40.0
    presets.apply_in(caja, "Pop", time=0.35)
    presets.apply_in(t, "Pop", "word", time=0.7)
    _salida(c, "Zoom", 0.2)
    return c


def subtitulo_palabras() -> Composition:
    c = _comp("Palabra por palabra", "Subtítulos llamativos",
              "Letra gruesa con contorno, como en los Reels", 3.0)
    t = _text(c, "mira esto hasta el final", 960, 880, 1700, 84, align="center", label="Texto",
              mayus=True)
    t.layer.effects.outline.enabled = True
    t.layer.effects.outline.color = "#000000"
    t.layer.effects.outline.width = 7.0
    t.layer.effects.shadow.enabled = True
    t.layer.effects.shadow.opacity = 0.6
    t.layer.effects.shadow.dy = 8.0
    presets.apply_in(t, "Pop", "word", time=1.1)
    _salida(c, "Aparecer", 0.2)
    return c


# --- contadores -----------------------------------------------------------------------------

def contador_grande() -> Composition:
    c = _comp("Contador grande", "Contadores", "Un número que sube hasta su valor")
    n = _text(c, "12,500", W / 2, 500, 1600, 220, align="center", label="Número")
    presets.apply_counter(n, 0.0, time=2.2)
    presets.apply_in(n, "Zoom", time=0.6)
    e = _text(c, "suscriptores", W / 2, 668, 1400, 46, align="center", bold=False,
              color="#d0d0d8", label="Etiqueta", espacio=6, mayus=True, inp=0.3)
    presets.apply_in(e, "Subir", time=0.6)
    _salida(c)
    return c


def contador_porcentaje() -> Composition:
    c = _comp("Barra de progreso", "Contadores", "Porcentaje con barra que se llena")
    _shape(c, "rect", W / 2, 620, 900, 22, "#2a2a31", radio=11, nombre="Riel",
           label="Color del riel")
    barra = _shape(c, "rect", 510 + 783 / 2, 620, 783, 22, MORADO, radio=11,
                   label="Color de la barra", nombre="Barra")
    _grow(barra, 0.2, 2.2)
    n = _text(c, "87%", W / 2, 520, 900, 130, align="center", label="Porcentaje")
    presets.apply_counter(n, 0.0, time=2.0)
    for k in n.anim["counter"]:
        k[0] = round(k[0] + 0.2, 4)
    presets.apply_in(n, "Aparecer", time=0.4)
    _salida(c)
    return c


# --- llamadas a la acción ---------------------------------------------------------------------

def suscribete() -> Composition:
    c = _comp("Suscríbete", "Llamadas a la acción", "Botón rojo que salta y se oprime", 4.0)
    boton = _shape(c, "rect", 960, 880, 470, 110, ROJO, radio=55, label="Color del botón",
                   nombre="Botón")
    texto = _text(c, "SUSCRÍBETE", 960, 880, 1200, 50, align="center", label="Texto", inp=0.1)
    boton.hug, boton.hug_pad = texto.id, 64.0
    texto.parent = boton.id
    texto.layer.transform.cx, texto.layer.transform.cy = 0.0, 0.0
    presets.apply_in(boton, "Rebote", time=0.9)
    presets.apply_in(texto, "Aparecer", time=0.3)
    # El «clic»: se hunde un instante y vuelve.
    _key(boton, "scale", [(1.6, 100.0), (1.72, 90.0), (1.95, 100.0)], [0.3, 0.0, 0.3, 1.0])
    presets.apply_out(boton, "Zoom", 0.3)
    presets.apply_out(texto, "Aparecer", 0.25)
    return c


def siguenos() -> Composition:
    c = _comp("Síguenos", "Llamadas a la acción", "Tu usuario con un círculo de color", 4.0)
    caja = _shape(c, "rect", 1500, 940, 560, 96, TINTA, radio=48, nombre="Caja",
                  label="Color de la caja")
    caja.layer.opacity = 0.9
    circulo = _shape(c, "ellipse", 1262, 940, 64, 64, MORADO, label="Color del círculo",
                     nombre="Círculo", inp=0.15)
    usuario = _text(c, "@mikepianoxd", 1310, 940, 1000, 42, label="Usuario", inp=0.2)
    caja.hug, caja.hug_pad = usuario.id, 88.0       # envuelve también al círculo
    presets.apply_in(caja, "Deslizar desde la derecha", time=0.6)
    presets.apply_in(circulo, "Rebote", time=0.8)
    presets.apply_in(usuario, "Escribirse", "char", time=0.7)
    _salida(c)
    return c


def dale_like() -> Composition:
    c = _comp("Dale like", "Llamadas a la acción", "Corazón que late junto al texto", 4.0)
    corazon = _shape(c, "heart", 800, 880, 96, 96, ROJO, label="Color del corazón",
                     nombre="Corazón")
    presets.apply_in(corazon, "Rebote", time=0.9)
    _key(corazon, "scale", [(1.4, 100.0), (1.55, 126.0), (1.8, 100.0), (1.95, 118.0),
                            (2.2, 100.0)], [0.3, 0.0, 0.3, 1.0])
    t = _text(c, "Dale like si te gustó", 870, 880, 1200, 52, label="Texto", inp=0.2)
    t.layer.effects.shadow.enabled = True
    t.layer.effects.shadow.opacity = 0.55
    t.layer.effects.shadow.blur = 14.0
    presets.apply_in(t, "Subir", "word")
    _salida(c)
    return c


BUILDERS = (titulo_limpio, titulo_barra, titulo_cine, tercio_clasico, tercio_minimal,
            tercio_pildora, rotulo_etiqueta, rotulo_flecha, subtitulo_destacado,
            subtitulo_palabras, contador_grande, contador_porcentaje, suscribete, siguenos,
            dale_like)

_hechas: list[Composition] | None = None


def builtin() -> list[Composition]:
    """Las plantillas de fábrica (moldes: se usan con `instantiate`)."""
    global _hechas
    if _hechas is None:
        _hechas = [armar() for armar in BUILDERS]
    return _hechas


def instantiate(template: Composition, name: str | None = None) -> Composition:
    """Una composición nueva a partir de la plantilla, lista para el proyecto."""
    nueva = template.copy(new_identity=True)
    nueva.name = name or template.name
    return nueva


def editable_layers(comp: Composition) -> list[CompLayer]:
    """Las capas que «Gráficos esenciales» ofrece cambiar: las que la
    plantilla nombró (`label`); si ninguna, todos los textos y formas."""
    con_nombre = [c for c in comp.layers if c.label]
    if con_nombre:
        return list(reversed(con_nombre))
    return [c for c in reversed(comp.layers) if c.kind in (KIND_TEXT, KIND_SHAPE)]

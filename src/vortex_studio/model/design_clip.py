"""Una composición usada como clip en el editor de video.

Es una imagen superpuesta (`ImageOverlay`) cuya imagen no sale de un archivo
sino de la composición, en su tiempo: hereda posición, tamaño, opacidad, modo
de fusión, máscara, fundidos y keyframes del editor sin una línea de más, y
se dibuja con transparencia en el mismo lugar del compositor que las imágenes
(por eso se ve igual en la vista previa y en el archivo exportado).

El clip no copia la composición: guarda su `comp_id` y la pide por el enlace
(`design.link`) cada vez que se pinta, así que al editar la composición todos
sus clips cambian, como un Dynamic Link. Lo que sí es de cada clip son los
`overrides`: los textos, colores y fuentes que se cambian desde «Gráficos
esenciales» sin abrir la composición (dos rótulos de la misma plantilla con
nombres distintos), y que por vivir en el clip se deshacen con Ctrl+Z como
cualquier edición del timeline.

Python puro, y en `model/` (no en `design/`) porque lo importa `model/serialize.py`:
así el modelo no depende del paquete de Diseño para cargar.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vortex_studio.model.overlays import ImageOverlay

# Lo que «Gráficos esenciales» puede cambiar de una capa, por clip.
OVERRIDABLE = ("text", "color", "fill", "stroke", "font_family", "font_size", "bold", "italic",
               "uppercase", "visible", "asset")


@dataclass(eq=False)
class CompClip(ImageOverlay):
    comp_id: str = ""
    comp_name: str = ""          # para el timeline, y por si la composición ya no está
    in_point: float = 0.0        # desde qué segundo de la composición
    # id de capa → {campo: valor}. Ver `OVERRIDABLE`.
    overrides: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.overrides, dict):
            self.overrides = {}

    @property
    def name(self) -> str:
        return (self.comp_name or "Gráfico")[:28]

    def comp_time(self, t: float) -> float:
        """El segundo de la composición que toca en el `t` de la secuencia."""
        return max(0.0, t - self.start) + self.in_point


def clean_overrides(raw) -> dict:
    """Solo lo que se entiende: capas con campos permitidos y valores simples."""
    salida: dict = {}
    if not isinstance(raw, dict):
        return salida
    for capa, campos in raw.items():
        if not isinstance(campos, dict):
            continue
        buenos = {k: v for k, v in campos.items()
                  if k in OVERRIDABLE and isinstance(v, (str, int, float, bool))}
        if buenos:
            salida[str(capa)] = buenos
    return salida

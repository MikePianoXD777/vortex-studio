"""Audio esencial: el «Essential Sound» de Premiere.

Cada clip de audio se etiqueta como **Diálogo, Música, Efectos o Ambiente**
y la etiqueta decide qué controles tiene:

- Diálogo: reducir ruido, reducir reverberación, mejorar la voz e igualar el
  volumen sonoro a −16 o −23 LUFS;
- Música: atenuación automática (el ducking de siempre, pero por clip);
- Efectos y Ambiente: volumen y paneo.

Python puro: aquí solo se guardan los valores. Quien los aplica es
`media/audio.py`, con filtros de FFmpeg (ver `filters()`), y el mezclador para
el ducking. Cada efecto lleva su **intensidad** de 0 a 1; en 0 está apagado.
"""

from __future__ import annotations

from dataclasses import dataclass

NONE, DIALOGUE, MUSIC, EFFECTS, AMBIENCE = "", "Diálogo", "Música", "Efectos", "Ambiente"
TAGS = (DIALOGUE, MUSIC, EFFECTS, AMBIENCE)

LOUDNESS_CHOICES = {"Apagado": 0.0, "−16 LUFS (podcast)": -16.0, "−23 LUFS (televisión)": -23.0}


@dataclass
class EssentialSound:
    tag: str = NONE             # "" = sin etiquetar: no hace nada

    # Diálogo
    denoise: float = 0.0        # intensidad 0..1
    dereverb: float = 0.0
    enhance: float = 0.0
    loudness: float = 0.0       # LUFS meta; 0 = apagado

    # Música
    duck: bool = False
    duck_depth: float = 12.0    # dB que baja bajo el diálogo

    # Efectos y Ambiente
    volume_db: float = 0.0
    pan: float = 0.0            # -1 izquierda, +1 derecha

    @property
    def active_tag(self) -> str:
        return self.tag if self.tag in TAGS else NONE

    @property
    def has_filters(self) -> bool:
        """¿Hay algo que pasar por FFmpeg? Solo el diálogo filtra."""
        return self.active_tag == DIALOGUE and (
            self.denoise > 0.005 or self.dereverb > 0.005 or self.enhance > 0.005)

    @property
    def is_neutral(self) -> bool:
        return (not self.has_filters and not self.wants_loudness and not self.wants_duck
                and not self.has_level)

    @property
    def wants_loudness(self) -> bool:
        return self.active_tag == DIALOGUE and self.loudness < -1.0

    @property
    def wants_duck(self) -> bool:
        return self.active_tag == MUSIC and self.duck

    @property
    def has_level(self) -> bool:
        return self.active_tag in (EFFECTS, AMBIENCE) and (
            abs(self.volume_db) > 0.05 or abs(self.pan) > 0.005)

    @property
    def gain(self) -> float:
        return 10 ** (self.volume_db / 20.0) if self.has_level else 1.0

    @property
    def pan_value(self) -> float:
        return max(-1.0, min(1.0, self.pan)) if self.has_level else 0.0

    def filters(self, noise_floor: float | None = None) -> list[tuple[str, str]]:
        """La cadena de FFmpeg del diálogo, en orden: (filtro, argumentos).

        Primero se limpia (ruido, luego reverberación) y después se realza la
        voz: realzar antes subiría el ruido junto con ella.

        `noise_floor` (dBFS) es el piso de ruido medido en el propio clip:
        `afftdn` necesita saber cuánto ruido hay para restarlo, y con un
        valor fijo limpia un micrófono y no toca el siguiente.
        """
        if not self.has_filters:
            return []
        cadena: list[tuple[str, str]] = []
        d = max(0.0, min(1.0, self.denoise))
        if d > 0.005:
            # `afftdn` resta un piso de ruido fijo (`nf`).
            # `nr` es cuánto baja el ruido (dB): de 6 a 30 según la intensidad.
            # Un poco por encima de lo medido, para que no se quede ruido
            # colgado. Sin `tn` (seguir el ruido): con una voz encima, el
            # seguimiento confunde la voz con ruido y deja de restarlo.
            piso = -45.0 if noise_floor is None else max(-80.0, min(-20.0, noise_floor + 3.0))
            cadena.append(("afftdn", f"nr={6 + 24 * d:.1f}:nf={piso:.1f}"))
        r = max(0.0, min(1.0, self.dereverb))
        if r > 0.005:
            # La cola de una reverberación es lo que queda cuando la voz calla:
            # un expansor suave la va cerrando. No la quita —eso no existe sin
            # un modelo de la sala—, pero baja lo que se arrastra entre palabras.
            umbral = 10 ** ((-52 + 24 * r) / 20)
            cadena.append(("agate", f"threshold={umbral:.5f}:ratio={1.5 + 3.5 * r:.2f}"
                                    f":attack=5:release={220 - 120 * r:.0f}:knee=3"))
        e = max(0.0, min(1.0, self.enhance))
        if e > 0.005:
            cadena += [
                ("highpass", "f=80"),                                    # retumbe
                ("equalizer", f"f=3000:width_type=o:width=1.2:g={4.5 * e:.2f}"),   # presencia
                ("deesser", f"i={0.3 + 0.5 * e:.2f}:m=0.5:f=0.5"),       # sibilancias
                ("acompressor", f"threshold={10 ** ((-20 - 4 * e) / 20):.5f}"
                                f":ratio={1.5 + 1.5 * e:.2f}:attack=15:release=200"),
            ]
        return cadena

    def copy(self) -> "EssentialSound":
        return EssentialSound(**self.__dict__)

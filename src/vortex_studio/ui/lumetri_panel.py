"""Las secciones de Lumetri del panel de Color.

`LumetriControls` arma los controles nuevos —altas luces y compañía, ruedas,
curvas con puntos, HSL secundario y creativa— y los amarra a un
`ColorAdjust.lumetri`. El panel de Color (`ColorPanel`) los pone en sus
secciones plegables junto a lo que ya tenía.

Mismo patrón que el resto del panel: `set_target` muestra los valores del
clip sin avisar; mover un control escribe en el clip y emite `changed`.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QPushButton,
    QWidget,
)

from vortex_studio.model.lumetri import (
    HUE_CURVES,
    BALANCE,
    C_SATURATION,
    TONE,
    TONING_SAT,
    VIBRANCE,
    Lumetri,
)
from vortex_studio.ui.lumetri_widgets import PointCurveEditor, WheelBox
from vortex_studio.ui.widgets import Collapsible, SliderRow, column

# (campo, texto, (mínimo, máximo, neutro)). El neutro es lo que hace el doble clic.
BASIC_ROWS = (
    ("highlights", "Altas luces", TONE),
    ("shadows", "Sombras", TONE),
    ("whites", "Blancos", TONE),
    ("blacks", "Negros", TONE),
)
CREATIVE_ROWS = (
    ("vibrance", "Intensidad", VIBRANCE),
    ("c_saturation", "Saturación", C_SATURATION),
    ("tone_sh_hue", "Sombras: tono", (0, 360, 210)),
    ("tone_sh_sat", "Sombras: cant.", TONING_SAT),
    ("tone_hi_hue", "Luces: tono", (0, 360, 40)),
    ("tone_hi_sat", "Luces: cant.", TONING_SAT),
    ("tone_balance", "Balance", BALANCE),
)
HSL_ROWS = (
    ("hsl_h", "Tono", (0, 360, 0)),
    ("hsl_h_width", "Ancho del tono", (0, 360, 360)),
    ("hsl_h_soft", "Suavizado", (0, 180, 20)),
    ("hsl_s_lo", "Satur. mín.", (0, 100, 0)),
    ("hsl_s_hi", "Satur. máx.", (0, 100, 100)),
    ("hsl_s_soft", "Suavizado", (0, 50, 10)),
    ("hsl_l_lo", "Lumin. mín.", (0, 100, 0)),
    ("hsl_l_hi", "Lumin. máx.", (0, 100, 100)),
    ("hsl_l_soft", "Suavizado", (0, 50, 10)),
)
HSL_FIX_ROWS = (
    ("hsl_temp", "Temperatura", (-100, 100, 0)),
    ("hsl_tint", "Tinte", (-100, 100, 0)),
    ("hsl_sat", "Saturación", (0, 200, 100)),
    ("hsl_contrast", "Contraste", (0, 200, 100)),
    ("hsl_sharpen", "Nitidez", (0, 100, 0)),
    ("hsl_blur", "Desenfoque", (0, 100, 0)),
)

# Las curvas que se pueden editar: (clave, texto, periódica, fondo, color).
CURVES = (
    ("m", "RGB · Maestra", False, "plano", "#e6e6e6"),
    ("r", "RGB · Rojo", False, "plano", "#ff6b6b"),
    ("g", "RGB · Verde", False, "plano", "#5fd37a"),
    ("b", "RGB · Azul", False, "plano", "#6aa7ff"),
    ("hue_sat", "Tono vs Saturación", True, "tono", "#ffffff"),
    ("hue_hue", "Tono vs Tono", True, "tono", "#ffffff"),
    ("hue_lum", "Tono vs Luminancia", True, "tono", "#ffffff"),
    ("luma_sat", "Luma vs Saturación", False, "luma", "#ffffff"),
)
ZONE_TITLES = {"shadows": "Sombras", "mids": "Medios tonos", "highs": "Altas luces"}


class LumetriControls(QObject):
    changed = Signal()
    pick_requested = Signal(str)        # «hsl»: el siguiente clic en el preview elige el color

    def __init__(self) -> None:
        super().__init__()
        self._lum: Lumetri | None = None
        self._loading = False

        self.rows: dict[str, SliderRow] = {}

        def fila(campo, texto, rango):
            row = SliderRow(texto, *rango)
            self.rows[campo] = row
            row.changed.connect(self._push)
            return row

        self.basic_rows = [fila(*r) for r in BASIC_ROWS]
        self.creative_rows = [fila(*r) for r in CREATIVE_ROWS]
        self.hsl_rows = [fila(*r) for r in HSL_ROWS]
        self.hsl_fix_rows = [fila(*r) for r in HSL_FIX_ROWS]

        # --- ruedas ---
        self.wheels = {z: WheelBox(t) for z, t in ZONE_TITLES.items()}
        fila_ruedas = QHBoxLayout()
        fila_ruedas.setSpacing(8)
        for caja in self.wheels.values():
            caja.changed.connect(self._push)
            fila_ruedas.addWidget(caja, 1)
        self.wheels_widget = column(fila_ruedas, margins=(0, 0, 0, 0))

        # --- curvas ---
        self._curve_name = "m"
        self.curve_combo = QComboBox()
        for clave, texto, *_ in CURVES:
            self.curve_combo.addItem(texto, clave)
        self.curve_combo.currentIndexChanged.connect(self._curve_chosen)
        self.curve_editor = PointCurveEditor()
        self.curve_editor.changed.connect(self._curve_edited)
        boton = QPushButton("Restablecer curva")
        boton.clicked.connect(self.curve_editor.reset)
        self.curves_widget = column(self.curve_combo, self.curve_editor, boton,
                                    margins=(0, 0, 0, 0))

        # --- HSL secundario ---
        self.hsl_on = QCheckBox("Activar calificador HSL")
        self.hsl_on.toggled.connect(self._push)
        self.hsl_mask = QCheckBox("Mostrar máscara")
        self.hsl_mask.setToolTip("Enseña en gris lo que está seleccionado")
        self.hsl_mask.toggled.connect(self._push)
        self.hsl_pick = QPushButton("Cuentagotas: elegir color en el video")
        self.hsl_pick.setToolTip("Clic aquí y luego clic sobre el color en el monitor")
        self.hsl_pick.clicked.connect(lambda: self.pick_requested.emit("hsl"))
        self.hsl_widget = column(self.hsl_on, self.hsl_pick, self.hsl_mask,
                                 Collapsible("Calificador", *self.hsl_rows, abierto=True),
                                 Collapsible("Corrección de lo seleccionado", *self.hsl_fix_rows,
                                             abierto=True),
                                 margins=(0, 0, 0, 0))
        self.hsl_all = list(self.hsl_rows) + list(self.hsl_fix_rows)

        self.set_target(None)

    # --- el clip ---------------------------------------------------------------

    def _all_widgets(self) -> list[QWidget]:
        return (list(self.rows.values()) + list(self.wheels.values())
                + [self.curve_combo, self.curve_editor, self.hsl_on, self.hsl_mask,
                   self.hsl_pick])

    def set_target(self, lumetri: Lumetri | None) -> None:
        self._lum = lumetri
        self._loading = True
        try:
            for w in self._all_widgets():
                w.setEnabled(lumetri is not None)
            lum = lumetri if lumetri is not None else Lumetri()
            for campo, row in self.rows.items():
                row.set_value(int(round(getattr(lum, campo))))
            for zona, caja in self.wheels.items():
                caja.set_values(getattr(lum, f"{zona}_x"), getattr(lum, f"{zona}_y"),
                                getattr(lum, f"{zona}_lum"))
            self.hsl_on.setChecked(bool(lum.hsl_on))
            self.hsl_mask.setChecked(bool(lum.hsl_show_mask))
            self.curve_editor.set_points(lum.curve_points(self._curve_name))
        finally:
            self._loading = False

    # --- de los controles al clip ---------------------------------------------------

    def _push(self, *_args) -> None:
        if self._lum is None or self._loading:
            return
        lum = self._lum
        for campo, row in self.rows.items():
            # Solo lo que se movió de verdad: reescribir todo con el entero del
            # deslizador pisaría los decimales de un valor animado.
            if int(round(getattr(lum, campo))) != row.value():
                setattr(lum, campo, float(row.value()))
        for zona, caja in self.wheels.items():
            x, y, brillo = caja.values()
            setattr(lum, f"{zona}_x", x)
            setattr(lum, f"{zona}_y", y)
            setattr(lum, f"{zona}_lum", brillo)
        lum.hsl_on = self.hsl_on.isChecked()
        lum.hsl_show_mask = self.hsl_mask.isChecked()
        self.changed.emit()

    def _curve_chosen(self, indice: int) -> None:
        clave, _t, periodica, fondo, color = CURVES[indice][0:5]
        self._curve_name = clave
        self.curve_editor.periodic = periodica
        self.curve_editor.flat = clave in HUE_CURVES      # neutra según el modelo
        self.curve_editor.fondo = fondo
        self.curve_editor.color = QColor(color)
        self.curve_editor.set_points(self._lum.curve_points(clave) if self._lum else None)

    def _curve_edited(self) -> None:
        if self._lum is None or self._loading:
            return
        self._lum.set_curve_points(self._curve_name, self.curve_editor.points())
        self.changed.emit()

    # --- cosas que hace el cuentagotas -----------------------------------------------

    def apply_hsl_pick(self, valores: dict) -> None:
        """Pone el calificador alrededor del color elegido y enciende el HSL."""
        if self._lum is None:
            return
        for campo, valor in valores.items():
            setattr(self._lum, campo, valor)
        self.set_target(self._lum)
        self.changed.emit()

    def open_sections(self) -> dict[str, bool]:
        """Qué secciones traen algo, para que el panel las abra solas."""
        lum = self._lum
        if lum is None:
            return {}
        return {
            "basic": not lum.basic_is_neutral,
            "creative": not lum.creative_is_neutral,
            "curves": not (lum.rgb_curves_are_neutral and lum.hue_curves_are_neutral),
            "wheels": not lum.wheels_are_neutral,
            "hsl": bool(lum.hsl_on),
        }


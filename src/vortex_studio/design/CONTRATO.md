# Modo Diseño — cómo está armado

Gráficos animados dentro de Vortex Studio: After Effects para lo de todos los
días (títulos, tercios inferiores, rótulos, contadores) más los «Gráficos
esenciales» de Premiere. **No hay un motor de dibujo nuevo**: cada capa es una
capa de Vortex Photo (`photo.document.Layer`) y la pinta el `Renderer` de Photo.
Diseño le agrega el tiempo.

## Las piezas

| Archivo | Qué hace |
|---|---|
| `design/model.py` | `Composition` (tamaño, fps, duración, fondo, capas) y `CompLayer` (una capa de Photo + entrada/salida, keyframes, animación de un clic, padre). Las propiedades animables (`PROPS`) y leer/poner su valor. |
| `design/presets.py` | Animaciones de un clic (entrada y salida), el escalonado por letra/palabra/renglón, el contador de números y el animador de texto. `bake` las pasa a keyframes. |
| `design/geometry.py` | Matrices: de la capa al cuadro, con padres y punto de anclaje. |
| `design/render.py` | `CompRenderer`: el cuadro de una composición en un instante. |
| `design/flatten.py` | El puente con Photo: la composición «aplanada» en un instante es un `Document` de Photo, y lo que se cambie ahí se «absorbe» de vuelta. |
| `design/history.py` | Deshacer y rehacer de una composición. |
| `design/link.py` | El registro de composiciones publicadas: de ahí las lee el editor de video (el «Dynamic Link»). |
| `design/layout.py` | Cambios por clip (`overrides`) y cajas que abrazan a su texto. |
| `design/io.py` | Empaquetar composiciones con sus imágenes (para el `.vortex`) y las plantillas `.vdiseno`. |
| `design/templates.py` | Las 15 plantillas de fábrica. |
| `model/design_clip.py` | `CompClip`: la composición como clip del timeline. |
| `ui/design/session.py` | `DesignSession`: una `PhotoSession` cuyo documento es la composición aplanada. |
| `ui/design/timeline.py` | La línea de tiempo de capas (barras, propiedades, cronómetro, keyframes). |
| `ui/design/panels.py` | Plantillas, «Animar», ajustes de la composición y el editor de curvas. |
| `ui/design/window.py` | `DesignWindow`: la ventana del modo. |
| `ui/design/graphics_panel.py` | El panel «Gráficos esenciales» del editor de video. |
| `ui/design/host.py` | `DesignBridge`: todo lo que el editor de video sabe de Diseño. |

## El tiempo

- Una capa vive de `inp` a `out` (segundos de la composición). Sus keyframes van
  en **tiempo de la capa**: `local = t - offset`. Mover la barra cambia
  `inp`, `out` y `offset` a la vez, así que la animación viaja con ella;
  recortar solo cambia `inp` u `out`.
- `anim` es `{ruta: [[t, valor, interpolación, manijas?], …]}`, el mismo formato
  de `model/keyframes.py` (el del editor de video), por eso el editor de curvas
  es el mismo `CurveGraph`. Una propiedad tiene una o más rutas: Posición es
  `x` y `y`; un color son `r`, `g`, `b`, `a`.
- Cronómetro prendido = la propiedad tiene keyframes. `set_value` con la
  propiedad animada pone un keyframe; sin animar, cambia el valor fijo.
  La interpolación por omisión es «Suave».
- Las animaciones de un clic **no son keyframes**: se guarda el nombre
  (`anim_in`, `anim_out`) y su duración, y se calculan al pintar. Así cambiar
  de «Subir» a «Pop» no deja basura, y funcionan con cualquier texto. «Convertir
  en keyframes» las vuelve editables a mano.
- Emparentar: la hija hereda posición, giro y escala del padre (no la opacidad),
  como en After Effects. `geometry.reparent` conserva dónde se ve.

## Cómo se pinta un cuadro

`CompRenderer.render(comp, t, scale)` devuelve una `QImage` premultiplicada.

1. Para cada capa activa se saca su vista en `t` (`model.view`) y su matriz.
2. Su **contenido** (la capa sin posición, giro ni opacidad) lo dibuja el motor
   de Photo y se guarda en caché con una firma de lo que lo define. Mover, girar,
   escalar o desvanecer una capa **no la vuelve a dibujar**: solo se coloca de
   nuevo. Es lo que hace que una composición de 10 capas a 1080p vaya a ~8 ms.
3. Se coloca con `QPainter` entre píxeles (subpíxel), con su modo de fusión.
4. Texto por letra: mientras dura el escalonado el texto se parte en unidades
   (`text_units`) y cada una se coloca aparte; al terminar vuelve a ser una pieza.
5. Desenfoque de movimiento: 8 muestras dentro del obturador, solo en las capas
   que se mueven en ese cuadro.
6. Hay además un caché de cuadros enteros (por firma), para volver sobre lo visto.

La escala de la vista previa (`scale`) baja la resolución de todo; el contenido
se cachea en escalones para no redibujar por un zoom mínimo. **Al exportar
siempre va a escala completa**: el editor pide el cuadro al ancho real.

## El puente con Photo

El lienzo, la barra contextual y los paneles de Photo trabajan sobre un
`Document`. `flatten(comp, t)` arma ese documento con las capas activas en `t`
ya con sus valores animados, y guarda una foto de cómo quedó. Cuando Photo
cambia algo (`session.touch` / `commit`), `absorb` compara contra esa foto y
escribe solo la diferencia en la composición: como valor fijo o como keyframe
en `t` si la propiedad tiene el cronómetro prendido. Capas nuevas, borradas y
reordenadas se detectan igual. Por eso **Photo no se tocó** (salvo
`CanvasView.show_frame`, para pintar cuadros al reproducir).

Los cambios hechos directo en la composición (línea de tiempo, «Animar») van
por `session.change(etiqueta, fn)`, que vuelve a aplanar.

## Con el editor de video

- `Project.comps` guarda las composiciones. `link.publish(comp)` deja una copia
  congelada con su revisión; el editor **nunca** lee la composición viva (el
  render corre en otro hilo).
- `CompClip` (un `ImageOverlay`) apunta a `comp_id`. El compositor del editor
  llama `link.frame(comp_id, t, ancho, overrides)`: lo mismo para el preview
  que para exportar, por eso se ven igual.
- `CompClip.overrides` = `{id de capa: {campo: valor}}`: los cambios de
  «Gráficos esenciales › Editar». Son del clip, no de la composición, y se
  deshacen con el historial del editor.
- Al exportar, la cola congela el registro (`link.freeze` / `pin`): editar la
  composición a media exportación no cambia el archivo.
- La caché de render del timeline incluye la revisión de la composición.

## Guardado

Dentro del `.vortex`, en la llave `"diseno"`: `{"comps": […], "recursos": {…}}`
(las imágenes van comprimidas dentro: PNG, o WebP/JPG de calidad 95 si es una
foto opaca de más de 1 MP; al guardar se reducen las que pasan del doble del lado
mayor de la composición o de 4096 px, con id nuevo y sin tocar la sesión abierta;
ver `io.py`). Al cargar, los números pasan por `_num` (nada de NaN ni infinito) y
un clip cuya composición no está se conserva y pinta «Composición no
encontrada». Una composición en uso no se puede borrar; la que se borra queda en
la papelera del puente (`DesignBridge._trash`) y vuelve si al deshacer reaparece
un clip que la usa. El número de formato **no subió**: un
proyecto viejo abre sin composiciones, y una versión vieja del programa abre un
proyecto nuevo ignorando la llave. Las plantillas propias son archivos
`.vdiseno` en `<configuración>/plantillas-diseno`.

## Para agregar…

- **Una propiedad animable**: una entrada en `PROPS` y su acceso en `ACCESS`
  (`model.py`). Si cambia el contenido de la capa, entra sola a la firma.
- **Una animación de un clic**: una función `p → Offset` y su `Preset` en
  `presets.py`. Tiene que dar `NEUTRAL` en `p = 1` (hay prueba).
- **Una plantilla**: una función en `templates.py` y su nombre en `BUILDERS`.
  Ponle `label` a las capas que se deban poder editar desde el panel.

## Lo que no hay todavía

Video dentro de una composición, composiciones dentro de composiciones,
animaciones en bucle, máscaras animadas y cámaras 3D.

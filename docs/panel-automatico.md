# El panel de locke: el estado y cómo se rellena solo

El panel solo dibuja un estado, y le da igual quién escriba en él: tú con el ratón, la ruleta o el
lector automático. En **3DS y Switch se rellena solo**, mientras juegas y al guardar. En GBA va a mano.
DS, GB y GBC no tienen panel en la primera versión.

- [El estado](#el-estado)
- [Cómo se escribe en él](#cómo-se-escribe-en-él)
- [3DS: cómo se lee](#3ds-cómo-se-lee)
- [Switch: cómo se lee](#switch-cómo-se-lee)
- [Exportar el equipo](#exportar-el-equipo)
- [Lo que no se puede saber](#lo-que-no-se-puede-saber)
- [Animaciones y sonidos](#animaciones-y-sonidos)
- [Diseños](#diseños)
- [Las demás consolas](#las-demás-consolas)

## El estado

Un archivo por partida de locke: `data/panel/<juego>/<partida>.json`. Nunca se mezcla con la
partida del juego. A su lado puede haber:

| Archivo | Qué es |
| --- | --- |
| `.bak` | La versión anterior. Si el bueno se daña, se recupera sola. |
| `.dañado` | El archivo dañado, apartado. No se borra. |
| `.borrado` | Una partida de locke que quitaste. Cambiándole el final a `.json`, vuelve. |
| `medallas/` | Tus imágenes de medallas. |

Campos (`version: 1`; el código está en `pokedex/panel/state.py`):

| Campo | Contenido |
| --- | --- |
| `version` | Versión del formato. Si es mayor que la del launcher, no se abre ni se toca. |
| `id`, `nombre`, `creado`, `cambiado`, `terminado` | Datos de la partida de locke. |
| `juego` | `id`, `clave` (la del catálogo), `titulo`, `consola`. |
| `tipo` | `nuzlocke`, `randomlocke`, `reto` o `personalizado`. |
| `reglas` | Lista de `{texto, activa}`. |
| `vidas` | `total`, `modo` (`caido` o `derrota`) y `quedan` (dato). Hasta 9999; sumar con todas puestas sube también `total`. |
| `gimnasios` | Lista de `{nombre, lugar, limite, tipo, imagen, conseguido}`. `conseguido` es un dato. `tipo` es `gimnasio`, `prueba`, `gran prueba` o `liga`. |
| `limite.extra` | Niveles de más o de menos hasta la siguiente medalla. El límite no se guarda: sale del siguiente gimnasio. |
| `limite.niveles` | Cambio de nivel (%) del randomizado que ya llevan los límites de los gimnasios. Al abrir la partida, si la ROM tiene otro, se ajustan los que no hayas cambiado a mano. |
| `equipo` | Hasta 6 Pokémon: `id`, `ref`, `variocolor` y los datos `especie`, `mote`, `nivel` y `estado` (`vivo`, `debilitado`, `caido`). |
| `reserva` | Los que están en el PC. |
| `cementerio` | Como el equipo, con `donde` y `cuando`. |
| `capturas` | Lista de `{ruta, especie, mote, lograda}`. |
| `dudas` | Los `id` por los que se está preguntando «¿Ha caído?». |
| `contadores` | `intentos` y `derrotas` (datos). Las muertes son las del cementerio. |
| `rival` | `nombre`, `ganados`, `perdidos` (reto entre dos). |
| `ruleta` | Última tirada: `nombre`, `rueda`, `cuando`. |
| `confirmar_solo` | Dar por caído sin preguntar. |
| `entrenador`, `anterior`, `apartados` | Del lector: de quién es la partida, cuál no hay que leer y a quién has quitado tú. |
| `ultimo` | Último suceso: `tipo`, `texto`, `origen`, `cuando`. |

### Los datos llevan su origen

```json
{"valor": 23, "origen": "manual", "cambio": "2026-12-26T18:04:11", "auto": 22, "fijado": true}
```

- `origen` dice quién puso el valor y `cambio`, cuándo.
- `auto` es lo último que dijo el lector, aunque no se esté usando.
- `fijado` aparece si corriges algo que el lector ya había dicho. Desde ahí manda lo tuyo, hasta
  que pulses «Volver a lo automático» en las opciones del panel.
- Lo que apuntaste a mano antes de que hubiera lector no se fija: el lector lo actualiza.

Vidas, contadores y vivo/debilitado/caído no se fijan, porque no son lecturas sino consecuencias.
Con el estado cuenta el cambio: si el lector repite «debilitado», no se vuelve a preguntar.

## Cómo se escribe en él

Siempre igual, lo haga el ratón, la ruleta, el simulador o un lector:

```python
from pokedex.panel import store
run, aviso = store.active(config, game)
run.apply({"tipo": "datos", "pokemon": mid, "nivel": 24}, "auto")
```

| Suceso | Campos |
| --- | --- |
| `entra` | `especie`, `mote`, `nivel`, `ref`, `ruta`, `variocolor`; o `de_reserva`; o `del_cementerio` (vuelve al equipo, pero sigue caído) |
| `datos` | `pokemon` y los que cambien: `especie`, `mote`, `nivel`, `variocolor` |
| `estado` | `pokemon`, `estado` (`vivo` o `debilitado`). Desde `auto`, `debilitado` pregunta |
| `cae`, `sigue`, `quita`, `reserva`, `revive`, `donde` | `pokemon` (y `donde`) |
| `medalla` | `gimnasio` (posición desde 0), `conseguida` |
| `vida`, `limite` | `cambio` |
| `derrota` | |
| `captura`, `borra_captura` | `ruta`, `especie`, `mote`, `lograda`; o `indice` |
| `ruleta` | `nombre`, `rueda` |
| `combate` | `ganado`, `cambio` |
| `soltar` | |

Un suceso mal formado no cambia nada y devuelve `False`. `store` guarda una sola copia viva de
cada partida: hay que pedírsela siempre a él y llamar a `apply` desde el hilo de la ventana. Un
lector en otro hilo debe mandar sus sucesos con una señal de Qt.

El lector usa además `guarda` (uno nuevo en las cajas), `vincula` (reconoce a uno que apuntaste a
mano) y `orden`. Para no avisar diez veces, agrupa lo que manda con `run.together()`.

`ref` es cómo reconoce el lector a un Pokémon: su constante de cifrado en 3DS y Switch, su PID en GBA. No
cambia al evolucionar.

Para probar sin juego: `python tools/simular_panel.py`.

## 3DS: cómo se lee

Vale para X, Y, Rubí Omega, Zafiro Alfa, Sol, Luna, Ultrasol y Ultraluna. Todo es solo lectura.

| Archivo | Qué hace |
| --- | --- |
| `pokedex/panel/pkm67.py` | Entiende un Pokémon y una partida `main`. Contrastado con PKHeX.Core. |
| `pokedex/panel/memory.py` | Lee la memoria del emulador que ha abierto el launcher. |
| `pokedex/panel/live67.py` | Encuentra el equipo en esa memoria y lo sigue. |
| `pokedex/panel/fight89.py` | En Switch, los PS y el nivel durante un combate. |
| `pokedex/panel/watcher.py` | El hilo que mira la partida cada segundo y el equipo 4 veces por segundo. |
| `pokedex/panel/sync.py` | Compara lo leído con el locke y manda los sucesos. |

**Al guardar.** Cuando `main` cambia y lleva un segundo quieto, se lee entero a memoria y se trabaja
con esa copia. Da equipo, cajas, lugar de captura, medallas y pruebas. En Alola, una prueba está
superada si tienes el cristal Z que da.

**Mientras juegas.** El proceso de Azahar se abre con permiso de lectura y nada más
(`PROCESS_VM_READ`): Windows no deja escribir con él. No hay direcciones apuntadas a mano:

1. La partida guardada dice qué Pokémon hay. Cada uno empieza por su `ref`, que está igual en memoria.
2. Donde aparece, se comprueba que sea un equipo: suma de control, nivel y PS que cuadren.
3. Desde ahí se releen solo esos bytes. El sitio se recuerda para la próxima vez.
4. Si hay varias copias (la del juego, la de la partida, la de un combate), manda la última que cambie.

Las cajas se buscan igual, por el primer Pokémon que tengas guardado en ellas, y se miran una vez por
segundo: así una captura que va al PC sale al momento. Si aún no hay ninguno, la primera sale al guardar.

Así no depende del idioma ni de la versión del juego, y funciona con ROMs randomizadas.

**Por qué no el RPC de Azahar.** Viene apagado, abre un puerto que también permite escribir, y dos
Azahar abiertos se lo disputan. Leyendo por proceso, cada panel mira el suyo.

**El coste.** Leer la memoria de otro programa es algo que un antivirus puede mirar con recelo. Aquí
solo se hace con el emulador que abre el launcher y se apaga con «Rellenar solo». Sin comprobar con
antivirus reales.

## Switch: cómo se lee

El mismo sistema, con Ryujinx. Vale para Let's Go, Espada y Escudo, Diamante Brillante y Perla
Reluciente, Leyendas: Arceus y Escarlata y Púrpura. El formato está en `pkm89.py` y el lector en `live89.py`.

**La partida.** De las carpetas `bis/user/save` de Ryujinx se lee la que dice ser de ese juego (el
número va en `ExtraData0`). El launcher sigue sin hacer copias de Switch si no eliges tú la carpeta.

**La memoria.** Ryujinx tiene la del juego vista desde dos sitios a la vez, y por ese par se la
reconoce, sin depender de su versión. Se recorre a trozos cortos entre lectura y lectura, y solo las
páginas que el juego usa: leer las demás gastaría RAM.

| Juego | Al momento | Al guardar |
| --- | --- | --- |
| Espada, Escudo | Equipo, nivel, PS, evolución, cajas y medallas. | Todo |
| Los otros | Equipo, nivel, PS y evolución. | Todo |

**El equipo está dos veces.** El que va seguido (en Espada y Escudo, siempre en el mismo sitio) es el
de la partida guardada: solo cambia al guardar. Se vio con un Escudo real, donde una captura no salía
hasta guardar. El que cambia mientras juegas se busca así:

1. Donde aparece uno de los tuyos suelto, se miran los 32 KB de cada lado: tienen que salir seis
   huecos a la misma distancia, unos con Pokémon y otros libres (un hueco libre tiene siempre los
   mismos bytes). Se apunta el sitio para probarlo primero la próxima vez.
2. Si no están a la misma distancia, se vigila lo que aparece cerca. Uno nuevo solo cuenta si lleva
   tu número de entrenador y su Poké Ball: así no se cuela un salvaje.
3. Uno que falta no se da por ido hasta pasados unos segundos, o en cuanto sale en una caja.

Si al guardar hay alguien que no se había visto en directo, se vuelve a buscar y se deja
`data/logs/panel-memoria.bin.gz`: los trozos de memoria del juego cercanos al equipo. No sale del PC.

**Durante un combate** el equipo se queda como estaba y se pone al día al acabar (visto con un Escudo
real). Los PS y la experiencia de ese rato van en una ficha aparte, que busca `fight89.py`: experiencia,
especie, PS máximos y PS, juntos. No lleva suma de control, así que hay más cuidado:

- Se busca cerca del equipo, donde estuvo la otra vez y, si no, en toda la memoria.
- Un resto de otro combate no cuenta hasta que se mueve algo a su lado.
- El juego calcula el turno entero y luego lo enseña. Hay un grupo de fichas que se adelanta y otro que
  va con la pantalla: se reconoce porque llega a lo mismo más tarde, y solo se cuenta lo que dice él.
- Ese grupo cambia al empezar el ataque, antes de que se vea el golpe (Escudo real, combate doble). Una
  bajada de PS espera a lo siguiente que enseñe el juego o, como mucho, 6 segundos.
- Si el de la pantalla no se encuentra, un cambio se guarda hasta que empieza otro turno, acaba el
  combate o pasan 45 s. Mejor tarde que destripar el golpe.
- Si un combate acaba sin haberlas encontrado, se buscan los restos y se deja `panel-memoria.bin.gz`.

El punto dorado solo se enciende cuando se sigue el equipo de verdad, no el de la partida.

En Arceus, los señoriales se marcan a mano. Espada y Escudo guardan un número para las medallas que
con 3 y 7 se puede entender de dos formas: se toma la que da menos, para no celebrar una de más.

La Liga nunca sale superada sin todas las medallas. En Espada y Escudo la fecha del Hall de la Fama ya
viene puesta al empezar (es la del inicio), así que además tiene que ser de días después. Si no está
claro, se marca a mano.

## Exportar el equipo

El botón «Exportar equipo» copia el equipo en el formato de texto de Pokémon Showdown, en inglés.
Lo prepara PokeBridge con PKHeX.Core (`tools/pokebridge/Team.cs`); la parte de aquí es `export.py`.

1. Con el juego abierto y leído al momento: el equipo de ahora.
2. Si no, el de la última partida guardada, con su hora. También en GBA.
3. Si no se puede leer ninguna, lo apuntado en el panel: especie, mote y nivel.

El botón dice cuál de las tres ha sido. Los caídos y los huevos no se exportan. Si un Pokémon lleva un
objeto que no sirve en combate (Piedra Eterna, Moneda Amuleto…), Showdown no lo reconoce: se quita allí.

## Lo que no se puede saber

- En una partida recién empezada, el equipo no se encuentra hasta que guardas una vez, y el panel lo
  avisa. En Espada y Escudo se busca sin esperar: se lee quién es el jugador y solo valen seis huecos
  en los que todos sean suyos y estén capturados. Sin comprobar todavía en un juego real.
- Si pierdes y el juego te cura al instante, puede que el panel no llegue a ver los PS a cero.
- En un combate de Switch, si no se encuentra la ficha de PS, el cambio sale al terminarlo.
  La ficha está vista en un Escudo real; en los otros juegos, sin comprobar.
- Una ruta gastada sin captura. Se apunta a mano.
- Ser campeón en X, Y y ROZA. Se marca a mano.

Cuando ve a uno debilitado, el panel pregunta «¿Ha caído?», y la pregunta sigue aunque lo cures.
Con «Dar por caído sin preguntar», lo hace solo. Si la partida es de otro entrenador, no toca nada y
pregunta si empiezas otro intento. En el online no hay panel ni lector.

## Animaciones y sonidos

El tablero compara cómo estaba la partida y cómo queda, y de ahí saca los «momentos»
(`pokedex/ui/panel_moments.py`): nivel, evolución, captura, ida y vuelta al PC, medalla o prueba,
caída, vida perdida o ganada, derrota y Liga. Da igual si lo ha escrito el lector o tú.

- Van en cola, de uno en uno. Lo igual se junta: si suben tres a la vez, es una sola animación.
- Lo que espera su turno se sigue viendo como estaba. Los botones responden siempre.
- Deshacer, cambiar la configuración y la primera lectura de una partida no se celebran.
- Solo se repinta el trozo que se mueve, y con menos imágenes por segundo si el PC va justo. Sin
  animación en marcha, el panel no pinta nada.
- Los sonidos (`pokedex/assets/sonidos`) son síntesis propia: los hace `tools/hacer_sonidos.py`. Si
  suena la ruleta, el panel se calla.
- Las dos cosas se quitan por separado en las opciones del panel. Ahí está también el volumen, que solo
  cambia el de los sonidos del panel y se guarda por juego, como lo demás.

Para verlas sin jugar: `python tools/simular_panel.py`, «Verlo todo, seguido».

## Diseños

Al completar un juego se desbloquea su diseño de panel y se pone solo. Completar es superar la Liga; en
Leyendas Arceus, que no tiene, los cinco señoriales. Si hay un variocolor en el equipo (los caídos cuentan, los
del PC no) es el `shiny`; si no, el `normal`. Se cambia en las opciones del panel, «Diseño del panel…», y vale
para cualquier juego.

| Archivo | Qué es |
| --- | --- |
| `pokedex/panel/datos/disenos.json` | Las URL: `{"sword": {"normal": "https://…", "shiny": "https://…"}}`. El juego es la clave de `catalog.py`. |
| `pokedex/panel/datos/estilos.json` | El fondo pintado de cada juego y variante: colores, motivo, qué se mueve, y color, opacidad y tope de los bloques. |
| `pokedex/panel/designs.py` | Cuándo se gana uno y qué tienes. |
| `pokedex/ui/panel_designs.py` | Junta el fondo: el pintado y, encima, la imagen descargada. |
| `pokedex/ui/panel_styles.py` | Los nueve motivos, que comparten varios juegos con otros parámetros, y las luces que se mueven. |
| `data/panel/disenos.json` | Lo desbloqueado. Aparte de las partidas: un nuevo intento no lo borra. |
| `data/disenos/` | Las imágenes ya descargadas. Si cambias una URL, se baja la nueva. |

- Sin URL, sin internet o si la imagen falla, sale el fondo pintado. Un juego sin estilo usa un degradado con sus
  colores.
- La imagen sale entera y centrada, sin estirarse ni recortarse, encima del fondo, que se ve en lo
  transparente y en lo que sobra. Vale cualquier proporción.
- Cada partida de locke da un diseño, el que tocaba al acabar.
- Deshacer la Liga lo quita solo si se ganó desde que abriste el juego. Que el lector vuelva atrás no lo quita.
- `tope` es lo más claro que se ve a través de un bloque. Con él, todos los textos pasan de 4,5:1.
- «Fondo animado», en las opciones del panel, mueve el fondo y las llamas de las vidas. El fondo quieto se pinta una
  vez por tamaño; encima solo se repinta donde algo se mueve, a unas 22 imágenes por segundo, y menos si al ordenador
  le cuesta. Se para con el panel oculto, plegado o tapado por una hoja, y espera mientras hay otra animación.
- Para verlos sin desbloquear nada: `python tools/simular_panel.py --diseno sword:shiny`. Con `--fotos CARPETA`,
  capturas de todos los casos y tamaños.

## Las demás consolas

| Consola | Al guardar | Mientras juegas |
| --- | --- | --- |
| DS (melonDS 1.1) | Sí: PokeBridge ya lee el equipo. | Por probar igual que en 3DS. No tiene scripts ni RPC. |
| GBA, GB, GBC (mGBA 0.10.5) | Sí: PokeBridge ya lee el equipo. | Por probar igual. Trae scripts, pero hay que cargarlos a mano cada vez. |

En la primera versión, GBA se queda a mano y DS, GB y GBC van sin panel.

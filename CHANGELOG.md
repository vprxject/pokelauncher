# Cambios

## v1.9.8 — 26/12/2026

- **Panel de locke junto al juego.** Vidas, medallas, límite de nivel, equipo y cementerio al lado del emulador, con
  animaciones y sonidos. En 3DS y Switch se rellena solo; en GBA lo apuntas tú.
- El panel lee la memoria del emulador que abre el launcher, solo con permiso de lectura. No cambia nada del
  juego ni envía nada.
- **Exportar equipo** copia tu equipo en el formato de Pokémon Showdown.
- **Cerrar juego** desde el launcher. Si el emulador no responde, te pregunta antes de forzarlo.
- Online de 3DS en PCs lentos: el launcher insiste hasta que Azahar entra en la sala con su contraseña. Si no puede,
  te la enseña con un botón para copiarla y otro para volver a intentarlo.
- Si tu amigo y tú os llamáis igual, en la sala sales con un 2 detrás: antes no te dejaba entrar.
- La conexión automática usa el servidor de iroh que antes contesta.

## v1.9.7 — sin publicar

- **El online de 3DS ya no depende de tu router.** Al crear la sala eliges: **Automático** (no instalas nada; tu
  amigo pega la invitación y entra) o **Radmin VPN**. Puedes dejar una fija.
- Automático usa los servidores gratuitos de iroh: no siempre están disponibles y ven las IPs, pero no lo que
  jugáis, que va cifrado. Los dos necesitáis esta versión.
- Si falla, sale una guía con qué hacer. Ya no pide llamar a tu compañía. Abrir el puerto en el router sigue en
  «Opciones de la sala».
- **Online de 3DS: Azahar ya no dice que la IP no es válida al crear la sala.** Si una tecla suelta caía en
  su ventana, la dirección quedaba mal escrita. Ahora el launcher borra y escribe cada campo entero, de una vez.
- La página de Online 3DS ya no corta textos y te dice cuándo has entrado de verdad en la sala.
- Si la conexión automática falla, el mensaje explica qué hacer en la ventana de Azahar.
- En Sol y Luna, las indicaciones dentro del juego llevan a la Festi Plaza.
- Copias: «Abrir carpeta» abre siempre la carpeta del juego, aunque aún no tenga copias, y la lista se
  actualiza al volver. Así puedes traer una copia de otro PC.

## v1.9.6 — sin publicar

- La ventana para extraer el RomFS de Espada y Escudo dice en qué carpetas lo detecta.

## v1.9.5 — sin publicar

- RomFS de Espada y Escudo: si lo extraes en una carpeta tuya, ya no hay que cerrar Ryujinx para que el
  launcher siga. Si lo encuentra pero no vale, dice qué le pasa y qué hacer.
- Antes de extraerlo, avisa si no queda sitio en el disco.
- Sin la actualización 1.3.2 en las ROMs, ahora también se busca un RomFS que ya tengas extraído.

## v1.9.4 — sin publicar

- El RomFS de Espada y Escudo se encuentra también fuera de las carpetas de siempre, por ejemplo en los
  datos de Ryujinx: si no está en ellas, se busca en el resto del PC. No se confunde con los mods.

## v1.9.3 — sin publicar

- **Switch se prepara solo.** El launcher busca en tu PC las claves y el firmware que ya tengas (en tus
  ROMs, Descargas, Escritorio, Documentos, otras copias de PokeLauncher y otros emuladores de Switch)
  y los copia a su sitio, sin elegir rutas ni pasar por Ryujinx. Los originales no se tocan y nada
  sale de tu PC. Si el firmware está dañado, lo dice y no lo pone.
- **El RomFS de Espada y Escudo se encuentra esté donde esté** entre esas carpetas, aunque al extraerlo
  eligieras otra. Al cerrar Ryujinx, el randomizer sigue solo.

## v1.9.2 — sin publicar

- **El online de 3DS ya no pasa a Radmin VPN sin avisar.** Si la conexión directa falla, sale una guía
  que dice qué ha fallado y qué hacer, con los datos de tu PC. Al volver a probar, cambia según lo que
  encuentre; cuando funciona, abre la sala sola.
- Se puede jugar sin Radmin aunque el router no tenga UPnP, abriendo el puerto a mano. El launcher lo
  recuerda y avisa si la IP de tu PC cambia.
- Si la invitación va por Radmin, propone crear la sala al revés antes de instalar nada.
- Con la sala abierta, «¿Tu amigo no consigue entrar?» repasa qué puede estar fallando.
- Los enlaces del aviso de Radmin al unirse (abrir, instalar, copiar) no hacían nada. Arreglado.

## v1.9.1 — sin publicar

- **Copias de seguridad**: restaurar la copia más antigua con el cupo lleno ya no la borra; si has
  movido o renombrado la carpeta o la ROM, se restaura en la partida que usas ahora; y una copia
  dañada ya no toca tu partida.
- Los .cia cifrados: el launcher ya no enlaza ninguna herramienta. Si ya tienes una, se elige igual.
- Buscar actualizaciones ya no necesita un token de GitHub.
- El proyecto pasa a tener licencia GPL-3.0.
- **Ruleta con más emoción**: gira más despacio, frena casilla a casilla y suena como una
  tragaperras. El sonido se quita con el altavoz que hay junto al título.

## v1.9.0 — 26/12/2026

- **Interfaz nueva, con la imagen de V Project**: colores, tipografía, formas e icono propios en
  todas las pestañas, los Ajustes y los diálogos.
- Biblioteca: portadas enteras, generaciones en una tira arriba y el botón Jugar bajo el título.
- Randomizar: todas las opciones seguidas, con un índice al lado, y el resultado bajo el botón.
- Combate online: crear y unirse en los dos brazos de una V; la llama se enciende al abrir la sala.
- Ruleta: ruedas más grandes, con el nombre de cada opción, y la casilla que sale se adelanta.
- El foco del teclado se ve siempre y los mensajes breves salen abajo solo cuando pasa algo.
- **Guía rápida** la primera vez que se abre: cómo empezar y para qué sirve cada pestaña. Quien ya
  venía jugando no la ve; está en Ajustes › General.
- **Las ROMs nuevas salen solas** al volver al launcher después de copiarlas, sin pulsar F5.
- **Diagnóstico** mira también si tu router puede abrir una sala de 3DS (sin abrir nada) y si están
  listos los datos para randomizar Espada y Escudo, y avisa si quedan restos de la extracción.

## v1.8.1 — 26/12/2026

- Los mensajes con texto largo salían cortados por la derecha en pantallas grandes. Arreglado en
  todos, y con los botones en español.
- **Azahar entra solo en la sala también la primera vez.** Si nunca se había abierto, el launcher
  lo abre y lo cierra una vez para crear su configuración; antes había que conectar a mano.
- Si tu conexión no permite la directa y se usa Radmin, lo explica debajo de la invitación.

## v1.8.0 — 26/12/2026

- **Combate online de 3DS sin Radmin VPN.** Al crear la sala, el launcher abre el puerto en tu
  router (UPnP), solo mientras juegas, y lo cierra al terminar. El que se une no hace nada más
  que pegar la invitación. Si tu router o tu compañía no lo permiten, avisa y se puede crear la
  sala desde el otro PC o usar Radmin como hasta ahora.
- Cada sala lleva una contraseña distinta, que va en la invitación y se escribe sola en Azahar.
- Al unirte se comprueba que la sala contesta de verdad antes de abrir el juego.
- En «Opciones de la sala» se puede elegir «Solo Radmin VPN». El registro oculta las IPs públicas.

## v1.7.0 — 26/12/2026

- **Combate online en Switch** (Espada y Escudo, y los demás de Pokémon con juego local), con
  la misma pestaña y las mismas invitaciones que en 3DS. Usa el multijugador por Internet de
  Ryujinx: no hace falta Radmin VPN, ni tocar el firewall, ni poner IPs.
- Al unirte, avisa si no tenéis la misma versión del juego o el mismo random.

## v1.6.0 — 25/12/2026

- **Randomizer de Espada y Escudo (1.3.2).** Salen en la pestaña Randomizar con los mismos
  presets: iniciales, salvajes, incursiones Dinamax, regalos y estáticos, entrenadores,
  movimientos, tipos, estadísticas, habilidades, MT/DT, evoluciones por intercambio y
  tiendas. Lo que no existe para estos juegos sale desactivado. Zacian, Zamazenta y
  Eternatus no se cambian (rompería la historia).
- No se crea otra ROM: es un mod que el launcher pone en Ryujinx al jugar la versión random
  y quita al jugar la original. Tus otros mods no se tocan.
- La primera vez hay que extraer los datos del juego con Ryujinx (el launcher guía el
  proceso, le pasa a Ryujinx la carpeta del juego, se queda con unos MB y borra el resto).
- La actualización del juego (.nsp con …800 en el nombre) se pone sola en Ryujinx.
- El mismo juego de Switch en .xci y .nsp sale una sola vez en la Biblioteca.
- Portadas oficiales de los juegos de Switch: se descargan solas la primera vez.
- Ryujinx ya no pregunta al abrirse si quieres actualizarlo.
- En Randomizar, el panel Generar se desplaza si no cabe, en vez de solaparse.

## v1.5.0 — 25/12/2026

- **Switch sin configurar nada.** La portable trae Ryujinx (modo portable). La primera vez
  que abres un juego de Switch te pide tus claves (`prod.keys`, y `title.keys` si las
  tienes) y tu firmware, los pone en su sitio y ya está. No vienen con PokeLauncher ni van
  nunca en la portable. También en Ajustes → Emuladores → Preparar Switch.
- Diagnóstico: claves y firmware de Switch.
- Esta versión trae un emulador nuevo: la actualización baja el zip completo una vez.

## v1.4.2 — 16/12/2026

- Si no se pueden buscar actualizaciones porque el repositorio es privado y falta el token
  (o está mal), sale un aviso arriba con **Poner token**. Sin conexión no molesta.
- Pruebas automáticas en GitHub en cada push (incluida una prueba de humo de la ventana).
- Por dentro: la ventana principal se ha partido en piezas más pequeñas.

## v1.4.1 — 16/12/2026

- Primera actualización por el launcher: debería llegar sola desde la v1.4.0 con el zip
  pequeño (sin volver a bajar emuladores).

## v1.4.0 — 16/12/2026

- **Soporte de .cia.** Los `.cia` de la carpeta de ROMs salen en la Biblioteca («3DS · sin
  instalar») con el botón **Instalar en Azahar**: se instalan junto con su actualización y
  DLC (si están en la carpeta) y el juego pasa a salir como uno más. El `.cia` no se toca.
- **.cia cifrados**: se descifran antes de instalar con la herramienta que ponga cada uno. No
  viene con PokeLauncher (lleva las claves de la consola). Ruta en Ajustes → Emuladores.
- Antes de instalar comprueba que Azahar está cerrado y que hay espacio en el disco.
- Diagnóstico: .cia pendientes y si está el desencriptador.
- La portable se niega a generarse si lleva dentro claves o el desencriptador.
- **Actualizaciones desde el launcher.** Al abrirlo mira las Releases de GitHub y, si hay
  versión nueva, sale un aviso arriba con **Actualizar ahora**: descarga, se cierra unos
  segundos y se vuelve a abrir ya actualizado. Si la versión nueva no cambia los emuladores
  baja solo un zip pequeño con el código; si los cambia, baja el completo y los actualiza
  él (sin instalar nada). Nunca toca partidas, ROMs, ajustes ni copias, y si algo falla
  deja la versión anterior. Ajustes → Actualizaciones (con token si el repo es privado).
- Cada release trae dos zips: el completo y el de actualización (`…-actualizacion-r….zip`).
- Los avisos de colores ya no se cortan con el escalado de Windows.

## v1.3.0 — 15/12/2026

- **Combate online casi sin pasos.** Un botón para crear la sala y otro para unirse; lo demás
  lo hace el launcher:
  - **Firewall**: la primera vez que creas una sala pone las reglas (aviso de Windows, una
    vez). Solo el puerto de la sala y solo para la red de Radmin y la de casa; quita los
    bloqueos que deja el aviso de Windows si alguna vez se canceló.
  - **Radmin VPN**: «Instalar Radmin VPN» descarga el instalador oficial, comprueba que está
    firmado por Famatech y lo instala. Si no estás conectado, te dice a qué red unirte (va
    en la invitación, con botones para copiar nombre y contraseña) y se actualiza solo.
  - **Azahar**: se conecta solo a la sala, con la IP y el puerto ya puestos. A cada uno le
    pone su nombre (Ajustes → Online), así ya no chocan dos «AZAHAR».
  - Antes de abrir Azahar, el invitado comprueba que llega al PC del anfitrión y, si no,
    explica qué revisar.
  - La sala enseña quién ha entrado. Salas sin contraseña de serie (solo entra vuestra red
    de Radmin); se puede poner una en «Opciones de la sala».
- Ajustes → Online: tu nombre en la sala y tu red de Radmin para las invitaciones.
- Diagnóstico: reglas del firewall y nombre en la sala.
- Guía del combate online reescrita.

## v1.2.1 — 15/12/2026

- **Diagnóstico** (Ajustes → Diagnóstico): comprueba emuladores, randomizer y Java, PKHeX,
  PokeBridge y .NET, carpetas, partidas de cada juego (leyéndolas con PKHeX), Radmin y
  procesos colgados. «Copiar informe» deja un texto para pegar, sin tu usuario ni tu IP.
- **Registro de errores** en `data/logs/pokelauncher.log`: emuladores, randomizer, ruleta y
  cualquier error inesperado (con aviso en pantalla).
- Randomizar juegos de **3DS** ya funciona: el modo consola del randomizer nunca daba
  memoria extra a 3DS, decía «Randomized successfully!» sin guardar la ROM y no quitaba las
  opciones que el juego no admite (los colores aleatorios rompían X/Y).
- Los errores del randomizer se explican en el aviso rojo, sin la ayuda de la consola.
- Mover o renombrar la carpeta del launcher ya no rompe las rutas; avisos sin cortar.

## v1.2.0 — 15/12/2026

- **La ruleta escribe en la partida.** Elige «Tu partida» y pulsa **Aplicar** en el
  resultado: objetos competitivos, evolutivos, bayas, MT y mentas (solo los que existen en
  ese juego) a la mochila; Pokémon o legendario a elegir (lista de la Pokédex del juego,
  con nivel) y huevos aleatorios a la caja del PC; IVs y EVs al máximo; parche y cápsula
  de habilidad; Amuleto Iris.
- Castigos del perdedor aplicables: perder el objeto equipado, Pokémon del equipo al PC,
  mitad del dinero y liberar un Pokémon de la caja. Siempre pregunta dos veces.
- Antes de cada cambio se hace una copia de la partida y no se puede aplicar con el juego
  abierto. El historial marca las tiradas aplicadas (✓).
- **PKHeX incluido** (26.12.02): «Editar partida con PKHeX» en la Biblioteca y en la Ruleta
  abre PKHeX con la partida del juego (haciendo antes una copia). Ruta configurable en
  Ajustes → Emuladores.
- La versión portable trae .NET 10 (necesario para PKHeX), sin instalar nada.

## v1.1.0 — 15/12/2026

- Nuevo nombre: **PokeLauncher** (antes «Pokédex Launcher»). Tu configuración, copias y
  ROMs randomizadas se conservan.
- Interfaz rediseñada: tema oscuro con acento rojo, logo propio, barra superior con
  navegación e iconos, y la misma familia de tarjetas, botones y campos en toda la app.
- Randomizar: presets en tarjetas, categorías con contador de cambios, interruptores y
  deslizadores, buscador de juegos, progreso con tiempo, resultado con «Jugar ahora» y
  registro plegable.
- Combate online: estado de Radmin siempre visible, guía en 5 pasos, tarjetas de crear
  sala / unirse con estado «sala abierta», invitación en una línea y validación al pegarla.
- Ajustes con secciones (General, Emuladores, Gráficos, Online).
- Barra de título oscura en Windows e icono propio en la barra de tareas.
- Portadas oficiales para los juegos de GB, GBC, GBA, DS y 3DS (en español cuando existe),
  incluidas en el repositorio. Las tuyas (Cambiar portada…) siguen teniendo prioridad.
- Nueva pestaña **Ruleta** para lockes: ruleta del ganador y del perdedor (se pueden girar a
  la vez), cada opción con su Pokémon y su porcentaje; más porcentaje = más casillas,
  repartidas por toda la rueda. Opciones editables, opciones propias (con Ditto) e
  historial de tiradas.
- Al cerrar el launcher se cierra todo lo que abrió: emuladores (como si pulsaras la X, y
  después se hace la copia de la partida), la sala de combate, el randomizer y, según el
  ajuste «Radmin VPN al salir», la ventana de Radmin.
- Si el launcher se cierra de golpe o se cuelga, Windows cierra también esos procesos.
- Al iniciar avisa si quedan procesos de una sesión anterior y ofrece cerrarlos.
- No se pueden abrir dos launchers a la vez.
- Azahar ya no pregunta «¿parar la emulación?» al cerrarlo desde el launcher.

## v1.0.0 — primera versión

- Biblioteca de ROMs de Pokémon (Gen 1–9) por generación y consola, con portadas generadas.
- Reconocimiento por cabecera (GB/GBA/DS), Title ID (3DS/Switch) y nombre de archivo.
- Detección de juegos instalados en Azahar.
- Copias de seguridad automáticas y restauración de partidas.
- Randomizer integrado (UPR FVX) con presets y pestaña de ROMs randomizadas.
- Combate online en 3DS con salas de Azahar y Radmin VPN.
- Ajustes gráficos: shader de GBA, resolución de DS y 3DS, filtros de texturas.
- Versión portable para Windows con Python y emuladores incluidos.

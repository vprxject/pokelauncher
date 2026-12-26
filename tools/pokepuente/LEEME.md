# PokePuente

Une los dos PCs en el online de 3DS sin abrir puertos. Lleva los paquetes de la sala de Azahar por
[iroh](https://github.com/n0-computer/iroh): directo entre los dos PCs si se puede y, si no, por un repetidor. Va cifrado de
punta a punta. Por defecto usa los repetidores públicos y gratuitos de n0, que ven las IPs pero no el contenido.

Lo usa `pokedex/bridge.py`. El programa compilado va en `pokedex/puente/`.

    cargo build --release --target x86_64-pc-windows-gnu

Las licencias de sus bibliotecas están en `LICENSES/pokepuente-dependencias.txt`. Licencia: GPL-3.0-only.

- `POKEPUENTE_REPETIDOR=https://…` usa otro repetidor, por ejemplo uno propio, en el PC donde se ponga.
- `--features prueba` acepta repetidores con certificado de prueba. Es solo para probar: no se distribuye.

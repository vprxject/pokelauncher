# Software de terceros

El repositorio contiene el código del launcher (GPL-3.0, ver `LICENSE`) y las portadas. La **versión portable** (Releases)
incluye además estos programas, sin modificar, cada uno con su licencia:

| Programa | Versión | Licencia | Código fuente |
|---|---|---|---|
| mGBA | 0.10.5 | MPL-2.0 | https://github.com/mgba-emu/mgba/tree/0.10.5 |
| melonDS | 1.1 | GPL-3.0 | https://github.com/melonDS-emu/melonDS/tree/1.1 |
| Azahar | 2126.2 | GPL-2.0 | https://github.com/azahar-emu/azahar/tree/2126.2 |
| Ryujinx (Ryubing, canary) | 1.3.163 | MIT | https://github.com/Ryubing/Ryujinx |
| pkNX (formatos, listas y lógica del randomizer de Espada/Escudo, reescritos en Python) | 3bc649e | GPL-3.0 | https://github.com/kwsch/pkNX/tree/3bc649e |
| Universal Pokémon Randomizer FVX | 1.6.4 | GPL-3.0 | https://github.com/upr-fvx/universal-pokemon-randomizer-fvx/tree/vFVX1.6.4 |
| Java Runtime (incluido en UPR FVX) | 25.0.2 | GPL-2.0 con Classpath Exception | https://openjdk.org |
| Python (paquete embebible) | 3.12.10 | PSF License | https://www.python.org |
| PySide6 / Shiboken6 (Qt for Python) | 6.12.1 | LGPL-3.0 | https://code.qt.io/cgit/pyside/pyside-setup.git |
| Runtime de Microsoft Visual C++ 2015-2022 (junto a Azahar) | 14.51 | Microsoft, redistribuible | https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist |
| PKHeX | 26.12.02 | GPL-3.0 | https://github.com/kwsch/PKHeX/tree/26.12.02 |
| PKHeX.Core (dentro de PokeBridge, compilado del commit `95a9d43`) | 26.12.02 | GPL-3.0 | https://github.com/kwsch/PKHeX/tree/95a9d43 |
| iroh y sus bibliotecas (dentro de `pokedex/puente/pokepuente.exe`; lista y licencias en `LICENSES/pokepuente-dependencias.txt`) | 1.7.0 | MIT o Apache-2.0 | https://github.com/n0-computer/iroh/tree/v1.7.0 |
| .NET Runtime + Windows Desktop Runtime | 10.0.16 | MIT | https://github.com/dotnet/runtime/tree/v10.0.16 |
| Tipografía Archivo (en `pokedex/assets/fonts`, renombrada «Archivo PL» y recortada a los caracteres que se usan) | 2020 | SIL OFL 1.1 (`OFL-Archivo.txt`) | https://github.com/Omnibus-Type/Archivo |

En la versión portable, los textos de las licencias GPL y del runtime de Visual C++ están en
`emuladores/LICENCIAS/`; mGBA, el Java runtime, .NET y Python traen los suyos en sus carpetas.
PySide6 y Shiboken6 se usan con la LGPL-3.0 (`LICENSES/LGPL-3.0.txt`, que amplía la GPL-3.0 de
`LICENSE`); puedes cambiarlos por otra versión en `python/Lib/site-packages/`.

`PokeBridge` (`tools/pokebridge/`) es código de este proyecto que usa PKHeX.Core; se
distribuye bajo GPL-3.0-or-later. `PokePuente` (`tools/pokepuente/`) también es de este proyecto, usa iroh y
se distribuye bajo GPL-3.0-only. Este proyecto no está afiliado a iroh ni a n0.

Las portadas de `pokedex/assets/covers/` vienen de
[libretro-thumbnails](https://github.com/libretro-thumbnails) (© Nintendo / The Pokémon Company)
y no entran en la licencia de este proyecto. Las de los juegos de Switch no van en el repositorio: el launcher las descarga
en tu PC de la web de Nintendo y las guarda en `data/covers/switch/` (© Nintendo / The Pokémon Company).

La Ruleta y el panel de locke descargan en tu PC, la primera vez, imágenes de Pokémon del repositorio
público de [PokeAPI](https://github.com/PokeAPI/sprites) (© Nintendo / Creatures / GAME FREAK).
Se guardan en `data/sprites/` y no se incluyen en este repositorio.

Pokémon y los nombres de los juegos son marcas de Nintendo, Creatures Inc. y GAME FREAK inc.
Este proyecto no está afiliado a ellos y no distribuye juegos ni claves.

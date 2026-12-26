# PokeBridge

Programa de consola que usa **PKHeX.Core** para que PokeLauncher lea partidas y aplique los
resultados de la ruleta (objetos, Pokémon y huevos a la caja, IVs/EVs, habilidad, naturaleza
y castigos). PokeLauncher lo llama así:

```
dotnet PokeBridge.dll load  <partida>          # información + catálogo del juego (JSON)
dotnet PokeBridge.dll apply <partida> @acción.json
dotnet PokeBridge.dll team  @equipo.json       # equipo en formato Showdown (solo lee)
```

La copia de seguridad la hace PokeLauncher antes de cada `apply`.

## Compilar

Necesita el SDK de .NET 10 y el código de PKHeX (la versión portable usa PKHeX 26.12.02,
commit `95a9d43`):

```
git clone https://github.com/kwsch/PKHeX
dotnet build tools/pokebridge -c Release -p:PKHeXCore=<ruta>/PKHeX/PKHeX.Core/PKHeX.Core.csproj
```

Sin el código de PKHeX, sirve también el `PKHeX.Core.dll` de la versión portable:
`-p:PKHeXCore=<ruta>/emuladores/PokeBridge/PKHeX.Core.dll`.

Copia `PokeBridge.dll`, `PokeBridge.runtimeconfig.json`, `PokeBridge.deps.json` y
`PKHeX.Core.dll` de `bin/Release/net10.0/` a `emuladores/PokeBridge/`.

Licencia: GPL-3.0-or-later (como PKHeX.Core).

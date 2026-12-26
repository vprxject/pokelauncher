"""Catálogo de juegos principales de Pokémon (Gen 1 a 9).

Cada entrada sabe:
- en qué plataforma salió y a qué generación pertenece,
- cómo reconocerla: por la cabecera de la ROM (GB/GBA/NDS), por el Title ID
  (3DS/Switch) o por palabras en el nombre del archivo (español o inglés),
- qué colores usar para generar su portada.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Plataformas -------------------------------------------------------------

PLATFORMS: dict[str, dict] = {
    "gb":     {"name": "Game Boy",          "short": "GB",     "emulator": "gameboy"},
    "gbc":    {"name": "Game Boy Color",    "short": "GBC",    "emulator": "gameboy"},
    "gba":    {"name": "Game Boy Advance",  "short": "GBA",    "emulator": "gameboy"},
    "nds":    {"name": "Nintendo DS",       "short": "DS",     "emulator": "nds"},
    "3ds":    {"name": "Nintendo 3DS",      "short": "3DS",    "emulator": "3ds"},
    "switch": {"name": "Nintendo Switch",   "short": "Switch", "emulator": "switch"},
}

EXTENSIONS: dict[str, str] = {
    ".gb": "gb",
    ".gbc": "gbc",
    ".gba": "gba",
    ".nds": "nds",
    ".3ds": "3ds",
    ".cci": "3ds",
    ".cxi": "3ds",
    ".3dsx": "3ds",
    ".nsp": "switch",
    ".xci": "switch",
    ".pkmod": "switch",      # versión randomizada de Espada/Escudo (mod de Ryujinx)
}

ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX"]


@dataclass(frozen=True)
class CatalogEntry:
    key: str
    title: str                   # nombre en español
    short: str                   # texto grande de la portada
    platform: str
    gen: int
    order: int                   # orden de salida dentro de la generación
    colors: tuple[str, str]      # degradado de la portada
    aliases: tuple[str, ...]     # frases (sin tildes, minúsculas) del nombre de archivo
    header: tuple[str, ...] = field(default=())   # título GB o prefijo de código GBA/NDS
    title_ids: tuple[str, ...] = field(default=())  # 3DS/Switch (hex, mayúsculas)


def _e(key, title, short, platform, gen, order, colors, aliases, header=(), title_ids=()):
    return CatalogEntry(key, title, short, platform, gen, order, colors,
                        tuple(aliases), tuple(header), tuple(t.upper() for t in title_ids))


CATALOG: list[CatalogEntry] = [
    # --- Gen 1 ---
    _e("red", "Pokémon Edición Roja", "ROJA", "gb", 1, 1, ("#E53935", "#7F0000"),
       ["roja", "rojo", "red"], header=["POKEMON RED"]),
    _e("blue", "Pokémon Edición Azul", "AZUL", "gb", 1, 2, ("#1E63D6", "#0A2A6B"),
       ["azul", "blue"], header=["POKEMON BLUE"]),
    _e("yellow", "Pokémon Edición Amarilla", "AMARILLA", "gb", 1, 3, ("#FFD21F", "#C79100"),
       ["amarilla", "amarillo", "yellow"], header=["POKEMON YELLOW"]),
    # --- Gen 2 ---
    _e("gold", "Pokémon Edición Oro", "ORO", "gbc", 2, 1, ("#D9A520", "#6E4F00"),
       ["oro", "gold"], header=["POKEMON_GLD"]),
    _e("silver", "Pokémon Edición Plata", "PLATA", "gbc", 2, 2, ("#B8C2CC", "#5A6470"),
       ["plata", "silver"], header=["POKEMON_SLV"]),
    _e("crystal", "Pokémon Edición Cristal", "CRISTAL", "gbc", 2, 3, ("#4FC3F7", "#01579B"),
       ["cristal", "crystal"], header=["PM_CRYSTAL"]),
    # --- Gen 3 ---
    _e("ruby", "Pokémon Edición Rubí", "RUBÍ", "gba", 3, 1, ("#C2185B", "#5C0020"),
       ["rubi", "ruby"], header=["AXV"]),
    _e("sapphire", "Pokémon Edición Zafiro", "ZAFIRO", "gba", 3, 2, ("#1E40AF", "#0B1A4F"),
       ["zafiro", "sapphire"], header=["AXP"]),
    _e("firered", "Pokémon Edición Rojo Fuego", "ROJO FUEGO", "gba", 3, 3, ("#FF6D00", "#8C1C00"),
       ["rojo fuego", "fire red", "firered"], header=["BPR"]),
    _e("leafgreen", "Pokémon Edición Verde Hoja", "VERDE HOJA", "gba", 3, 4, ("#43A047", "#14501A"),
       ["verde hoja", "leaf green", "leafgreen"], header=["BPG"]),
    _e("emerald", "Pokémon Edición Esmeralda", "ESMERALDA", "gba", 3, 5, ("#0FA36B", "#04402A"),
       ["esmeralda", "emerald"], header=["BPE"]),
    # --- Gen 4 ---
    _e("diamond", "Pokémon Edición Diamante", "DIAMANTE", "nds", 4, 1, ("#64B5F6", "#1A3E7A"),
       ["diamante", "diamond"], header=["ADA"]),
    _e("pearl", "Pokémon Edición Perla", "PERLA", "nds", 4, 2, ("#F48FB1", "#8E2852"),
       ["perla", "pearl"], header=["APA"]),
    _e("platinum", "Pokémon Edición Platino", "PLATINO", "nds", 4, 3, ("#9E9E9E", "#37383C"),
       ["platino", "platinum"], header=["CPU"]),
    _e("heartgold", "Pokémon Edición Oro HeartGold", "HEARTGOLD", "nds", 4, 4, ("#E5B53A", "#7A4A00"),
       ["heartgold", "heart gold"], header=["IPK"]),
    _e("soulsilver", "Pokémon Edición Plata SoulSilver", "SOULSILVER", "nds", 4, 5, ("#B0BEC5", "#3A4A57"),
       ["soulsilver", "soul silver"], header=["IPG"]),
    # --- Gen 5 ---
    _e("black", "Pokémon Edición Negra", "NEGRA", "nds", 5, 1, ("#424242", "#0A0A0A"),
       ["negra", "negro", "black"], header=["IRB"]),
    _e("white", "Pokémon Edición Blanca", "BLANCA", "nds", 5, 2, ("#F5F5F5", "#A9A9A9"),
       ["blanca", "blanco", "white"], header=["IRA"]),
    _e("black2", "Pokémon Edición Negra 2", "NEGRA 2", "nds", 5, 3, ("#2E3B55", "#05080F"),
       ["negra 2", "negro 2", "black 2", "black2", "negra2"], header=["IRE"]),
    _e("white2", "Pokémon Edición Blanca 2", "BLANCA 2", "nds", 5, 4, ("#ECE3E3", "#9A8585"),
       ["blanca 2", "blanco 2", "white 2", "white2", "blanca2"], header=["IRD"]),
    # --- Gen 6 ---
    _e("x", "Pokémon X", "X", "3ds", 6, 1, ("#1976D2", "#0A2E5C"),
       ["x"], title_ids=["0004000000055D00"]),
    _e("y", "Pokémon Y", "Y", "3ds", 6, 2, ("#D32F2F", "#5E0A0A"),
       ["y"], title_ids=["0004000000055E00"]),
    _e("omegaruby", "Pokémon Rubí Omega", "RUBÍ OMEGA", "3ds", 6, 3, ("#B71C1C", "#3E0000"),
       ["rubi omega", "omega ruby", "omegaruby"], title_ids=["000400000011C400"]),
    _e("alphasapphire", "Pokémon Zafiro Alfa", "ZAFIRO ALFA", "3ds", 6, 4, ("#0D47A1", "#020F2E"),
       ["zafiro alfa", "alpha sapphire", "alphasapphire"], title_ids=["000400000011C500"]),
    # --- Gen 7 ---
    _e("sun", "Pokémon Sol", "SOL", "3ds", 7, 1, ("#FFA000", "#9A3B00"),
       ["sol", "sun"], title_ids=["0004000000164800"]),
    _e("moon", "Pokémon Luna", "LUNA", "3ds", 7, 2, ("#5C6BC0", "#1A1F5C"),
       ["luna", "moon"], title_ids=["0004000000175E00"]),
    _e("ultrasun", "Pokémon Ultrasol", "ULTRASOL", "3ds", 7, 3, ("#FF7043", "#7A1E00"),
       ["ultrasol", "ultra sol", "ultra sun", "ultrasun"], title_ids=["00040000001B5000"]),
    _e("ultramoon", "Pokémon Ultraluna", "ULTRALUNA", "3ds", 7, 4, ("#7E57C2", "#250F55"),
       ["ultraluna", "ultra luna", "ultra moon", "ultramoon"], title_ids=["00040000001B5100"]),
    _e("letsgopikachu", "Pokémon Let's Go, Pikachu!", "LET'S GO PIKACHU", "switch", 7, 5,
       ("#FFD54F", "#C77800"), ["lets go pikachu", "let s go pikachu", "letsgo pikachu"],
       title_ids=["010003F003A34000"]),
    _e("letsgoeevee", "Pokémon Let's Go, Eevee!", "LET'S GO EEVEE", "switch", 7, 6,
       ("#C49A6C", "#5D3A1A"), ["lets go eevee", "let s go eevee", "letsgo eevee"],
       title_ids=["0100187003A36000"]),
    # --- Gen 8 ---
    _e("sword", "Pokémon Espada", "ESPADA", "switch", 8, 1, ("#1E88E5", "#0B2F5E"),
       ["espada", "sword"], title_ids=["0100ABF008968000"]),
    _e("shield", "Pokémon Escudo", "ESCUDO", "switch", 8, 2, ("#D81B60", "#5A0026"),
       ["escudo", "shield"], title_ids=["01008DB008C2C000"]),
    _e("brilliantdiamond", "Pokémon Diamante Brillante", "DIAMANTE BRILLANTE", "switch", 8, 3,
       ("#5C8DF6", "#1B2E73"), ["diamante brillante", "brilliant diamond"],
       title_ids=["0100000011D90000"]),
    _e("shiningpearl", "Pokémon Perla Reluciente", "PERLA RELUCIENTE", "switch", 8, 4,
       ("#F06292", "#7A1F48"), ["perla reluciente", "shining pearl"],
       title_ids=["010018E011D92000"]),
    _e("legendsarceus", "Leyendas Pokémon: Arceus", "LEYENDAS ARCEUS", "switch", 8, 5,
       ("#8D7B4F", "#2E2717"), ["leyendas pokemon arceus", "leyendas arceus", "legends arceus", "arceus"],
       title_ids=["01001F5010DFA000"]),
    # --- Gen 9 ---
    _e("scarlet", "Pokémon Escarlata", "ESCARLATA", "switch", 9, 1, ("#E53935", "#6A0E0E"),
       ["escarlata", "scarlet"], title_ids=["0100A3D008C5C000"]),
    _e("violet", "Pokémon Púrpura", "PÚRPURA", "switch", 9, 2, ("#8E24AA", "#2E0640"),
       ["purpura", "violet"], title_ids=["01008F6008C5E000"]),
]

BY_KEY: dict[str, CatalogEntry] = {e.key: e for e in CATALOG}

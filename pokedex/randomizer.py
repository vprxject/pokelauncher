"""Integración con el Universal Pokémon Randomizer FVX.

- OPTION_GROUPS describe las opciones que enseña la pestaña Randomizar. Cada opción
  apunta a un setter de la clase Settings del randomizer (sin el "set").
- El puente Java (pokedex/java/PokedexRando.class) aplica esas opciones por reflexión,
  genera la cadena de ajustes y llama al modo CLI del randomizer.
- Las ROMs randomizadas se guardan en una carpeta propia, cada una con un .rando.json
  al lado (juego original, semilla, opciones, cadena de ajustes, fecha).
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import swsh
from .config import APP_DIR, DATA_DIR, Config, expand
from .romscan import Game

JAVA_DIR = Path(__file__).resolve().parent / "java"
SUPPORTED_PLATFORMS = {"gb", "gbc", "gba", "nds", "3ds"}   # Gen 1–7 (Switch no)
SIDE_SUFFIX = ".rando.json"


# --- catálogo de opciones ----------------------------------------------------

@dataclass
class Opt:
    key: str                     # setter de Settings sin "set"
    label: str
    kind: str = "bool"           # bool | choice | int | tweak
    choices: list[tuple[str, str]] = field(default_factory=list)   # (valor, etiqueta)
    default: object = False
    min: int = 0
    max: int = 100
    suffix: str = ""
    tip: str = ""
    enabled_by: str | None = None   # clave de otra opción que la activa
    gens: tuple[int, ...] = ()      # vacío = todas


UNCH = ("UNCHANGED", "Sin cambios")

OPTION_GROUPS: list[tuple[str, list[Opt]]] = [
    ("Iniciales", [
        Opt("StartersMod", "Pokémon iniciales", "choice", [
            UNCH, ("COMPLETELY_RANDOM", "Totalmente aleatorios"),
            ("RANDOM_WITH_TWO_EVOLUTIONS", "Aleatorios con 2 evoluciones"),
            ("RANDOM_BASIC", "Aleatorios (forma básica)")], "UNCHANGED"),
        Opt("StartersTypeMod", "Tipos de los iniciales", "choice", [
            ("NONE", "Cualquiera"), ("FIRE_WATER_GRASS", "Fuego / Agua / Planta"),
            ("TRIANGLE", "Triángulo de tipos (cualquiera)"), ("UNIQUE", "Tres tipos distintos")],
            "NONE", enabled_by="StartersMod"),
        Opt("StartersNoLegendaries", "Sin legendarios", enabled_by="StartersMod"),
        Opt("StartersNoDualTypes", "Sin doble tipo", enabled_by="StartersMod"),
        Opt("RandomizeStartersHeldItems", "Objeto equipado aleatorio"),
    ]),
    ("Salvajes", [
        Opt("RandomizeWildPokemon", "Randomizar Pokémon salvajes"),
        Opt("WildPokemonZoneMod", "Cómo se reparten", "choice", [
            ("NONE", "Cada encuentro, uno distinto"),
            ("ENCOUNTER_SET", "Por grupo de encuentros"),
            ("MAP", "Por mapa"),
            ("NAMED_LOCATION", "Por ruta / lugar"),
            ("GAME", "Sustitución global (cada especie → otra)")],
            "GAME", enabled_by="RandomizeWildPokemon"),
        Opt("WildPokemonTypeMod", "Temática de tipo", "choice", [
            ("NONE", "Sin temática"), ("RANDOM_THEMES", "Tipo aleatorio por zona"),
            ("KEEP_PRIMARY", "Mantener el tipo principal de la zona")],
            "NONE", enabled_by="RandomizeWildPokemon"),
        Opt("WildPokemonEvolutionMod", "Etapa evolutiva", "choice", [
            ("NONE", "Cualquiera"), ("BASIC_ONLY", "Solo formas básicas"),
            ("KEEP_STAGE", "Mantener la etapa del original")],
            "NONE", enabled_by="RandomizeWildPokemon"),
        Opt("SimilarStrengthEncounters", "Fuerza parecida al original", enabled_by="RandomizeWildPokemon"),
        Opt("CatchEmAllEncounters", "Hazte con todos (que aparezcan todas las especies)",
            enabled_by="RandomizeWildPokemon"),
        Opt("BlockWildLegendaries", "Sin legendarios salvajes", default=True,
            enabled_by="RandomizeWildPokemon"),
        Opt("SwitchRaids", "Incursiones Dinamax aleatorias", gens=(8,),
            tip="Usa también «fuerza parecida» y «sin legendarios»"),
        Opt("UseMinimumCatchRate", "Más fáciles de capturar"),
        Opt("RandomizeWildPokemonHeldItems", "Objetos equipados aleatorios"),
        Opt("WildLevelModifier", "Modificar niveles", "int", default=0, min=-50, max=100,
            suffix=" %", tip="0 = niveles originales"),
    ]),
    ("Entrenadores", [
        Opt("TrainersMod", "Equipos de los entrenadores", "choice", [
            UNCH, ("RANDOM", "Aleatorios"),
            ("DISTRIBUTED", "Aleatorios y repartidos"),
            ("MAINPLAYTHROUGH", "Repartidos en la historia principal"),
            ("TYPE_THEMED", "Cada entrenador con un tipo"),
            ("TYPE_THEMED_ELITE4_GYMS", "Tipo solo para Gimnasios y Alto Mando"),
            ("KEEP_THEMED", "Respetar la temática original"),
            ("KEEP_THEME_OR_PRIMARY", "Respetar temática o tipo principal")], "UNCHANGED"),
        Opt("TrainersUsePokemonOfSimilarStrength", "Fuerza parecida al original", enabled_by="TrainersMod"),
        Opt("RivalCarriesStarterThroughout", "El rival conserva su inicial", enabled_by="TrainersMod"),
        Opt("TrainersBlockLegendaries", "Sin legendarios", enabled_by="TrainersMod"),
        Opt("TrainersAvoidDuplicates", "Evitar Pokémon repetidos en un equipo", enabled_by="TrainersMod"),
        Opt("TrainersEvolveTheirPokemon", "Evolucionan a sus Pokémon según el nivel"),
        Opt("RandomizeTrainerNames", "Nombres de entrenador aleatorios"),
        Opt("BetterBossTrainerMovesets", "Mejores movimientos para los jefes"),
        Opt("RandomizeHeldItemsForBossTrainerPokemon", "Objetos equipados para los jefes"),
        Opt("AdditionalBossTrainerPokemon", "Pokémon extra para los jefes", "int", default=0, min=0, max=5),
        Opt("TrainersLevelModifier", "Modificar niveles", "int", default=0, min=-50, max=100,
            suffix=" %", tip="0 = niveles originales"),
    ]),
    ("Pokémon", [
        Opt("SpeciesTypesMod", "Tipos", "choice", [
            UNCH, ("RANDOM_FOLLOW_EVOLUTIONS", "Aleatorios (respetando evoluciones)"),
            ("COMPLETELY_RANDOM", "Totalmente aleatorios")], "UNCHANGED"),
        Opt("BaseStatisticsMod", "Estadísticas base", "choice", [
            UNCH, ("SHUFFLE", "Mezclar las de cada Pokémon"), ("RANDOM", "Aleatorias (mismo total)")],
            "UNCHANGED"),
        Opt("BaseStatsFollowEvolutions", "Las evoluciones heredan el reparto", enabled_by="BaseStatisticsMod"),
        Opt("AbilitiesMod", "Habilidades", "choice", [UNCH, ("RANDOMIZE", "Aleatorias")], "UNCHANGED"),
        Opt("BanBadAbilities", "Prohibir habilidades inútiles", enabled_by="AbilitiesMod"),
        Opt("BanNegativeAbilities", "Prohibir habilidades perjudiciales", enabled_by="AbilitiesMod"),
        Opt("AllowWonderGuard", "Permitir Superguarda", default=True, enabled_by="AbilitiesMod"),
        Opt("AbilitiesFollowEvolutions", "Las evoluciones heredan la habilidad", enabled_by="AbilitiesMod"),
        Opt("EvolutionsMod", "Evoluciones", "choice", [
            UNCH, ("RANDOM", "Aleatorias"), ("RANDOM_EVERY_LEVEL", "Evoluciona a otro en cada nivel")],
            "UNCHANGED"),
        Opt("EvosSimilarStrength", "Evolucionan a algo de fuerza parecida", enabled_by="EvolutionsMod"),
        Opt("EvosSameTyping", "Comparten algún tipo", enabled_by="EvolutionsMod"),
        Opt("ChangeImpossibleEvolutions", "Quitar evoluciones por intercambio",
            tip="Las evoluciones por intercambio pasan a nivel u objeto"),
        Opt("MakeEvolutionsEasier", "Evoluciones más fáciles"),
    ]),
    ("Movimientos", [
        Opt("MovesetsMod", "Movimientos que aprenden", "choice", [
            UNCH, ("RANDOM_PREFER_SAME_TYPE", "Aleatorios (preferir su tipo)"),
            ("COMPLETELY_RANDOM", "Totalmente aleatorios"), ("METRONOME_ONLY", "Solo Metrónomo")],
            "UNCHANGED"),
        Opt("StartWithGuaranteedMoves", "Empezar con 4 movimientos", enabled_by="MovesetsMod"),
        Opt("BlockBrokenMovesetMoves", "Evitar movimientos rotos", enabled_by="MovesetsMod"),
        Opt("RandomizeMovePowers", "Potencia de los movimientos aleatoria"),
        Opt("RandomizeMoveAccuracies", "Precisión aleatoria"),
        Opt("RandomizeMoveTypes", "Tipo de los movimientos aleatorio"),
        Opt("RandomizeMovePPs", "PP aleatorios"),
        Opt("TmsMod", "Contenido de las MT", "choice", [UNCH, ("RANDOM", "Aleatorio")], "UNCHANGED"),
        Opt("KeepFieldMoveTMs", "Mantener las MT de campo", enabled_by="TmsMod"),
        Opt("TmsHmsCompatibilityMod", "Quién aprende cada MT/MO", "choice", [
            UNCH, ("RANDOM_PREFER_TYPE", "Aleatorio (preferir su tipo)"),
            ("COMPLETELY_RANDOM", "Totalmente aleatorio"), ("FULL", "Todos aprenden todas")],
            "UNCHANGED"),
        Opt("MoveTutorMovesMod", "Tutores de movimientos", "choice", [UNCH, ("RANDOM", "Aleatorios")],
            "UNCHANGED", gens=(2, 3, 4, 5, 6, 7)),
    ]),
    ("Objetos", [
        Opt("FieldItemsMod", "Objetos del suelo", "choice", [
            UNCH, ("SHUFFLE", "Mezclados"), ("RANDOM", "Aleatorios"),
            ("RANDOM_EVEN", "Aleatorios (equilibrados)")], "UNCHANGED"),
        Opt("BanBadRandomFieldItems", "Sin objetos inútiles", enabled_by="FieldItemsMod"),
        Opt("ShopItemsMod", "Tiendas", "choice", [
            UNCH, ("SHUFFLE", "Mezcladas"), ("RANDOM", "Aleatorias")], "UNCHANGED", gens=(3, 4, 5, 6, 7)),
        Opt("GuaranteeEvolutionItems", "Siempre se venden objetos evolutivos", enabled_by="ShopItemsMod"),
        Opt("BalanceShopPrices", "Precios equilibrados"),
        Opt("AddCheapRareCandiesToShops", "Caramelos raros baratos en las tiendas"),
        Opt("PickupItemsMod", "Objetos de Recogida", "choice", [UNCH, ("RANDOM", "Aleatorios")],
            "UNCHANGED", gens=(3, 4, 5, 6, 7)),
        Opt("InGameTradesMod", "Intercambios del juego", "choice", [
            UNCH, ("RANDOMIZE_GIVEN", "Cambiar el que te dan"),
            ("RANDOMIZE_GIVEN_AND_REQUESTED", "Cambiar el que te dan y el que piden")], "UNCHANGED"),
    ]),
    ("Otros", [
        Opt("StaticPokemonMod", "Pokémon estáticos y legendarios", "choice", [
            UNCH, ("RANDOM_MATCHING", "Aleatorios (legendario por legendario)"),
            ("COMPLETELY_RANDOM", "Totalmente aleatorios"),
            ("SIMILAR_STRENGTH", "Fuerza parecida")], "UNCHANGED"),
        Opt("TypeEffectivenessMod", "Tabla de tipos", "choice", [
            UNCH, ("RANDOM", "Aleatoria"), ("RANDOM_BALANCED", "Aleatoria equilibrada"),
            ("KEEP_IDENTITIES", "Aleatoria manteniendo la esencia de cada tipo"),
            ("INVERSE", "Inversa")], "UNCHANGED"),
        Opt("PokemonPalettesMod", "Colores de los Pokémon", "choice", [
            UNCH, ("RANDOM", "Aleatorios")], "UNCHANGED"),
        Opt("RandomizeIntroMon", "Pokémon de la introducción aleatorio"),
    ]),
    ("Extras", [
        # Bits de MiscTweak (se suman en CurrentMiscTweaks). Si un juego no admite uno, se ignora.
        Opt("FASTEST_TEXT", "Texto lo más rápido posible", "tweak", default=1 << 3),
        Opt("RUNNING_SHOES_INDOORS", "Correr también en interiores", "tweak", default=1 << 4),
        Opt("RUN_WITHOUT_RUNNING_SHOES", "Correr sin las Deportivas", "tweak", default=1 << 18),
        Opt("NATIONAL_DEX_AT_START", "Pokédex Nacional desde el principio", "tweak", default=1 << 7),
        Opt("FAST_EGG_HATCHING", "Los huevos eclosionan rápido", "tweak", default=1 << 8),
        Opt("FASTER_HP_AND_EXP_BARS", "Barras de PS y EXP más rápidas", "tweak", default=1 << 19),
        Opt("REUSABLE_TMS", "MT reutilizables", "tweak", default=1 << 23),
        Opt("FORGETTABLE_HMS", "Se pueden olvidar las MO", "tweak", default=1 << 24),
        Opt("BW_EXP_PATCH", "Experiencia escalada (como en Negro/Blanco)", "tweak", default=1),
        Opt("FIX_CRIT_RATE", "Corregir la tasa de críticos (Gen 1)", "tweak", default=1 << 2),
        Opt("BAN_LUCKY_EGG", "Prohibir el Huevo Suerte", "tweak", default=1 << 12),
        Opt("DISABLE_LOW_HP_MUSIC", "Quitar la música de PS bajos", "tweak", default=1 << 22),
    ]),
]

ALL_OPTS: dict[str, Opt] = {o.key: o for _, opts in OPTION_GROUPS for o in opts}


def default_values() -> dict:
    return {o.key: (False if o.kind == "tweak" else o.default) for o in ALL_OPTS.values()}


PRESETS: dict[str, dict] = {
    "Suave": {
        "StartersMod": "COMPLETELY_RANDOM", "StartersNoLegendaries": True,
        "RandomizeWildPokemon": True, "WildPokemonZoneMod": "NAMED_LOCATION",
        "SimilarStrengthEncounters": True, "BlockWildLegendaries": True,
        "FieldItemsMod": "RANDOM_EVEN", "BanBadRandomFieldItems": True,
        "FASTEST_TEXT": True, "RUNNING_SHOES_INDOORS": True,
    },
    "Nuzlocke": {
        "StartersMod": "RANDOM_WITH_TWO_EVOLUTIONS", "StartersNoLegendaries": True,
        "StartersTypeMod": "UNIQUE",
        "RandomizeWildPokemon": True, "WildPokemonZoneMod": "NAMED_LOCATION",
        "SimilarStrengthEncounters": True, "CatchEmAllEncounters": True, "BlockWildLegendaries": True,
        "UseMinimumCatchRate": True,
        "TrainersMod": "RANDOM", "TrainersUsePokemonOfSimilarStrength": True,
        "RivalCarriesStarterThroughout": True, "TrainersBlockLegendaries": True,
        "TrainersEvolveTheirPokemon": True, "BetterBossTrainerMovesets": True,
        "TrainersLevelModifier": 10,
        "ChangeImpossibleEvolutions": True,
        "StaticPokemonMod": "RANDOM_MATCHING",
        "FieldItemsMod": "RANDOM_EVEN", "BanBadRandomFieldItems": True,
        "FASTEST_TEXT": True, "RUNNING_SHOES_INDOORS": True, "FASTER_HP_AND_EXP_BARS": True,
        "BAN_LUCKY_EGG": True, "REUSABLE_TMS": True,
    },
    "Caos total": {
        "StartersMod": "COMPLETELY_RANDOM",
        "RandomizeWildPokemon": True, "WildPokemonZoneMod": "NONE", "BlockWildLegendaries": False,
        "TrainersMod": "RANDOM", "SpeciesTypesMod": "COMPLETELY_RANDOM",
        "BaseStatisticsMod": "RANDOM", "AbilitiesMod": "RANDOMIZE", "BanBadAbilities": True,
        "EvolutionsMod": "RANDOM", "ChangeImpossibleEvolutions": True,
        "MovesetsMod": "COMPLETELY_RANDOM", "StartWithGuaranteedMoves": True,
        "RandomizeMovePowers": True, "RandomizeMoveTypes": True,
        "TmsMod": "RANDOM", "TmsHmsCompatibilityMod": "COMPLETELY_RANDOM",
        "FieldItemsMod": "RANDOM", "ShopItemsMod": "RANDOM",
        "StaticPokemonMod": "COMPLETELY_RANDOM", "InGameTradesMod": "RANDOMIZE_GIVEN_AND_REQUESTED",
        "TypeEffectivenessMod": "RANDOM_BALANCED", "PokemonPalettesMod": "RANDOM",
        "FASTEST_TEXT": True, "RUNNING_SHOES_INDOORS": True,
    },
}


def preset_values(name: str, config: Config) -> dict:
    values = default_values()
    values.update(PRESETS.get(name) or config.data.get("rando_presets", {}).get(name, {}))
    return values


def is_swsh(game: Game | None) -> bool:
    return bool(game) and game.platform == "switch" and (game.title_id or "").upper() in swsh.TITLE_IDS


def can_randomize(game: Game) -> bool:
    return game.platform in SUPPORTED_PLATFORMS or is_swsh(game)


def exists_in(opt: Opt, game: Game | None) -> bool:
    """¿Vale esa opción para ese juego?"""
    if not game:
        return True
    if is_swsh(game):
        return opt.key in swsh.SUPPORTED
    return not opt.gens or game.gen in opt.gens


def is_active(opt: Opt, values: dict) -> bool:
    """Una opción dependiente solo cuenta si la que la activa no está en su valor neutro."""
    if not opt.enabled_by:
        return True
    parent = ALL_OPTS[opt.enabled_by]
    v = values.get(parent.key, parent.default)
    if parent.kind == "bool":
        return bool(v)
    return v not in ("UNCHANGED", "NONE")


def to_pairs(values: dict) -> list[str]:
    """Convierte los valores de la UI en Clave=valor para el puente Java."""
    pairs, tweaks = [], 0
    for key, opt in ALL_OPTS.items():
        if opt.gens == (8,):             # solo Espada/Escudo: el randomizer de Java no lo conoce
            continue
        v = values.get(key, opt.default)
        if opt.kind == "tweak":
            if v:
                tweaks |= int(opt.default)
            continue
        if opt.kind == "int":
            if key == "WildLevelModifier":
                pairs.append(f"WildLevelsModified={'true' if int(v) else 'false'}")
            elif key == "TrainersLevelModifier":
                pairs.append(f"TrainersLevelModified={'true' if int(v) else 'false'}")
            pairs.append(f"{key}={int(v)}")
        elif opt.kind == "bool":
            pairs.append(f"{key}={'true' if v else 'false'}")
        else:
            pairs.append(f"{key}={v}")
    pairs.append(f"CurrentMiscTweaks={tweaks}")
    return pairs


# --- herramientas ------------------------------------------------------------

def find_tools(config: Config) -> tuple[Path | None, Path | None, str]:
    """(java, jar, mensaje). Busca el Java que trae el randomizer y su .jar."""
    folder = expand(config.data.get("randomizer_dir", ""))
    if not folder or not folder.is_dir():
        return None, None, "No está configurada la carpeta del randomizer (Ajustes)."
    jars = sorted(folder.rglob("*.jar"), key=lambda p: ("fvx" not in p.name.lower(), len(str(p))))
    jar = next((j for j in jars if re.search(r"(upr|rando)", j.name, re.I)), jars[0] if jars else None)
    if not jar:
        return None, None, f"No encuentro el .jar del randomizer en {folder}."
    exe = "java.exe" if sys.platform == "win32" else "java"
    bundled = sorted(folder.rglob(f"bin/{exe}"), key=lambda p: len(str(p)))
    java = bundled[0] if bundled else None
    if not java:
        from shutil import which
        found = which("java")
        java = Path(found) if found else None
    if not java:
        return None, jar, "No encuentro Java (el randomizer FVX reciente lo trae incluido)."
    return java, jar, ""


def new_seed() -> int:
    return random.randint(1, 2**53)


def output_path(config: Config, game: Game, seed: int) -> Path:
    folder = random_dir(config)
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[<>:"/\\|?*]', "", game.title.replace("Pokémon ", "").replace("Edición ", "")).strip()
    ext = swsh.PACK_EXT if is_swsh(game) else ".cxi" if game.platform == "3ds" else game.rom_path.suffix.lower()
    if ext == ".gb":
        ext = ".gbc" if game.platform == "gbc" else ".gb"
    return folder / f"{stem} - Random {seed}{ext}"


def random_dir(config: Config) -> Path:
    d = config.data.get("random_dir") or str(APP_DIR / "data" / "randomizadas")
    return expand(d)


def build_command(config: Config, game: Game, out: Path, seed: int,
                  values: dict | None = None, settings_string: str = "") -> tuple[str, list[str], str]:
    """(programa, argumentos, carpeta de trabajo) para lanzar con QProcess."""
    java, jar, msg = find_tools(config)
    if msg and not java:
        raise RuntimeError(msg)
    cp = os.pathsep.join([str(jar), str(JAVA_DIR)])
    args = ["-Xmx4608M", "-cp", cp, "PokedexRando"]   # como el launcher del randomizer
    if settings_string:
        args += ["runstring", str(game.rom_path), str(out), str(seed), settings_string.strip()]
    else:
        args += ["run", str(game.rom_path), str(out), str(seed), *to_pairs(values or {})]
    return str(java), args, str(jar.parent)


def build_swsh_command(game: Game, out: Path, seed: int, values: dict) -> tuple[str, list[str], str]:
    from .switch import data_dir
    options = DATA_DIR / "tmp" / f"rando-{seed}.json"
    options.parent.mkdir(parents=True, exist_ok=True)
    used = {k: v for k, v in values.items() if k in swsh.SUPPORTED and is_active(ALL_OPTS[k], values)}
    used.setdefault("BlockWildLegendaries", bool(values.get("BlockWildLegendaries")))
    options.write_text(json.dumps(used), encoding="utf-8")
    cli = Path(__file__).with_name("swsh_cli.py")
    return sys.executable, [str(cli), str(data_dir(game.title_id)), game.title_id, str(out),
                            str(seed), str(options)], str(APP_DIR)


def write_sidecar(out: Path, game: Game, seed: int, preset: str, values: dict | None,
                  settings_string: str):
    data = {
        "base_title": game.title,
        "base_rom": str(game.rom_path),
        "platform": game.platform,
        "seed": seed,
        "preset": preset,
        "values": values or {},
        "settings_string": settings_string,
        "created": datetime.now().isoformat(timespec="seconds"),
    }
    Path(str(out) + SIDE_SUFFIX).write_text(json.dumps(data, indent=2, ensure_ascii=False),
                                            encoding="utf-8")


def read_sidecar(rom: Path) -> dict:
    p = Path(str(rom) + SIDE_SUFFIX)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

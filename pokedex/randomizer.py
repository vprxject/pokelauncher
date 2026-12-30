"""Integración con el Universal Pokémon Randomizer FVX.

- OPTION_GROUPS describe las opciones que enseña la pestaña Randomizar. Cada opción
  apunta a un setter de la clase Settings del randomizer (sin el "set").
- El puente Java (pokedex/java/PokedexRando.class) aplica esas opciones por reflexión,
  genera la cadena de ajustes y llama al modo CLI del randomizer.
- Las ROMs randomizadas se guardan en una carpeta propia, cada una con un .rando.json
  al lado (juego original, semilla, opciones, cadena de ajustes, fecha).
"""
from __future__ import annotations

import functools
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
    kind: str = "bool"           # bool | choice | int | tweak | species | gens
    choices: list[tuple[str, str]] = field(default_factory=list)   # (valor, etiqueta)
    default: object = False
    min: int = 0
    max: int = 100
    suffix: str = ""
    tip: str = ""
    enabled_by: str | None = None   # clave de otra opción que la activa
    enabled_value: str = ""         # ...y solo con ese valor (vacío = cualquiera que cambie algo)
    gens: tuple[int, ...] = ()      # vacío = todas
    needs: tuple[str, ...] = ()     # basta con que el juego admita una (rando_caps.json)


UNCH = ("UNCHANGED", "Sin cambios")
SCOPE = [("BOSS", "Solo a los bosses"), ("ALL", "A todos los entrenadores")]
BOSS_TIP = "Bosses: rivales, jefes de los equipos villanos, líderes, Alto Mando y Campeón"


def _by_gen(first: int) -> list[tuple[str, str]]:
    return [UNCH] + [(str(g), f"Como en la {g}.ª generación") for g in range(first, 10)]

OPTION_GROUPS: list[tuple[str, list[Opt]]] = [
    ("Iniciales", [
        Opt("StartersMod", "Pokémon iniciales", "choice", [
            UNCH, ("COMPLETELY_RANDOM", "Totalmente aleatorios"),
            ("RANDOM_WITH_TWO_EVOLUTIONS", "Aleatorios con 2 evoluciones"),
            ("RANDOM_BASIC", "Aleatorios (forma básica)"),
            ("CUSTOM", "Los que yo elija")], "UNCHANGED"),
        Opt("Starter1", "Primer inicial", "species", default=0, enabled_by="StartersMod",
            enabled_value="CUSTOM"),
        Opt("Starter2", "Segundo inicial", "species", default=0, enabled_by="StartersMod",
            enabled_value="CUSTOM"),
        Opt("Starter3", "Tercer inicial", "species", default=0, enabled_by="StartersMod",
            enabled_value="CUSTOM"),
        Opt("StartersTypeMod", "Tipos de los iniciales", "choice", [
            ("NONE", "Cualquiera"), ("FIRE_WATER_GRASS", "Fuego / Agua / Planta"),
            ("TRIANGLE", "Triángulo de tipos (cualquiera)"), ("UNIQUE", "Tres tipos distintos"),
            ("SINGLE_TYPE", "Los tres del mismo tipo")],
            "NONE", enabled_by="StartersMod"),
        Opt("StartersNoLegendaries", "Sin legendarios", enabled_by="StartersMod"),
        Opt("StartersNoDualTypes", "Sin doble tipo", enabled_by="StartersMod"),
        Opt("RandomizeStartersHeldItems", "Objeto equipado aleatorio",
            needs=("supportsStarterHeldItems",)),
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
        Opt("WildPokemonTypeMod", "Tipos de cada zona", "choice", [
            ("NONE", "Cualquier tipo"), ("RANDOM_THEMES", "Cada zona, un tipo al azar"),
            ("KEEP_PRIMARY", "Mantener el tipo principal de la zona")],
            "NONE", enabled_by="RandomizeWildPokemon"),
        Opt("WildPokemonEvolutionMod", "Etapa evolutiva", "choice", [
            ("NONE", "Cualquiera"), ("BASIC_ONLY", "Solo formas básicas"),
            ("KEEP_STAGE", "Mantener la etapa del original")],
            "NONE", enabled_by="RandomizeWildPokemon"),
        Opt("SimilarStrengthEncounters", "Fuerza parecida al original", enabled_by="RandomizeWildPokemon"),
        Opt("UseTimeBasedEncounters", "Distintos según la hora o la estación",
            enabled_by="RandomizeWildPokemon", needs=("hasTimeBasedEncounters",)),
        Opt("CatchEmAllEncounters", "Hazte con todos (que aparezcan todas las especies)",
            enabled_by="RandomizeWildPokemon"),
        Opt("BlockWildLegendaries", "Sin legendarios salvajes", default=True,
            enabled_by="RandomizeWildPokemon"),
        Opt("SwitchRaids", "Incursiones Dinamax aleatorias", gens=(8,),
            tip="Usa también «fuerza parecida» y «sin legendarios»"),
        Opt("UseMinimumCatchRate", "Más fáciles de capturar"),
        Opt("RandomizeWildPokemonHeldItems", "Objetos equipados aleatorios",
            gens=(2, 3, 4, 5, 6, 7)),
        Opt("WildLevelModifier", "Modificar niveles", "int", default=0, min=-50, max=100,
            suffix=" %", tip="0 = niveles originales"),
    ]),
    ("Entrenadores", [
        Opt("TrainersMod", "Equipos de los entrenadores", "choice", [
            UNCH, ("RANDOM", "Aleatorios"),
            ("DISTRIBUTED", "Aleatorios y repartidos"),
            ("MAINPLAYTHROUGH", "Repartidos en la historia principal"),
            ("TYPE_THEMED", "Cada entrenador, un tipo al azar"),
            ("TYPE_THEMED_ELITE4_GYMS", "Gimnasios y Liga, un tipo al azar"),
            ("KEEP_THEMED", "Los de un tipo lo conservan"),
            ("KEEP_THEME_OR_PRIMARY", "Mismos tipos que en el original")], "UNCHANGED"),
        Opt("TrainersUsePokemonOfSimilarStrength", "Fuerza parecida al original", enabled_by="TrainersMod"),
        Opt("RivalCarriesStarterThroughout", "El rival conserva su inicial", enabled_by="TrainersMod"),
        Opt("TrainersBlockLegendaries", "Sin legendarios", enabled_by="TrainersMod"),
        Opt("TrainersAvoidDuplicates", "Evitar Pokémon repetidos en un equipo", enabled_by="TrainersMod"),
        Opt("TrainersUseLocalPokemon", "Solo Pokémon que puedes encontrar tú", enabled_by="TrainersMod",
            tip="Los que salen salvajes y su familia. En Oro, Plata, HeartGold y SoulSilver no lo "
                "juntes con las opciones de tipos sin cambiar también los salvajes"),
        Opt("EliteFourUniquePokemonNumber", "Pokémon exclusivos del Alto Mando", "int",
            default=0, min=0, max=2, enabled_by="TrainersMod",
            tip="Cuántos Pokémon de cada miembro del Alto Mando y del Campeón no llevará ningún otro "
                "entrenador. Con 0, ninguno es exclusivo. No cuenta en las revanchas"),
        Opt("SwapTrainerMegaEvos", "Quien usa Megaevolución la conserva", enabled_by="TrainersMod",
            needs=("hasMegaEvolutions",), tip="Le toca otro Pokémon que también puede megaevolucionar"),
        Opt("TrainersEvolveTheirPokemon", "Evolucionan a sus Pokémon según el nivel"),
        Opt("RandomizeTrainerNames", "Nombres de entrenador aleatorios", needs=("canChangeTrainerText",)),
        Opt("BattleStyleMode", "Tipo de combate", "choice", [
            UNCH, ("DOUBLE_BATTLE", "Dobles"), ("TRIPLE_BATTLE", "Triples"),
            ("ROTATION_BATTLE", "Rotatorios"), ("RANDOM", "Al azar en cada combate")],
            "UNCHANGED", gens=(3, 4, 5, 6, 7, 8),
            tip="Lleva Pokémon de sobra: entrar con menos de los que pide el combate puede dar fallos "
                "o bloquear el juego. En Espada y Escudo, si solo te queda uno en pie, sale también uno "
                "debilitado: no ataca, pero le pueden pegar. El primer combate contra el rival no cambia"),
        Opt("BattleStyleScope", "En qué combates", "choice", [
            ("ALL", "En todos los combates"), ("BOSS", "Solo contra bosses")], "ALL",
            enabled_by="BattleStyleMode", tip=BOSS_TIP),
        Opt("AdditionalBossTrainerPokemon", "Pokémon extra en los equipos", "int", default=0, min=0,
            max=5, needs=("canAddPokemonToBossTrainers",)),
        Opt("RandomizeHeldItemsForBossTrainerPokemon", "Objetos equipados",
            needs=("canAddHeldItemsToBossTrainers",)),
        Opt("BetterBossTrainerMovesets", "Mejores movimientos",
            needs=("canGiveCustomMovesetsToBossTrainers",)),
        Opt("TrainerBuffScope", "A quién van los extra, los objetos y los movimientos", "choice", SCOPE,
            "BOSS", gens=(3, 4, 5, 6, 7, 8), tip=BOSS_TIP),
        Opt("TrainersLevelModifier", "Modificar niveles", "int", default=0, min=-50, max=100,
            suffix=" %", tip="0 = niveles originales"),
    ]),
    ("Pokémon", [
        Opt("LimitGens", "Solo Pokémon de estas generaciones", "gens", default=[],
            gens=(2, 3, 4, 5, 6, 7),
            tip="Sin marcar ninguna, salen todas. Afecta a lo que mezcles; lo que dejes sin cambios sigue "
                "igual. Quita las evoluciones que se salgan"),
        Opt("SpeciesTypesMod", "Tipos", "choice", [
            UNCH, ("RANDOM_FOLLOW_EVOLUTIONS", "Aleatorios (respetando evoluciones)"),
            ("COMPLETELY_RANDOM", "Totalmente aleatorios")], "UNCHANGED"),
        Opt("BaseStatisticsMod", "Estadísticas base", "choice", [
            UNCH, ("SHUFFLE", "Mezclar las de cada Pokémon"), ("RANDOM", "Aleatorias (mismo total)")],
            "UNCHANGED"),
        Opt("UpdateBaseStatsGen", "Estadísticas de juegos más nuevos", "choice", _by_gen(6), "UNCHANGED",
            gens=(1, 2, 3, 4, 5, 6, 7), tip="Los cambios oficiales que llegaron después de este juego"),
        Opt("BaseStatsFollowEvolutions", "Las evoluciones heredan el reparto", enabled_by="BaseStatisticsMod"),
        Opt("AbilitiesMod", "Habilidades", "choice", [UNCH, ("RANDOMIZE", "Aleatorias")], "UNCHANGED",
            gens=(3, 4, 5, 6, 7, 8)),
        Opt("BanBadAbilities", "Prohibir habilidades inútiles", enabled_by="AbilitiesMod", gens=(3, 4, 5, 6, 7, 8)),
        Opt("BanNegativeAbilities", "Prohibir habilidades perjudiciales", enabled_by="AbilitiesMod", gens=(3, 4, 5, 6, 7, 8)),
        Opt("AllowWonderGuard", "Permitir Superguarda", default=True, enabled_by="AbilitiesMod",
            gens=(3, 4, 5, 6, 7, 8)),
        Opt("AbilitiesFollowEvolutions", "Las evoluciones heredan la habilidad", enabled_by="AbilitiesMod", gens=(3, 4, 5, 6, 7, 8)),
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
        Opt("StartWithGuaranteedMoves", "Empezar con 4 movimientos", enabled_by="MovesetsMod",
            needs=("supportsFourStartingMoves",)),
        Opt("BlockBrokenMovesetMoves", "Evitar movimientos rotos", enabled_by="MovesetsMod"),
        Opt("UpdateMovesGen", "Movimientos de juegos más nuevos", "choice", _by_gen(2), "UNCHANGED",
            gens=(1, 2, 3, 4, 5, 6, 7),
            tip="Potencia, precisión, PP y tipo que tienen en esa generación"),
        Opt("RandomizeMoveCategory", "Físico o especial al azar", needs=("hasPhysicalSpecialSplit",)),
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
            "UNCHANGED", needs=("hasMoveTutors",)),
        Opt("MoveTutorsCompatibilityMod", "Quién aprende de los tutores", "choice", [
            UNCH, ("RANDOM_PREFER_TYPE", "Aleatorio (preferir su tipo)"),
            ("COMPLETELY_RANDOM", "Totalmente aleatorio"), ("FULL", "Todos aprenden todo")],
            "UNCHANGED", needs=("hasMoveTutors",)),
    ]),
    ("Objetos", [
        Opt("FieldItemsMod", "Objetos del suelo", "choice", [
            UNCH, ("SHUFFLE", "Mezclados"), ("RANDOM", "Aleatorios"),
            ("RANDOM_EVEN", "Aleatorios (equilibrados)")], "UNCHANGED"),
        Opt("BanBadRandomFieldItems", "Sin objetos inútiles", enabled_by="FieldItemsMod"),
        Opt("ShopItemsMod", "Tiendas", "choice", [
            UNCH, ("SHUFFLE", "Mezcladas"), ("RANDOM", "Aleatorias")], "UNCHANGED", needs=("hasShopSupport",)),
        Opt("GuaranteeEvolutionItems", "Siempre se venden objetos evolutivos", enabled_by="ShopItemsMod"),
        Opt("BalanceShopPrices", "Precios equilibrados", needs=("hasShopSupport",)),
        Opt("AddCheapRareCandiesToShops", "Caramelos raros baratos en las tiendas",
            needs=("canChangeShopSizes",)),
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
            ("SIMILAR_STRENGTH", "Fuerza parecida")], "UNCHANGED", needs=("canChangeStaticPokemon",)),
        Opt("TotemPokemonMod", "Pokémon dominantes", "choice", [
            UNCH, ("RANDOM", "Aleatorios"), ("SIMILAR_STRENGTH", "Fuerza parecida")], "UNCHANGED",
            needs=("hasTotemPokemon",)),
        Opt("AllyPokemonMod", "Aliados de los dominantes", "choice", [
            UNCH, ("RANDOM", "Aleatorios"), ("SIMILAR_STRENGTH", "Fuerza parecida")], "UNCHANGED",
            needs=("hasTotemPokemon",)),
        Opt("AuraMod", "Auras de los dominantes", "choice", [
            UNCH, ("RANDOM", "Aleatorias"), ("SAME_STRENGTH", "Aleatorias, igual de fuertes")],
            "UNCHANGED", needs=("hasTotemPokemon",)),
        Opt("TypeEffectivenessMod", "Tabla de tipos", "choice", [
            UNCH, ("RANDOM", "Aleatoria"), ("RANDOM_BALANCED", "Aleatoria equilibrada"),
            ("KEEP_IDENTITIES", "Aleatoria manteniendo la esencia de cada tipo"),
            ("INVERSE", "Inversa")], "UNCHANGED", needs=("hasTypeEffectivenessSupport",)),
        Opt("PokemonPalettesMod", "Colores de los Pokémon", "choice", [
            UNCH, ("RANDOM", "Aleatorios")], "UNCHANGED", needs=("hasPokemonPaletteSupport",)),
        Opt("RandomizeIntroMon", "Pokémon de la introducción aleatorio", needs=("canSetIntroPokemon",)),
    ]),
    ("Extras", [
        # Bits de MiscTweak (se suman en CurrentMiscTweaks)
        Opt("FORCE_CHALLENGE_MODE", "Modo Desafío desde el principio", "tweak", default=1 << 9,
            tip="No se puede volver a los modos Normal o Fácil"),
        Opt("SOS_BATTLES_FOR_ALL", "Cualquier salvaje puede pedir ayuda", "tweak", default=1 << 15),
        Opt("NO_EV_YIELDS", "Los rivales derrotados no dan puntos de esfuerzo (EV)", "tweak",
            default=1 << 25),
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
# Claves nuestras: no son setters de Settings, las traduce to_pairs
OURS = {"Starter1", "Starter2", "Starter3", "LimitGens", "BattleStyleMode", "BattleStyleScope",
        "TrainerBuffScope", "UpdateBaseStatsGen", "UpdateMovesGen"}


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


# --- qué admite cada juego -----------------------------------------------------
# Sale de UPR FVX (tools/rando_caps): por juego e idioma, porque la versión española no lo admite todo.
CAPS = json.loads(Path(__file__).with_name("rando_caps.json").read_text(encoding="utf-8"))


def _language(game: Game) -> str:
    return _cartridge_language(str(game.rom_path), game.platform)


@functools.lru_cache(maxsize=256)
def _cartridge_language(path: str, platform: str) -> str:
    """Letra de idioma del cartucho («S» = España), o "" si no se sabe."""
    pos = {"gbc": 0x142, "gba": 0xAF, "nds": 0x0F}.get(platform)
    if pos is None:
        return ""
    try:
        with open(path, "rb") as f:
            f.seek(pos)
            return f.read(1).decode("ascii", "ignore")
    except OSError:
        return ""


def caps(game: Game) -> dict | None:
    """{"tweaks": bits, "can": [...]} o None si no se sabe (y entonces no se esconde nada)."""
    info = CAPS.get(game.entry.key if game.entry else "")
    if not info:
        return None
    return {**info[""], **info.get(_language(game), {})}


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
    if opt.gens and game.gen not in opt.gens:
        return False
    if opt.key == "Starter3" and game.entry and game.entry.key == "yellow":
        return False                                # en Amarilla solo hay dos: el tuyo y el del rival
    known = caps(game)
    if not known:
        return True
    if opt.kind == "tweak":
        return bool(known["tweaks"] & int(opt.default))
    return not opt.needs or any(n in known["can"] for n in opt.needs)


def choice_ok(opt: Opt, value: str, game: Game | None) -> bool:
    """¿Vale ese valor de un desplegable para ese juego?"""
    if not game or value == opt.default:
        return True
    if is_swsh(game):
        return value not in swsh.NOT_SUPPORTED.get(opt.key, ())
    known = caps(game) or {"can": None}
    can = lambda name: known["can"] is None or name in known["can"]      # noqa: E731
    if opt.key == "BattleStyleMode":
        return value not in ("TRIPLE_BATTLE", "ROTATION_BATTLE") or game.gen in (5, 6)
    if opt.key in ("UpdateBaseStatsGen", "UpdateMovesGen"):
        return int(value) > (game.gen or 0)
    if opt.key == "StartersTypeMod" and value in ("FIRE_WATER_GRASS", "TRIANGLE"):
        return can("hasStarterTypeTriangleSupport")
    if opt.key == "EvolutionsMod" and value == "RANDOM_EVERY_LEVEL":
        return can("canGiveEverySpeciesOneEvolutionEach")
    if opt.key == "TrainersMod" and value == "MAINPLAYTHROUGH":
        return game.gen == 5
    return True


def usable_values(values: dict, game: Game | None) -> dict:
    """Las opciones que de verdad se aplican: lo que el juego no admite se queda sin cambios."""
    neutral = default_values()
    out = {}
    for key, opt in ALL_OPTS.items():
        v = values.get(key, neutral[key])
        if not exists_in(opt, game) or (opt.kind == "choice" and not choice_ok(opt, v, game)):
            v = neutral[key] if opt.kind != "bool" else False
        elif opt.kind == "gens":
            v = [g for g in v if not game or g <= (game.gen or 9)]
        elif opt.kind == "species" and game and v > max_species(game):
            v = 0
        out[key] = v
    for key in out:
        out[key] = _fits_every_level(key, out)
    if _intro_clash(out, game):
        out["RandomizeIntroMon"] = False
    return out


def _intro_clash(usable: dict, game: Game | None) -> bool:
    """En Rojo Fuego y Verde Hoja la introducción no admite los de la 3.ª: solo con ellos, se queda colgado."""
    return bool(game and game.entry) and game.entry.key in ("firered", "leafgreen") and usable["LimitGens"] == [3]


# Con «Evoluciona a otro en cada nivel» no hay formas básicas ni finales: el randomizador falla o se queda
# colgado con estas (su propia ventana también las quita). Opción: (valores que chocan o None = todos, el que queda)
EVERY_LEVEL = {
    "StartersMod": (("RANDOM_WITH_TWO_EVOLUTIONS", "RANDOM_BASIC"), "COMPLETELY_RANDOM"),
    "SpeciesTypesMod": (("RANDOM_FOLLOW_EVOLUTIONS",), "COMPLETELY_RANDOM"),
    "WildPokemonEvolutionMod": (None, "NONE"),
    "BaseStatsFollowEvolutions": (None, False), "AbilitiesFollowEvolutions": (None, False),
    "EvosSimilarStrength": (None, False), "ChangeImpossibleEvolutions": (None, False),
    "MakeEvolutionsEasier": (None, False), "TrainersEvolveTheirPokemon": (None, False),
    "RivalCarriesStarterThroughout": (None, False),
}


def _fits_every_level(key: str, values: dict):
    """El valor de esa opción, o el que queda si choca con «Evoluciona a otro en cada nivel»."""
    clash = EVERY_LEVEL.get(key)
    if clash and values.get("EvolutionsMod") == "RANDOM_EVERY_LEVEL" and (not clash[0] or values[key] in clash[0]):
        return clash[1]
    return values[key]


def clashes(key: str, values: dict, game: Game | None) -> str:
    """Por qué no se va a aplicar esa opción aunque la hayas elegido, o ""."""
    usable = usable_values(values, game)
    if key == "RandomizeIntroMon" and values[key] and _intro_clash(usable, game):
        return "No se aplica solo con Pokémon de la 3.ª: aquí tiene que ser de la 1.ª o la 2.ª"
    if _fits_every_level(key, {**values, "EvolutionsMod": usable["EvolutionsMod"]}) != values[key]:
        return "No se aplica con «Evoluciona a otro en cada nivel»"
    return ""


def problem(values: dict, game: Game | None) -> str:
    """Motivo por el que esas opciones no se pueden usar con ese juego, o ""."""
    if game and values.get("LimitGens") and exists_in(ALL_OPTS["LimitGens"], game) \
            and not usable_values(values, game)["LimitGens"]:
        return ("Las generaciones que has marcado son posteriores a este juego. Marca al menos una "
                f"de la 1.ª a la {game.gen}.ª, o ninguna para usar todas.")
    if values.get("StartersMod") == "CUSTOM":
        picked = [v for k in ("Starter1", "Starter2", "Starter3")
                  if (v := usable_values(values, game)[k])]
        if not picked:
            return "Elige al menos un inicial, o cambia «Pokémon iniciales» a otra opción."
        if len(set(picked)) != len(picked):
            return "Has elegido el mismo inicial dos veces. Cambia uno."
        # Con esas dos, el randomizador sortea los tres y tira los elegidos
        if len(picked) < 3 and usable_values(values, game)["StartersTypeMod"] in ("FIRE_WATER_GRASS", "TRIANGLE"):
            return ("«Tipos de los iniciales» en Fuego / Agua / Planta o en triángulo no se puede juntar con "
                    "iniciales elegidos por ti. Elige los tres o pon «Cualquiera».")
    return ""


# Si las opciones juntas no dejan ningún Pokémon, qué se quita y en qué orden, según la parte del
# randomizador que falla: (opción, valores que estorban o None = cualquiera, valor nuevo, qué se cuenta)
RELAX = {
    "StarterRandomizer": ("los iniciales", [
        ("StartersNoDualTypes", None, False, "«Sin doble tipo»"),
        ("StartersMod", ("RANDOM_WITH_TWO_EVOLUTIONS",), "RANDOM_BASIC", "que tengan 2 evoluciones"),
        ("StartersMod", ("RANDOM_BASIC",), "COMPLETELY_RANDOM", "que sean de forma básica"),
        ("StartersTypeMod", None, "NONE", "«Tipos de los iniciales»")]),
    "EvolutionRandomizer": ("las evoluciones", [
        ("EvosSameTyping", None, False, "«Comparten algún tipo»"),
        ("EvosSimilarStrength", None, False, "«Evolucionan a algo de fuerza parecida»")]),
    "TrainerPokemonRandomizer": ("los entrenadores", [
        ("TrainersUseLocalPokemon", None, False, "«Solo Pokémon que puedes encontrar tú»"),
        ("TrainersEvolveTheirPokemon", None, False, "«Evolucionan a sus Pokémon según el nivel»"),
        ("TrainersAvoidDuplicates", None, False, "«Evitar Pokémon repetidos en un equipo»"),
        ("EliteFourUniquePokemonNumber", None, 0, "«Pokémon exclusivos del Alto Mando»"),
        ("TrainersMod", ("TYPE_THEMED", "TYPE_THEMED_ELITE4_GYMS", "KEEP_THEMED", "KEEP_THEME_OR_PRIMARY"),
         "RANDOM", "los tipos de los equipos")]),
    "WildEncounterRandomizer": ("los salvajes", [
        ("WildPokemonTypeMod", None, "NONE", "«Tipos de cada zona»"),
        ("WildPokemonEvolutionMod", None, "NONE", "«Etapa evolutiva»"),
        ("WildPokemonZoneMod", None, "NONE", "«Cómo se reparten»")]),
}


NO_CANDIDATES = re.compile(r"RandomizationException|empty set|No allowed Species|contained no Species"
                           # sin ningún Pokémon de un tipo, el randomizador falla así al elegir iniciales
                           r"|NullPointerException[^\n]*\n\s*at com\.uprfvx\.random\.randomizers\.StarterRandomizer")


def relax(values: dict, game: Game, output: str) -> tuple[dict, str] | None:
    """(opciones con una condición menos, qué se ha quitado) para repetir, o None si no es por eso."""
    if not NO_CANDIDATES.search(output):
        return None      # otro fallo (memoria, disco…): quitar opciones no lo arregla
    part = next((c for c in re.findall(r"\bat com\.uprfvx\.random\.randomizers\.(\w+)", output)
                 if c in RELAX), None)
    if not part:
        return None
    where, steps = RELAX[part]
    now = usable_values({**default_values(), **values}, game)
    for key, when, new, what in steps:
        if now[key] != new and is_active(ALL_OPTS[key], now) and (when is None or now[key] in when):
            return {**values, key: new}, f"En {where} he quitado {what}."
    return None


# Número del último Pokémon que existe en los juegos de cada generación
MAX_SPECIES = {1: 151, 2: 251, 3: 386, 4: 493, 5: 649, 6: 721, 7: 807}


def max_species(game: Game | None) -> int:
    if game and game.entry and game.entry.key in ("sun", "moon"):
        return 802
    return MAX_SPECIES.get(game.gen if game else 0, 0)


def is_active(opt: Opt, values: dict) -> bool:
    """Una opción dependiente solo cuenta si la que la activa no está en su valor neutro."""
    if not opt.enabled_by:
        return True
    parent = ALL_OPTS[opt.enabled_by]
    v = values.get(parent.key, parent.default)
    if opt.enabled_value:
        return v == opt.enabled_value
    if parent.kind == "bool":
        return bool(v)
    return v not in ("UNCHANGED", "NONE")


def to_pairs(values: dict) -> list[str]:
    """Convierte los valores de la UI en Clave=valor para el puente Java."""
    pairs, tweaks = [], 0
    values = {**default_values(), **values}
    for key, opt in ALL_OPTS.items():
        if opt.gens == (8,) or key in OURS:   # el randomizer de Java no las conoce con ese nombre
            continue
        v = values[key] if is_active(opt, values) else opt.default
        if key == "UseTimeBasedEncounters" and not values["RandomizeWildPokemon"] and int(values["WildLevelModifier"]):
            v = True        # al cambiar solo los niveles: si no, copia una estación en todas y luego falla (5.ª)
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
    # Las que se traducen (las tres últimas las monta el puente Java, no son setters sencillos)
    if values["TrainerBuffScope"] == "ALL":
        who = ("Important", "Regular")
    else:
        who = ("Important",)
    for w in who:
        pairs.append(f"Better{w}TrainerMovesets={'true' if values['BetterBossTrainerMovesets'] else 'false'}")
        pairs.append(f"RandomizeHeldItemsFor{w}TrainerPokemon="
                     f"{'true' if values['RandomizeHeldItemsForBossTrainerPokemon'] else 'false'}")
        pairs.append(f"Additional{w}TrainerPokemon={int(values['AdditionalBossTrainerPokemon'])}")
    for key, what in (("UpdateBaseStatsGen", "UpdateBaseStats"), ("UpdateMovesGen", "UpdateMoves")):
        if values[key] != "UNCHANGED":
            pairs += [f"{what}=true", f"{what}ToGeneration={values[key]}"]
    if values["StartersMod"] == "CUSTOM":
        pairs.append("CustomStarters=" + ",".join(str(int(values[f"Starter{n}"])) for n in (1, 2, 3)))
    if values["LimitGens"]:
        pairs.append("LimitGens=" + ",".join(str(g) for g in values["LimitGens"]))
    if values["BattleStyleMode"] != "UNCHANGED":
        who = "Boss" if values["BattleStyleScope"] == "BOSS" else ""
        pairs.append(f"{who}BattleStyle={values['BattleStyleMode']}")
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
        args += ["run", str(game.rom_path), str(out), str(seed), *to_pairs(usable_values(values or {}, game))]
    return str(java), args, str(jar.parent)


def swsh_values(game: Game, values: dict) -> dict:
    """Las opciones que se le pasan al randomizer de Espada y Escudo."""
    values = {**values, **usable_values(values, game)}
    used = {k: v for k, v in values.items() if k in swsh.SUPPORTED and is_active(ALL_OPTS[k], values)}
    used.setdefault("BlockWildLegendaries", bool(values.get("BlockWildLegendaries")))
    return used


def build_swsh_command(game: Game, out: Path, seed: int, values: dict) -> tuple[str, list[str], str]:
    from .switch import data_dir
    options = DATA_DIR / "tmp" / f"rando-{seed}.json"
    options.parent.mkdir(parents=True, exist_ok=True)
    options.write_text(json.dumps(swsh_values(game, values)), encoding="utf-8")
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

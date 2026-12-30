"""Ver y editar las opciones de una ROM randomizada ya creada.

Al editar se crea aparte la ROM nueva, cambiando solo lo que toca (el puente de Java y swsh.py repiten antes la
primera randomización), se comparan las dos y, si se acepta, se cambia una por otra con el mismo nombre: por eso
conserva su partida, su panel y su locke. La de antes se queda al lado, como «….anterior», para poder volver.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path

from . import randomizer as rnd
from .config import DATA_DIR, Config
from .romscan import Game

PREVIOUS, INCOMING = ".anterior", ".nueva"
PARTS = ("", ".log", rnd.SIDE_SUFFIX)

# Lo que comparan el puente de Java y swsh.py. Primero, lo que también cambia en los Pokémon que ya tienes
TEAM = {
    "stats": "Estadísticas base", "types": "Tipos", "abilities": "Habilidades", "evolutions": "Evoluciones",
    "learnsets": "Movimientos que aprenden al subir de nivel", "moves": "Potencia, precisión, PP o tipo de los movimientos",
    "tmcompat": "Qué MT y MO pueden aprender", "tutorcompat": "Qué aprenden de los tutores",
    "chart": "Tabla de tipos", "curve": "Experiencia para subir de nivel", "palettes": "Colores",
}
WORLD = {
    "wild": "Pokémon salvajes", "trainers": "Equipos de los entrenadores", "starters": "Iniciales",
    "statics": "Pokémon estáticos y legendarios", "gifts": "Iniciales y Pokémon que te regalan", "totems": "Pokémon dominantes",
    "trades": "Intercambios del juego", "items": "Objetos del suelo", "shops": "Tiendas",
    "pickup": "Objetos de Recogida", "helditems": "Objetos que llevan los salvajes", "catch": "Facilidad de captura",
    "tms": "Qué enseña cada MT, también las que ya tienes", "tutors": "Qué enseñan los tutores",
    "eggs": "Movimientos huevo", "other": "Otros datos del juego",
}
# Opciones que cambian algo de lo primero: si no se ha tocado ninguna, tus Pokémon tienen que quedar igual
TEAM_OPTIONS = {
    "LimitGens", "SpeciesTypesMod", "BaseStatisticsMod", "UpdateBaseStatsGen", "BaseStatsFollowEvolutions",
    "AbilitiesMod", "BanBadAbilities", "BanNegativeAbilities", "AllowWonderGuard", "AbilitiesFollowEvolutions",
    "EvolutionsMod", "EvosSimilarStrength", "EvosSameTyping", "ChangeImpossibleEvolutions", "MakeEvolutionsEasier",
    "MovesetsMod", "StartWithGuaranteedMoves", "BlockBrokenMovesetMoves", "UpdateMovesGen", "RandomizeMoveCategory",
    "RandomizeMovePowers", "RandomizeMoveAccuracies", "RandomizeMoveTypes", "RandomizeMovePPs", "TmsMod",
    "KeepFieldMoveTMs", "TmsHmsCompatibilityMod", "MoveTutorMovesMod", "MoveTutorsCompatibilityMod",
    "TypeEffectivenessMod", "PokemonPalettesMod",
}
# Solo cuentan al empezar una partida
ONLY_NEW_GAME = {"StartersMod", "Starter1", "Starter2", "Starter3", "StartersTypeMod", "StartersNoLegendaries",
                 "StartersNoDualTypes", "RandomizeStartersHeldItems", "NATIONAL_DEX_AT_START", "RandomizeIntroMon"}


def _side(rom: Path, extra: str) -> Path:
    return Path(str(rom) + extra)


# --- ver --------------------------------------------------------------------------------------------------
def saved_values(rando: dict) -> dict:
    """Las opciones guardadas al crearla, o {} si se creó pegando una cadena o no se sabe."""
    values = rando.get("values")
    return values if isinstance(values, dict) else {}


def unknown_options(values: dict) -> list[str]:
    """Las que esta versión no conoce (la ROM se creó con otra): no se pueden enseñar ni repetir."""
    return [k for k, v in values.items() if k not in rnd.ALL_OPTS and v not in (None, False, 0, "", "UNCHANGED", [], {})
            or k in rnd.ALL_OPTS and rnd.ALL_OPTS[k].kind == "choice"
            and v not in [c for c, _t in rnd.ALL_OPTS[k].choices]]


def value_text(opt: rnd.Opt, value) -> str:
    if opt.kind == "choice":
        return dict(opt.choices).get(value, str(value))
    if opt.kind == "species":
        from .panel.games import species
        names = species()
        return names[value] if 0 < value < len(names) else "Al azar"
    if opt.kind == "gens":
        return ", ".join(f"{g}.ª" for g in value) or "Todas"
    if opt.kind == "int":
        return f"{value:+d}{opt.suffix}" if opt.min < 0 and value else f"{value}{opt.suffix}"
    return "Sí" if value else "No"


def _applied(values: dict, game: Game | None) -> dict:
    """Lo que de verdad se aplica en ese juego: lo que no, con su valor neutro."""
    neutral = rnd.default_values()
    now = rnd.usable_values({**neutral, **values}, game)
    return {k: v if rnd.is_active(rnd.ALL_OPTS[k], now) else neutral[k] for k, v in now.items()}


def describe(values: dict, game: Game | None) -> list[tuple[str, list[tuple[str, str, bool]]]]:
    """Lo que cambia respecto al juego original: [(apartado, [(opción, valor, depende de la de antes)])]."""
    neutral = rnd.default_values()
    try:
        now = _applied(values, game)
        return [(group, rows) for group, opts in rnd.OPTION_GROUPS
                if (rows := [(o.label, value_text(o, now[o.key]), bool(o.enabled_by)) for o in opts
                             if now[o.key] != neutral[o.key]])]
    except (TypeError, ValueError):         # un .rando.json tocado a mano
        return []


def option_changes(before: dict, after: dict, game: Game | None) -> list[tuple[rnd.Opt, str, str]]:
    """[(opción, valor de antes, valor nuevo)] de lo que cambia de verdad entre unas opciones y otras."""
    a, b = _applied(before, game), _applied(after, game)
    return [(o, value_text(o, a[o.key]), value_text(o, b[o.key])) for o in rnd.ALL_OPTS.values()
            if a[o.key] != b[o.key]]


def original_of(game: Game, games: list[Game]) -> Game | None:
    """El juego del que salió esa randomizada: el mismo archivo o, si se ha movido, el mismo juego e idioma."""
    path = str(game.rando.get("base_rom") or "")
    same = [g for g in games if not g.randomized and not g.is_cia and g.platform == game.platform]
    exact = next((g for g in same if str(g.rom_path) == path), None)
    if exact:
        return exact
    key = game.entry.key if game.entry else None
    return next((g for g in same if key and g.entry and g.entry.key == key
                 and rnd._language(g) == rnd._language(game)), None)


# --- crear la nueva ---------------------------------------------------------------------------------------
def first_time(rando: dict) -> dict:
    """Con qué se creó la primera vez, antes de ninguna edición: de ahí sale el azar que se repite."""
    first = rando.get("first")
    if isinstance(first, dict):
        return first
    return {"values": saved_values(rando), "settings_string": rando.get("settings_string") or ""}


def output_path(game: Game) -> Path:
    folder = DATA_DIR / "tmp" / "editar-random"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / game.rom_path.name


def build_command(config: Config, base: Game, made: Game, out: Path, values: dict | None,
                  settings_string: str = "") -> tuple[str, list[str], str]:
    """(programa, argumentos, carpeta de trabajo): como los de randomizer.py, para cambiar `made`."""
    seed, first = int(made.rando["seed"]), first_time(made.rando)
    if rnd.is_swsh(base):
        program, args, workdir = rnd.build_swsh_command(base, out, seed, values or {})
        options = Path(args[-1])
        before = rnd.swsh_values(base, first.get("values") or {}) if first.get("values") else None
        options.write_text(json.dumps({"values": json.loads(options.read_text(encoding="utf-8")), "first": before,
                                       "current": str(made.rom_path)}), encoding="utf-8")
        return program, args, workdir
    program, args, workdir = rnd.build_command(config, base, out, seed, values, settings_string)
    at = args.index("runstring" if settings_string else "run")
    args[at] = "editstring" if settings_string else "edit"
    args[at + 4:at + 4] = [str(made.rom_path), first.get("settings_string") or ""]
    return program, args, workdir


def parse_changes(line: str) -> dict[str, int]:
    """«wild:120,trainers:-1» -> {parte: cuántos}. -1 = no se ha podido comparar."""
    found = {}
    for part in line.split(","):
        name, _, n = part.strip().partition(":")
        if name:
            found[name] = int(n)
    return found


# --- cambiar una por otra ---------------------------------------------------------------------------------
def write_sidecar(out: Path, made: Game, base: Game, preset: str, values: dict | None, settings_string: str):
    """El .rando.json de la nueva: conserva la semilla, la fecha y las opciones de la primera vez."""
    rnd.write_sidecar(out, base, int(made.rando["seed"]), preset, values, settings_string)
    path = _side(out, rnd.SIDE_SUFFIX)
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(created=made.rando.get("created") or data["created"], edited=data["created"],
                first=first_time(made.rando))
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def has_previous(rom: Path) -> bool:
    return _side(rom, PREVIOUS).is_file()


def previous_files(rom: Path) -> list[Path]:
    return [_side(rom, extra + part) for extra in (PREVIOUS, INCOMING) for part in PARTS]


def replace(rom: Path, new: Path):
    """Pone `new` en el lugar de `rom` y deja la que había como «….anterior». Si algo falla, todo queda como estaba."""
    try:
        for part in PARTS:                  # lo lento (puede ser otro disco), antes de tocar nada
            if _side(new, part).exists():
                shutil.move(_side(new, part), _side(rom, INCOMING + part))
        _swap(rom)
    except OSError:
        for part in PARTS:
            _side(rom, INCOMING + part).unlink(missing_ok=True)
        raise


def go_back(rom: Path):
    """Vuelve a la de antes de editar. La de ahora pasa a ser la «….anterior»: también se puede deshacer."""
    held = []
    try:
        for part in PARTS:
            if _side(rom, PREVIOUS + part).exists():
                os.replace(_side(rom, PREVIOUS + part), _side(rom, INCOMING + part))
                held.append(part)
        _swap(rom)
    except OSError:
        for part in held:
            if _side(rom, INCOMING + part).exists():
                os.replace(_side(rom, INCOMING + part), _side(rom, PREVIOUS + part))
        raise


def _swap(rom: Path):
    done: list[tuple[Path, Path]] = []
    try:
        for part in PARTS:
            now, old = _side(rom, part), _side(rom, PREVIOUS + part)
            if now.exists():
                os.replace(now, old)
                done.append((old, now))
            else:
                old.unlink(missing_ok=True)
        for part in PARTS:
            new = _side(rom, INCOMING + part)
            if new.exists():
                os.replace(new, _side(rom, part))
                done.append((_side(rom, part), new))
    except OSError:
        for src, dest in reversed(done):
            os.replace(src, dest)
        raise


def edited_text(rando: dict) -> str:
    try:
        return datetime.fromisoformat(rando["edited"]).strftime("%d/%m/%Y %H:%M")
    except (KeyError, TypeError, ValueError):
        return ""

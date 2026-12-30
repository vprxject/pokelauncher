"""Randomizer de Pokémon Espada y Escudo (1.3.2).

No toca el juego: lee los datos que se extraen una vez con Ryujinx (RomFS) y genera un mod
(solo los archivos cambiados) que Ryujinx carga por encima. Lógica y formatos basados en pkNX
(Kaphotics, GPL-3.0). Se ejecuta aparte: `python swsh_cli.py <datos> <salida> <semilla> <json>`.
"""
from __future__ import annotations

import json
import random
import shutil
import struct
import zipfile
from pathlib import Path

from .gfformats import Flat, GFPack

SWORD, SHIELD = "0100ABF008968000", "01008DB008C2C000"
TITLE_IDS = {SWORD: "Espada", SHIELD: "Escudo"}
PACK_EXT = ".pkmod"
ENTRIES_132 = 1192                      # filas de personal_total en la 1.3.2

DATA = json.loads(Path(__file__).with_name("swsh_data.json").read_text(encoding="utf-8"))
LEGENDS = set(DATA["legendary"]) | set(DATA["mythical"])
GMAX = DATA["gmax"]
MAX_SPECIES = DATA["max_species"]
FIXED_BOSSES = {888, 889, 890}          # Zacian, Zamazenta y Eternatus: cambiarlos rompe la historia

PERSONAL = "bin/pml/personal/personal_total.bin"
LEARN = "bin/pml/waza_oboe/wazaoboe_total.bin"
TABLES = "bin/archive/field/resident/data_table.gfpak"
PLACEMENT = "bin/archive/field/resident/placement.gfpak"
STATIC = "bin/script_event_data/event_encount_data.bin"
GIFT = "bin/script_event_data/add_poke.bin"
SHOP = "bin/appli/shop/bin/shop_data.bin"
FILES = (PERSONAL, LEARN, TABLES, PLACEMENT, STATIC, GIFT, SHOP)
FOLDERS = ("bin/pml/evolution", "bin/pml/waza", "bin/trainer/trainer_data",
           "bin/trainer/trainer_poke")

# Opciones de la pestaña Randomizar que valen para Espada/Escudo
SUPPORTED = {
    "StartersMod", "StartersTypeMod", "StartersNoLegendaries", "StartersNoDualTypes",
    "RandomizeWildPokemon", "WildPokemonZoneMod", "WildPokemonTypeMod", "WildPokemonEvolutionMod",
    "SimilarStrengthEncounters", "CatchEmAllEncounters", "BlockWildLegendaries",
    "UseMinimumCatchRate", "WildLevelModifier", "SwitchRaids",
    "TrainersMod", "TrainersUsePokemonOfSimilarStrength", "TrainersBlockLegendaries",
    "TrainersAvoidDuplicates", "TrainersEvolveTheirPokemon", "BetterBossTrainerMovesets",
    "RandomizeHeldItemsForBossTrainerPokemon", "TrainersLevelModifier",
    "SpeciesTypesMod", "BaseStatisticsMod", "BaseStatsFollowEvolutions",
    "AbilitiesMod", "BanBadAbilities", "BanNegativeAbilities", "AllowWonderGuard",
    "AbilitiesFollowEvolutions", "ChangeImpossibleEvolutions",
    "MovesetsMod", "StartWithGuaranteedMoves", "BlockBrokenMovesetMoves",
    "TmsHmsCompatibilityMod", "ShopItemsMod", "StaticPokemonMod",
    "BattleStyleMode", "BattleStyleScope", "TrainerBuffScope",
    "EvolutionsMod", "EvosSimilarStrength", "EvosSameTyping",
    "RandomizeMovePowers", "RandomizeMoveAccuracies", "RandomizeMoveTypes", "FieldItemsMod",
}
# Valores de esos desplegables que aquí no existen
NOT_SUPPORTED = {
    "StartersMod": ("CUSTOM",), "StartersTypeMod": ("SINGLE_TYPE",),
    "BattleStyleMode": ("TRIPLE_BATTLE", "ROTATION_BATTLE"),
    "EvolutionsMod": ("RANDOM_EVERY_LEVEL",),
}

GRASS, FIRE, WATER = 11, 9, 10
TRIANGLES = [(11, 9, 10), (1, 13, 16), (1, 5, 13), (8, 5, 9), (14, 9, 5), (12, 4, 11), (2, 11, 5)]
# Habilidades que solo funcionan en su Pokémon
SPECIAL_ABILITIES = {59, 121, 122, 161, 176, 197, 208, 209, 210, 211, 225, 241, 248, 258, 266, 267}
NEGATIVE_ABILITIES = {54, 100, 103, 112, 129, 96}
BAD_ABILITIES = {35, 50, 53, 57, 58, 118, 131, 132, 140, 180, 217, 222, 237, 249, 261}
MAX_ABILITY = 267
FIXED_DAMAGE = {49, 82}
FIRST_MOVES = [1, 40, 52, 55, 64, 71, 84, 98, 122, 141]
KEEP_SHOP = set(DATA["tm_items"]) | {4, 17, 1230}       # MT/DT, Poké Ball y Poción

IMPORTANT = set(DATA["important"])      # rivales, líderes, jefes del Team Yell y Macro Cosmos, Liga
# Lo mismo por clase de entrenador: a los primeros combates de Paul no los trae la lista anterior
BOSS_CLASSES = {*range(4, 9), *range(11, 16), *range(20, 31), 32, 74, 75, 183, 199, 200, *range(205, 223),
                227, 228, 229, *range(250, 254)}
FIRST_HOP = 188
RAID_ALLIES = {184, 185}
# Paul como compañero y sus rivales en combates múltiples: ahí el tipo de combate lo pone la historia
MULTI = {156, 157, 158, 197, 198, 199, 223, 224, 225, 226, 227, 312, 313, 314}
FIRST_BATTLES = 5                       # hasta este nivel, el jugador aún puede llevar un solo Pokémon

SLOT = "BiB"
STATIC_SHAPE = "QQBBBBBBBBiQB?iBiiIIbbbbbbbiiiii"
GIFT_SHAPE = "iBBiBQ?iBiBBHBBQiiiBbbbbbbii"
NEST = "iiiQB?QQVbb"
WAZA = "II?BBBBBBbBBHBBBBbBHbbBBBBbbbBBBB" + "?" * 18
STRUGGLE, MAX_MOVES = 165, range(757, 775)
NEVER_MISS = 101
# En el suelo, las bolas rojas llevan objetos y las amarillas, MT. Lo demás (objetos clave) no se toca
RED_BALL = b"bin/field/model/unit_obj/unit_obj_itemred01/unit_obj_itemred01"
TM_BALL = b"bin/field/model/unit_obj/unit_obj_itemyel01/unit_obj_itemyel01"
SINGLE, DOUBLE = 0, 1                   # trainer_data, byte 2 (2 = combate múltiple: no se toca)


class SwshError(Exception):
    pass


# --- datos extraídos --------------------------------------------------------------------------------
def find_romfs(folder: Path) -> Path | None:
    """La carpeta que contiene bin/pml/… dentro de lo que se haya extraído."""
    folder = Path(folder)
    if (folder / "bin" / "pml").is_dir():
        return folder
    if folder.is_dir():
        for sub in sorted(folder.glob("*")) + sorted(folder.glob("*/*")):
            if (sub / "bin" / "pml").is_dir():
                return sub
    return None


def missing(romfs: Path) -> list[str]:
    out = [f for f in FILES if not (romfs / f).is_file()]
    return out + [d for d in FOLDERS if not (romfs / d).is_dir() or not any((romfs / d).iterdir())]


def signature(romfs: Path):
    """Nombres y tamaños de lo que hace falta, o None si falta algo. Si no cambia entre dos miradas,
    es que ya se ha terminado de extraer."""
    try:
        if missing(romfs):
            return None
        return tuple((romfs / f).stat().st_size for f in FILES) + tuple(
            (p.name, p.stat().st_size) for d in FOLDERS for p in sorted((romfs / d).iterdir()))
    except OSError:                              # se está escribiendo ahora mismo
        return None


def check(romfs: Path):
    """Lanza SwshError si los datos no son los de la 1.3.2 completa."""
    lost = missing(romfs)
    if lost:
        raise SwshError("Faltan datos del juego: " + ", ".join(Path(x).name for x in lost[:4]))
    n = (romfs / PERSONAL).stat().st_size // 0xB0
    if n < ENTRIES_132:
        raise SwshError("Los datos son de una versión anterior del juego. Ryujinx tiene que tener "
                        "puesta la actualización 1.3.2 antes de extraerlos.")


def import_data(romfs: Path, dest: Path):
    """Copia solo lo que usa el randomizer (unos MB de los muchos GB extraídos)."""
    check(romfs)
    tmp = dest.with_name(dest.name + ".nuevo")
    shutil.rmtree(tmp, ignore_errors=True)
    for f in FILES:
        (tmp / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(romfs / f, tmp / f)
    for d in FOLDERS:
        shutil.copytree(romfs / d, tmp / d)
    check(tmp)
    shutil.rmtree(dest, ignore_errors=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(tmp), str(dest))


def _ordered(folder: Path) -> list[Path]:
    return sorted((p for p in folder.iterdir() if p.is_file()), key=lambda p: (len(p.name), p.name))


# --- Pokémon ------------------------------------------------------------------------------------------
class Personal:
    SIZE = 0xB0

    def __init__(self, data: bytes):
        self.b = bytearray(data)
        self.n = len(data) // self.SIZE

    def u8(self, i, o):
        return self.b[i * self.SIZE + o]

    def u16(self, i, o):
        return struct.unpack_from("<H", self.b, i * self.SIZE + o)[0]

    def set8(self, i, o, v):
        self.b[i * self.SIZE + o] = v

    def set16(self, i, o, v):
        struct.pack_into("<H", self.b, i * self.SIZE + o, v)

    def present(self, i) -> bool:
        return bool(self.u8(i, 0x21) & 0x40)

    def bst(self, i) -> int:
        return sum(self.b[i * self.SIZE:i * self.SIZE + 6])

    def types(self, i) -> set[int]:
        return {self.u8(i, 6), self.u8(i, 7)}

    def index(self, species: int, form: int = 0) -> int:
        first = self.u16(species, 0x1E)
        if form <= 0 or form >= self.u8(species, 0x20) or not first or first + form - 1 >= self.n:
            return species
        return first + form - 1


class Randomizer:
    """`starts` = por dónde iba el azar al empezar cada paso de otra randomización (su `starts`). Con él, un paso
    con las mismas opciones sale igual aunque se hayan tocado otras: así se edita un random ya creado."""

    def __init__(self, romfs: Path, title_id: str, seed: int, values: dict, say=print, starts: dict | None = None):
        check(romfs)
        self.src = Path(romfs)
        self.letter = "k" if title_id.upper() == SWORD else "t"
        self.rng = random.Random(seed)
        self.seed, self.starts, self._replay = seed, {}, starts
        self.v = values
        self.say = say
        self.out: dict[str, bytes] = {}
        self.p = Personal(self.read(PERSONAL))
        self.species = [i for i in range(1, MAX_SPECIES + 1) if self.p.present(i) and self.p.bst(i)]
        self.evo_files = _ordered(self.src / "bin/pml/evolution")
        self.evos = [bytearray(f.read_bytes()) for f in self.evo_files]
        self._families()
        self.learn = bytearray(self.read(LEARN))
        self.trainer_files = _ordered(self.src / "bin/trainer/trainer_data")
        self._bags: dict = {}
        self._moves = None

    def step(self, name: str):
        """Empieza un paso: apunta el azar o, al editar, lo pone donde estaba la otra vez."""
        if self._replay is None:
            self.starts[name] = self.rng.getstate()
        elif name in self._replay:
            self.rng.setstate(self._replay[name])
        else:                               # entonces no estaba: sale de la semilla
            self.rng.seed(f"{self.seed}:{name}")

    def read(self, rel: str) -> bytes:
        return self.out.get(rel) or (self.src / rel).read_bytes()

    def on(self, key: str) -> bool:
        return self.v.get(key) not in (None, False, 0, "UNCHANGED", "NONE")

    # --- evoluciones y familias
    def _evo_list(self, i: int):
        data = self.evos[i] if i < len(self.evos) else b""
        for off in range(0, len(data) - 7, 8):
            method, arg, species, form, level = struct.unpack_from("<HHHBB", data, off)
            if method and species:
                yield off, method, arg, species, form, level

    def _families(self):
        # Solo cuentan las evoluciones que existen en Espada/Escudo
        self.next: dict[int, list[tuple[int, int]]] = {}
        pre: dict[int, int] = {}
        for i in self.species:
            for _o, method, _a, sp, _f, lv in self._evo_list(i):
                if sp <= MAX_SPECIES and self.p.present(sp) and sp != i:
                    self.next.setdefault(i, []).append((sp, lv if method == 4 or lv else 0))
                    pre.setdefault(sp, i)
        self.stage = {}
        for i in self.species:
            n, cur = 0, i
            while cur in pre and n < 3:
                cur, n = pre[cur], n + 1
            self.stage[i] = n
        self.pre = pre

    def _depth(self, i: int, left: int = 3) -> int:
        return 0 if not left else max((1 + self._depth(s, left - 1)
                                       for s, _ in self.next.get(i, [])), default=0)

    # --- elegir especie y forma
    def pick(self, old: int, *, legends=True, similar=False, types=None, stage=None, only=None,
             avoid=(), bag=None) -> int:
        pool = [s for s in (only or self.species) if (legends or s not in LEGENDS)]
        if stage is not None:
            pool = [s for s in pool if self.stage[s] == stage] or pool
        if types:
            pool = [s for s in pool if self.p.types(s) & types] or pool
        fresh = [s for s in pool if s not in avoid and s != old]
        pool = fresh or pool
        if similar and old and self.p.bst(old):
            base = self.p.bst(old)
            for margin in (0.10, 0.15, 0.25, 0.40):
                near = [s for s in pool if abs(self.p.bst(s) - base) <= base * margin]
                if len(near) >= 5:
                    pool = near
                    break
            else:
                pool = sorted(pool, key=lambda s: abs(self.p.bst(s) - base))[:5]
        if bag is not None:                 # repartido: primero los que menos han salido
            count = self._bags.setdefault(bag, {})
            low = min(count.get(s, 0) for s in pool)
            pool = [s for s in pool if count.get(s, 0) == low]
            s = self.rng.choice(pool)
            count[s] = count.get(s, 0) + 1
            return s
        return self.rng.choice(pool)

    def form(self, species: int) -> int:
        """Forma al azar, sin las que solo existen en combate o cuelgan el juego."""
        n = self.p.u8(species, 0x20)
        if n <= 1 or species in (384, 658, 774, 664, 665, 666, 25, 52) or species in FIXED_BOSSES:
            return 0
        if any(species in DATA[k] for k in ("battle_megas", "battle_fusions", "battle_forms")):
            return 0
        options = [f for f in range(n) if f == 0 or
                   (self.p.index(species, f) != species and self.p.present(self.p.index(species, f)))]
        if species == 555:
            options = [f for f in options if f in (0, 2)]
        if species == 80:
            options = [f for f in options if f != 1]
        return self.rng.choice(options or [0])

    # --- pasos
    def run(self) -> dict[str, bytes]:
        for name, step in (
                ("Datos de los movimientos", self.do_moves),
                ("Evoluciones", self.do_evolutions),
                ("Estadísticas, tipos y habilidades", self.do_personal),
                ("Movimientos", self.do_learnsets),
                ("Pokémon salvajes e incursiones", self.do_wild),
                ("Iniciales y regalos", self.do_gifts),
                ("Pokémon estáticos", self.do_static),
                ("Entrenadores", self.do_trainers),
                ("Objetos del suelo", self.do_field_items),
                ("Tiendas", self.do_shops)):
            before = dict(self.out)
            self.step(step.__name__)
            step()
            if self.out != before:
                self.say(f"· {name}")
        if not self.out:
            raise SwshError("No hay ninguna opción activada que cambie este juego.")
        return self.out

    def _follow(self, enabled: bool):
        """Filas de personal en orden (preevoluciones antes) con su fila «madre» o None."""
        rows = [i for i in range(1, self.p.n) if self.p.bst(i)]
        rows.sort(key=lambda i: (self.stage.get(i, 0), i))
        return [(i, self.pre.get(i) if enabled else None) for i in rows]

    def do_personal(self):
        p, before = self.p, bytes(self.p.b)
        mode = self.v.get("BaseStatisticsMod")
        if self.on("BaseStatisticsMod"):
            self.step("estadísticas")
            orders, shares = {}, {}
            for i, mum in self._follow(self.on("BaseStatsFollowEvolutions")):
                stats = [p.u8(i, k) for k in range(6)]
                if i == 292:                    # Shedinja: siempre 1 PS
                    continue
                if mode == "SHUFFLE":
                    order = orders.get(mum) or self.rng.sample(range(6), 6)
                    orders[i] = order
                    new = [stats[k] for k in order]
                else:
                    share = shares.get(mum) or [self.rng.uniform(0.4, 1.6) for _ in range(6)]
                    shares[i] = share
                    total = sum(stats)
                    new = [min(255, max(10, round(total * w / sum(share)))) for w in share]
                for k, x in enumerate(new):
                    p.set8(i, k, x)
        if self.on("SpeciesTypesMod"):
            self.step("tipos")
            got = {}
            follow = self.v["SpeciesTypesMod"] == "RANDOM_FOLLOW_EVOLUTIONS"
            for i, mum in self._follow(follow):
                if mum in got:
                    t = got[mum]
                else:
                    a = self.rng.randrange(18)
                    t = (a, self.rng.randrange(18) if self.rng.random() < 0.5 else a)
                got[i] = t
                p.set8(i, 6, t[0])
                p.set8(i, 7, t[1])
        if self.on("AbilitiesMod"):
            self.step("habilidades")
            ban = set(SPECIAL_ABILITIES)
            if not self.v.get("AllowWonderGuard"):
                ban.add(25)
            if self.on("BanBadAbilities"):
                ban |= BAD_ABILITIES
            if self.on("BanNegativeAbilities"):
                ban |= NEGATIVE_ABILITIES
            pool = [a for a in range(1, MAX_ABILITY + 1) if a not in ban]
            got = {}
            for i, mum in self._follow(self.on("AbilitiesFollowEvolutions")):
                if {p.u16(i, o) for o in (0x18, 0x1A, 0x1C)} & SPECIAL_ABILITIES or i == 292:
                    continue
                three = got.get(mum) or self.rng.sample(pool, 3)
                got[i] = three
                for o, a in zip((0x18, 0x1A, 0x1C), three):
                    p.set16(i, o, a)
        if self.on("UseMinimumCatchRate"):
            for i in range(1, p.n):
                if p.bst(i):
                    p.set8(i, 8, max(p.u8(i, 8), 45 if i in LEGENDS else 100))
        mode = self.v.get("TmsHmsCompatibilityMod")
        if self.on("TmsHmsCompatibilityMod"):
            self.step("MT")
            tms = self._tm_moves() if mode == "RANDOM_PREFER_TYPE" else {}
            for i in range(1, p.n):
                if not p.bst(i):
                    continue
                for base in (0x28, 0x3C):       # MT00-99 y DT00-99
                    bits = 0
                    for k in range(100):
                        same = (base, k) in tms and tms[base, k] in p.types(i)
                        if mode == "FULL" or self.rng.random() < (0.9 if same else 0.5):
                            bits |= 1 << k
                    at = i * p.SIZE + base
                    old = int.from_bytes(p.b[at:at + 16], "little")
                    p.b[at:at + 16] = ((old >> 100 << 100) | bits).to_bytes(16, "little")
        if bytes(p.b) != before:
            self.out[PERSONAL] = bytes(p.b)

    def _tm_moves(self) -> dict:
        moves = self.moves()
        return {(base, k): moves[m][0] for base, lst in ((0x28, TM_MOVES), (0x3C, TR_MOVES))
                for k, m in enumerate(lst) if m in moves}

    def do_evolutions(self):
        if self.on("EvolutionsMod"):
            self._random_evolutions()
        if not self.on("ChangeImpossibleEvolutions"):
            return
        for i, data in enumerate(self.evos):
            before = bytes(data)
            for off, method, _arg, _sp, _form, _lv in list(self._evo_list(i)):
                if method == 5:                                 # intercambio -> nivel 30
                    struct.pack_into("<HH", data, off, 4, 0)
                    data[off + 7] = 30
                elif method == 6:                               # intercambio con objeto
                    struct.pack_into("<H", data, off, 19)       # subir de nivel con él (de día)
                elif method == 7:                               # Karrablast / Shelmet
                    struct.pack_into("<HH", data, off, 22, {588: 616, 616: 588}.get(i, 0))
            if bytes(data) != before:
                self.out[f"bin/pml/evolution/{self.evo_files[i].name}"] = bytes(data)

    def _random_evolutions(self):
        """Cambia en qué evoluciona cada uno, no cuándo ni cómo. Nadie vuelve a sí mismo."""
        pool = [s for s in self.species if s not in FIXED_BOSSES]
        after: dict[int, set[int]] = {}

        def reaches(a: int, b: int) -> bool:
            seen, todo = set(), [a]
            while todo:
                x = todo.pop()
                if x == b:
                    return True
                if x not in seen:
                    seen.add(x)
                    todo += after.get(x, ())
            return False

        owner = {}                          # fila de personal de una forma -> su especie
        for s in self.species:
            for f in range(1, self.p.u8(s, 0x20)):
                owner[self.p.index(s, f)] = s
        for i, data in enumerate(self.evos):
            me = i if i <= MAX_SPECIES else owner.get(i, 0)
            if i >= self.p.n or not self.p.bst(i) or not me:
                continue
            used: set[int] = set()
            for off, _method, _arg, old, _form, _lv in list(self._evo_list(i)):
                if old > MAX_SPECIES or not self.p.present(old):
                    continue                # evolución de otro juego: no se puede ver aquí
                only = [s for s in pool if not reaches(s, me)] or pool
                sp = self.pick(old, only=[s for s in only if s != me], avoid=used,
                               similar=self.on("EvosSimilarStrength"),
                               types=self.p.types(i) if self.on("EvosSameTyping") else None)
                used.add(sp)
                after.setdefault(me, set()).add(sp)
                struct.pack_into("<HB", data, off + 4, sp, 0)
            if used:
                self.out[f"bin/pml/evolution/{self.evo_files[i].name}"] = bytes(data)
        self._families()

    # movimientos
    def do_moves(self):
        power, hit, kind = (self.on(k) for k in ("RandomizeMovePowers", "RandomizeMoveAccuracies",
                                                 "RandomizeMoveTypes"))
        if not (power or hit or kind):
            return
        for f in _ordered(self.src / "bin/pml/waza"):
            fb = Flat(f.read_bytes())
            root = fb.root()
            mid, old = fb.get(root, 1, "I"), fb.get(root, 6, "B")
            if not mid or mid == STRUGGLE or mid in MAX_MOVES or not fb.get(root, 2, "B"):
                continue
            new = {}
            if power and old >= 10:
                self.step(f"potencia {f.name}")
                # Mismo reparto que en los demás juegos: casi todos entre 50 y 100
                value = self.rng.randrange(50, 101, 5) if self.rng.random() < 2 / 3 else \
                    self.rng.randrange(20, 151, 5)
                hits = (fb.get(root, 10, "B") + fb.get(root, 11, "B")) / 2
                new[6] = max(5, round(value / hits / 5) * 5) if hits > 1 else value
            if hit and 5 <= fb.get(root, 7, "B") <= 100:
                self.step(f"precisión {f.name}")
                new[7] = self.rng.randrange(30, 101, 5)
            if kind:
                self.step(f"tipo {f.name}")
                new[3] = self.rng.randrange(18)
            if new:
                fb.put(0, WAZA, new)
                self.out[f"bin/pml/waza/{f.name}"] = bytes(fb.b)
        self._moves = None

    def moves(self) -> dict[int, tuple[int, int, int]]:
        """{id: (tipo, categoría, potencia)} de los que se pueden usar en el juego."""
        if self._moves is None:
            self._moves = {}
            for f in _ordered(self.src / "bin/pml/waza"):
                w = Flat(self.read(f"bin/pml/waza/{f.name}"))
                r = w.root()
                mid = w.get(r, 1, "I")
                if mid and w.get(r, 2, "B"):
                    self._moves[mid] = (w.get(r, 3, "B"), w.get(r, 5, "B"), w.get(r, 6, "B"))
        return self._moves

    def learnset(self, row: int) -> list[tuple[int, int]]:
        out = []
        for k in range(65):
            move, level = struct.unpack_from("<HH", self.learn, row * 0x104 + k * 4)
            if level == 0xFFFF:
                break
            out.append((move, level))
        return out

    def do_learnsets(self):
        mode = self.v.get("MovesetsMod")
        if not self.on("MovesetsMod"):
            return
        moves = self.moves()
        ban = set(DATA["banned_moves"])
        if self.on("BlockBrokenMovesetMoves"):
            ban |= FIXED_DAMAGE
        pool = [m for m in moves if m not in ban]
        by_type: dict[int, list[int]] = {}
        for m in pool:
            by_type.setdefault(moves[m][0], []).append(m)
        for row in range(1, min(self.p.n, len(self.learn) // 0x104)):
            now = self.learnset(row)
            if not now or not self.p.bst(row):
                continue
            if mode == "METRONOME_ONLY":
                new = [(118, 1)]
            else:
                mine = [m for t in sorted(self.p.types(row)) for m in by_type.get(t, [])]
                chosen: list[int] = []
                first = [m for m in FIRST_MOVES if m in moves and moves[m][0] in self.p.types(row)]
                chosen.append(self.rng.choice(first or [m for m in FIRST_MOVES if m in moves] or pool))
                while len(chosen) < len(now):
                    src = mine if mode == "RANDOM_PREFER_SAME_TYPE" and mine and \
                        self.rng.random() < 0.4 else pool
                    m = self.rng.choice(src)
                    if m not in chosen or len(chosen) >= len(pool):
                        chosen.append(m)
                levels = [lv for _m, lv in now]
                # Nivel 0 = al evolucionar; el primer movimiento, siempre a nivel 1
                start = next((k for k, lv in enumerate(levels) if lv == 1), None)
                if start:
                    chosen[0], chosen[start] = chosen[start], chosen[0]
                if self.on("StartWithGuaranteedMoves"):
                    done = sum(lv == 1 for lv in levels)
                    for k, lv in enumerate(levels):
                        if done < 4 and lv > 1:
                            levels[k] = 1
                            done += 1
                new = list(zip(chosen, levels))
            rec = b"".join(struct.pack("<HH", m, lv) for m, lv in new)
            self.learn[row * 0x104:(row + 1) * 0x104] = rec.ljust(0x104, b"\xff")
        self.out[LEARN] = bytes(self.learn)

    def level_moves(self, species: int, form: int, level: int, best: bool) -> list[int]:
        learned = []
        for m, lv in self.learnset(self.p.index(species, form)):
            if lv <= level and m not in learned:
                learned.append(m)
        if best:
            moves, types = self.moves(), self.p.types(self.p.index(species, form))
            learned.sort(key=lambda m: moves.get(m, (0, 0, 0))[2] *
                         (1.5 if moves.get(m, (99,))[0] in types else 1))
        four = learned[-4:]
        return four + [0] * (4 - len(four))

    # salvajes
    @staticmethod
    def scale(level: int, percent: int) -> int:
        return max(1, min(100, int(level * (100 + percent) / 100)))

    def do_wild(self):
        wild, pct = self.on("RandomizeWildPokemon"), int(self.v.get("WildLevelModifier") or 0)
        raids = self.on("SwitchRaids")
        if not wild and not pct and not raids:
            return
        pack = GFPack(self.read(TABLES))
        zones: dict = {}
        if wild or pct:
            for name in (f"encount_symbol_{self.letter}.bin", f"encount_{self.letter}.bin"):
                fb = Flat(pack.read(name))
                for ref in fb.refs(fb.root(), 1):
                    zone = fb.deref(ref)
                    zid = fb.get(zone, 0, "Q")
                    for n, sub_ref in enumerate(fb.refs(zone, 1)):
                        sub = fb.deref(sub_ref)
                        if pct:
                            for f in (0, 1):
                                lv = fb.get(sub, f, "B")
                                if lv:
                                    fb.set(sub, f, "B", self.scale(lv, pct))
                        if wild:
                            self._slots(fb, sub, zid, (name, zid, n), zones)
                pack.write(name, fb.b)
        if raids:
            name = "nest_hole_encount.bin"
            fb = Flat(pack.read(name))
            for ref in fb.refs(fb.root(), 0):
                for r in fb.refs(fb.deref(ref), 2):
                    self._raid(fb, r)
            pack.write(name, fb.b)
        self.out[TABLES] = pack.build()

    def _slots(self, fb: Flat, sub: int, zone: int, group, zones: dict):
        mode = self.v.get("WildPokemonZoneMod") or "NONE"
        key = {"GAME": "todo", "ENCOUNTER_SET": group}.get(mode, zone)
        refs = [r for r in fb.refs(sub, 2) if fb.get(fb.deref(r), 1, "i")]
        old = [fb.get(fb.deref(r), 1, "i") for r in refs]
        theme = None
        kind = self.v.get("WildPokemonTypeMod")
        if kind == "RANDOM_THEMES":
            theme = zones.setdefault(("tema", zone), {self.rng.randrange(18)})
        elif kind == "KEEP_PRIMARY" and old:
            common = [self.p.u8(s, 6) for s in old]
            theme = zones.setdefault(("tema", zone), {max(sorted(set(common)), key=common.count)})
        for r, was in zip(refs, old):
            got = zones.get((key, was)) if mode != "NONE" else None
            if got is None:
                stage = {"BASIC_ONLY": 0, "KEEP_STAGE": self.stage.get(was, 0)}.get(
                    self.v.get("WildPokemonEvolutionMod"))
                sp = self.pick(was, legends=not self.on("BlockWildLegendaries"), stage=stage,
                               similar=self.on("SimilarStrengthEncounters"), types=theme,
                               bag="salvajes" if self.on("CatchEmAllEncounters") else None)
                got = zones[key, was] = (sp, self.form(sp))
            fb.put(r, SLOT, {1: got[0], 2: got[1]})

    def _raid(self, fb: Flat, ref: int):
        t = fb.deref(ref)
        old = fb.get(t, 1, "i")
        if not old:
            return
        if fb.get(t, 5, "?", False):            # Gigamax por Gigamax
            sp, form = self.pick(old, only=[s for s in GMAX if s in self.stage]), 0
        else:
            sp = self.pick(old, legends=not self.on("BlockWildLegendaries"), bag="incursiones",
                           similar=self.on("SimilarStrengthEncounters"))
            form = self.form(sp)
        fb.put(ref, NEST, {1: sp, 2: form, 4: 4, 9: 0})

    # iniciales, regalos y estáticos
    def _free_pokemon(self, fb: Flat, ref: int, shape: str, idx: dict, sp: int, form: int, gmax: bool):
        """Cambia un Pokémon de regalo/estático y quita lo que era propio del original."""
        t = fb.deref(ref)
        ivs = [fb.get(t, idx["iv"] + k, "b") for k in range(6)]
        values = {idx["species"]: sp, idx["form"]: form, idx["ability"]: self.rng.randint(1, 3),
                  idx["gender"]: 0}
        if any(x not in (31, -4) for x in ivs) and -4 not in ivs:
            values.update({idx["iv"] + k: -1 for k in range(6)})
        for f in idx["moves"]:
            values[f] = 0
        if not gmax and fb.get(t, idx["gmax"], "?", False):
            values[idx["gmax"]] = False
        fb.put(ref, shape, values)

    GIFT_IDX = {"species": 9, "form": 1, "ability": 26, "gender": 19, "iv": 20, "gmax": 6, "moves": (27,)}
    STATIC_IDX = {"species": 17, "form": 6, "ability": 27, "gender": 20, "iv": 21, "gmax": 13,
                  "moves": (28, 29, 30, 31)}

    def _starters(self) -> list[int]:
        pool = [s for s in self.species if s not in LEGENDS] if self.on("StartersNoLegendaries") \
            else list(self.species)
        mode = self.v["StartersMod"]
        if mode == "RANDOM_WITH_TWO_EVOLUTIONS":
            pool = [s for s in pool if self.stage[s] == 0 and self._depth(s) >= 2]
        elif mode == "RANDOM_BASIC":
            pool = [s for s in pool if self.stage[s] == 0]
        pool = [s for s in pool if s not in (810, 813, 816)]     # que siempre cambien
        if self.on("StartersNoDualTypes"):
            pool = [s for s in pool if len(self.p.types(s)) == 1]
        kind = self.v.get("StartersTypeMod")
        tries = {"FIRE_WATER_GRASS": [(GRASS, FIRE, WATER)],
                 "TRIANGLE": self.rng.sample(TRIANGLES, len(TRIANGLES))}.get(kind, [])
        for trio in tries:
            groups = [[s for s in pool if self.p.u8(s, 6) == t] for t in trio]
            if all(groups):
                got = [self.rng.choice(g) for g in groups]
                if len(set(got)) == 3:
                    return got
        for _ in range(500):
            got = self.rng.sample(pool, 3)
            if kind != "UNIQUE" or len({self.p.u8(s, 6) for s in got}) == 3:
                return got
        return got

    def _static_species(self, old: int) -> int:
        mode = self.v["StaticPokemonMod"]
        if mode == "RANDOM_MATCHING":
            same = [s for s in self.species if (s in LEGENDS) == (old in LEGENDS)
                    and s not in FIXED_BOSSES]
            return self.pick(old, only=same)
        pool = [s for s in self.species if s not in FIXED_BOSSES]
        return self.pick(old, only=pool, similar=mode == "SIMILAR_STRENGTH")

    def do_gifts(self):
        starters, others = self.on("StartersMod"), self.on("StaticPokemonMod")
        if not starters and not others:
            return
        fb = Flat(self.read(GIFT))
        refs = fb.refs(fb.root(), 0)
        three = [0, 3, 4]                       # Grookey, Scorbunny y Sobble
        if [fb.get(fb.deref(refs[i]), 9, "i") for i in three] != [810, 813, 816]:
            raise SwshError("La lista de regalos no es la de la 1.3.2.")
        if starters:
            got = self._starters()
            for i, sp in zip(three, got):
                self._free_pokemon(fb, refs[i], GIFT_SHAPE, self.GIFT_IDX, sp, 0, False)
            self._show_starters(got)
            self.starters = got
        if others:
            self.step("regalos")
            for i, r in enumerate(refs):
                old = fb.get(fb.deref(r), 9, "i")
                if i in three or not old:
                    continue
                if fb.get(fb.deref(r), 6, "?", False) or old == 891:
                    sp = self.rng.choice([s for s in GMAX if s in self.stage])
                    self._free_pokemon(fb, r, GIFT_SHAPE, self.GIFT_IDX, sp, 0, True)
                else:
                    sp = self._static_species(old)
                    self._free_pokemon(fb, r, GIFT_SHAPE, self.GIFT_IDX, sp, self.form(sp), False)
        self.out[GIFT] = bytes(fb.b)

    def _show_starters(self, got: list[int]):
        """Los tres que salen en la escena en la que eliges."""
        pack, name = GFPack(self.read(PLACEMENT)), "a_0101.bin"
        fb = Flat(pack.read(name))
        zone = fb.deref(fb.refs(fb.root(), 0)[0])
        critters = [fb.deref(r) for r in fb.refs(zone, 2)]
        for old, sp in zip((810, 813, 816), got):
            for c in critters:
                if fb.get(c, 2, "I") == old:
                    fb.set(c, 2, "I", sp)
        pack.write(name, fb.b)
        self.out[PLACEMENT] = pack.build()

    def do_static(self):
        if not self.on("StaticPokemonMod"):
            return
        fb = Flat(self.read(STATIC))
        for r in fb.refs(fb.root(), 0):
            old = fb.get(fb.deref(r), 17, "i")
            if not old or old in FIXED_BOSSES:
                continue
            sp = self._static_species(old)
            self._free_pokemon(fb, r, STATIC_SHAPE, self.STATIC_IDX, sp, self.form(sp), False)
        self.out[STATIC] = bytes(fb.b)

    def do_field_items(self):
        """Mezcla lo que hay en las bolas del suelo y escondido. Solo salen objetos que ya están por
        el suelo del juego, y las MT se reparten entre ellas para que no se pierda ninguna."""
        if not self.on("FieldItemsMod"):
            return
        pack = GFPack(self.read(PLACEMENT))
        files, red, tms, hidden = {}, [], [], []
        for name in pack.table_names("AreaNameHashTable.tbl"):
            name += ".bin"
            if name not in pack:
                continue
            fb = files[name] = Flat(pack.read(name))
            for ref in fb.refs(fb.root(), 0):
                zone = fb.deref(ref)
                for r in fb.refs(zone, 6):
                    item = fb.child(fb.deref(r), 0)
                    start, n = fb.vector(item, 2)
                    ball = bytes(fb.b[start:start + n])
                    where, amount = fb.vector(item, 6), fb.vector(item, 7)
                    if where[1] and ball == TM_BALL:
                        tms.append((fb, where[0], 0))
                    elif where[1] and ball == RED_BALL:
                        red.append((fb, where[0], amount[0] if amount[1] else 0))
                for r in fb.refs(zone, 19):
                    item = fb.child(fb.deref(r), 0)
                    for chance in fb.refs(item, 2):
                        t = fb.deref(chance)
                        if fb.slot(t, 0):
                            hidden.append((fb, fb.slot(t, 0), fb.slot(t, 2)))
        if not red and not tms and not hidden:
            raise SwshError("No encuentro los objetos del suelo en los datos del juego.")
        for places in (tms, red, hidden):
            self._swap_items(places, "SHUFFLE" if places is tms else self.v["FieldItemsMod"])
        for name, fb in files.items():
            pack.write(name, fb.b)
        self.out[PLACEMENT] = pack.build()

    def _swap_items(self, places: list, mode: str):
        def u(fmt, fb, pos):
            return struct.unpack_from(fmt, fb.b, pos)[0] if pos else 1
        # Cada objeto va con su cantidad: 10 Poké Ball siguen siendo 10
        now = [(u("<Q", fb, a), u("<I", fb, b)) for fb, a, b in places]
        if mode == "SHUFFLE":
            new = self.rng.sample(now, len(now))
        else:
            kinds = sorted(set(now))
            new = [self.rng.choice(kinds) for _ in now]
            if mode == "RANDOM_EVEN" and kinds:     # todos salen las mismas veces, una arriba o abajo
                self.rng.shuffle(kinds)
                new = self.rng.sample((kinds * (len(now) // len(kinds) + 1))[:len(now)], len(now))
        for (fb, a, b), (item, amount) in zip(places, new):
            struct.pack_into("<Q", fb.b, a, item)
            if b:
                struct.pack_into("<I", fb.b, b, amount)

    # entrenadores
    def _theme(self, team: list[int], boss: bool):
        mode = self.v["TrainersMod"]
        if mode == "TYPE_THEMED" or (mode == "TYPE_THEMED_ELITE4_GYMS" and boss):
            return {self.rng.randrange(18)}
        if mode in ("KEEP_THEMED", "KEEP_THEME_OR_PRIMARY") and len(team) > 1:
            return set.intersection(*(self.p.types(s) for s in team)) or None
        return None

    def do_trainers(self):
        mode = self.v.get("TrainersMod")
        rand, pct = self.on("TrainersMod"), int(self.v.get("TrainersLevelModifier") or 0)
        evolve, better = self.on("TrainersEvolveTheirPokemon"), self.on("BetterBossTrainerMovesets")
        items = self.on("RandomizeHeldItemsForBossTrainerPokemon")
        new_moves = self.on("MovesetsMod") or self.on("EvolutionsMod") and evolve
        style = self.v.get("BattleStyleMode") if self.on("BattleStyleMode") else ""
        if not (rand or pct or evolve or better or items or new_moves or style):
            return
        everyone = self.v.get("TrainerBuffScope") == "ALL"
        gmax = [s for s in GMAX if s in self.stage]
        for tid, path in enumerate(_ordered(self.src / "bin/trainer/trainer_poke")):
            data = bytearray(path.read_bytes())
            if not data or len(data) % 0x20:
                continue
            before = bytes(data)
            kind = self._class(tid)
            boss = tid in IMPORTANT or kind in BOSS_CLASSES
            if style and (boss or self.v.get("BattleStyleScope") != "BOSS"):
                self._battle_style(tid, data, style)
            buff = (boss or everyone) and kind != FIRST_HOP
            rows = [o for o in range(0, len(data), 0x20) if struct.unpack_from("<H", data, o + 12)[0]]
            team = [struct.unpack_from("<H", data, o + 12)[0] for o in rows]
            theme = self._theme(team, boss) if rand and team else None
            used: set[int] = set()
            for o, old in zip(rows, team):
                level, sp, form = struct.unpack_from("<HHH", data, o + 10)
                changed = False
                keep = old in FIXED_BOSSES
                if rand and not keep:
                    if data[o + 9]:             # Gigamax: solo por otro con Gigamax
                        sp, form = self.pick(old, only=gmax, types=theme, avoid=used), 0
                    else:
                        types = theme or ({self.p.u8(old, 6)} if mode == "KEEP_THEME_OR_PRIMARY"
                                          else None)
                        sp = self.pick(
                            old, legends=not self.on("TrainersBlockLegendaries"), types=types,
                            similar=self.on("TrainersUsePokemonOfSimilarStrength"),
                            avoid=used if self.on("TrainersAvoidDuplicates") else (),
                            bag="entrenadores" if mode in ("DISTRIBUTED", "MAINPLAYTHROUGH") else None)
                        form = self.form(sp)
                    data[o] &= 0xFC             # género al azar
                    changed = True
                if pct:
                    level = self.scale(level, pct)
                    changed = changed or new_moves
                if evolve and not keep and not data[o + 9] and form == 0:
                    for _ in range(2):
                        nxt = [s for s, lv in self.next.get(sp, []) if level >= (lv or 36)]
                        if not nxt:
                            break
                        sp, changed = self.rng.choice(nxt), True
                used.add(sp)
                struct.pack_into("<HHH", data, o + 10, level, sp, form)
                if items and buff:
                    struct.pack_into("<H", data, o + 16, self.rng.choice(DATA["held"]))
                if changed or new_moves or (better and buff):
                    four = self.level_moves(sp, form, level, better and buff)
                    if any(four):
                        struct.pack_into("<4H", data, o + 18, *four)
            if bytes(data) != before:
                self.out[f"bin/trainer/trainer_poke/{path.name}"] = bytes(data)

    def _class(self, tid: int) -> int:
        data = self.trainer_files[tid].read_bytes() if tid < len(self.trainer_files) else b""
        return int.from_bytes(data[:2], "little")

    def _battle_style(self, tid: int, team: bytearray, style: str):
        """Individual o doble. Si pasa a doble con un solo Pokémon, se le da otro igual."""
        if tid >= len(self.trainer_files) or tid in MULTI or self._class(tid) in (FIRST_HOP, *RAID_ALLIES):
            return
        path = self.trainer_files[tid]
        info = bytearray(path.read_bytes())
        rows = [o for o in range(0, len(team), 0x20) if struct.unpack_from("<H", team, o + 12)[0]]
        if len(info) < 0x14 or info[2] not in (SINGLE, DOUBLE) or not rows:
            return
        # Los del principio, cuando aún puedes tener un solo Pokémon, se quedan como están
        if max(struct.unpack_from("<H", team, o + 10)[0] for o in rows) <= FIRST_BATTLES:
            return
        info[2] = DOUBLE if style == "DOUBLE_BATTLE" else self.rng.choice((SINGLE, DOUBLE))
        if info[2] == DOUBLE and len(rows) == 1:
            twin = bytearray(team[rows[0]:rows[0] + 0x20])
            twin[9] = 0                     # el Gigamax, solo el primero
            team[rows[0] + 0x20:rows[0] + 0x20] = twin
            info[3] += 1
        if bytes(info) != path.read_bytes():
            self.out[f"bin/trainer/trainer_data/{path.name}"] = bytes(info)

    def do_shops(self):
        if not self.on("ShopItemsMod"):
            return
        fb = Flat(self.read(SHOP))
        root = fb.root()
        lists = [fb.child(fb.deref(r), 1) for r in fb.refs(root, 0)]
        for r in fb.refs(root, 1):
            lists += [fb.deref(x) for x in fb.refs(fb.deref(r), 1)]
        places = []
        for inv in lists:
            start, n = fb.vector(inv, 0) if inv else (0, 0)
            places += [start + k * 4 for k in range(n) if fb.u32(start + k * 4) not in KEEP_SHOP]
        if self.v["ShopItemsMod"] == "SHUFFLE":
            goods = [fb.u32(x) for x in places]
            self.rng.shuffle(goods)
        else:
            goods = [self.rng.choice(DATA["held"]) for _ in places]
        for x, item in zip(places, goods):
            struct.pack_into("<I", fb.b, x, item)
        self.out[SHOP] = bytes(fb.b)


def differences(romfs: Path, before: dict[str, bytes], after: dict[str, bytes]) -> dict[str, int]:
    """Qué cambia entre dos randomizados del mismo juego: {parte: cuántos}, con los nombres del puente de Java."""
    src, found = Path(romfs), {}

    def add(part: str, n: int = 1):
        if n:
            found[part] = found.get(part, 0) + n
    folders = {"bin/pml/evolution": "evolutions", "bin/pml/waza": "moves", "bin/trainer/trainer_data": "trainers",
               "bin/trainer/trainer_poke": "trainers"}
    files = {TABLES: "wild", STATIC: "statics", GIFT: "gifts", SHOP: "shops", PLACEMENT: "items"}
    for rel in sorted({*before, *after}):
        a, b = (x[rel] if rel in x else (src / rel).read_bytes() for x in (before, after))
        if a == b:
            continue
        if rel == PERSONAL:
            size = Personal.SIZE
            rows = [(a[i:i + size], b[i:i + size]) for i in range(0, len(b), size)]
            for part, start, end in (("stats", 0, 6), ("types", 6, 8), ("catch", 8, 9), ("abilities", 0x18, 0x1E),
                                     ("tmcompat", 0x28, 0x38), ("tmcompat", 0x3C, 0x4C)):
                add(part, sum(x[start:end] != y[start:end] for x, y in rows))
        elif rel == LEARN:
            add("learnsets", sum(a[i:i + 0x104] != b[i:i + 0x104] for i in range(0, len(b), 0x104)))
        elif rel == PLACEMENT and GIFT in after:
            # Los iniciales también están ahí, en la escena en la que los eliges: eso no son objetos del suelo
            x, y = GFPack(a), GFPack(b)
            add("items", sum(x.read(n) != y.read(n) for n in y.table_names("AreaNameHashTable.tbl")
                             if n != "a_0101.bin" and n in y))
        else:
            add(files.get(rel) or folders.get(rel.rsplit("/", 1)[0]) or "other")
    return found


def read_pack(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as z:
        return {n[len("romfs/"):]: z.read(n) for n in z.namelist() if n.startswith("romfs/")}


def write_pack(out: Path, files: dict[str, bytes], title_id: str):
    """Guarda el mod en un solo archivo (zip): romfs/… listo para Ryujinx."""
    tmp = out.with_suffix(out.suffix + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mod.json", json.dumps({"title_id": title_id}))
        for rel, data in sorted(files.items()):
            z.writestr("romfs/" + rel, data)
    tmp.replace(out)


def pack_title_id(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            return json.loads(z.read("mod.json"))["title_id"]
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return ""


TM_MOVES: list[int] = DATA.get("tm", [])
TR_MOVES: list[int] = DATA.get("tr", [])

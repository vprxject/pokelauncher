"""El panel en Switch: partidas, memoria de Ryujinx y exportar el equipo."""
import base64
import struct
from datetime import datetime, timezone

import pytest

import fake67
import fake89 as F
from pokedex import pkhex, switch
from pokedex.panel import export, games, live89, pkm67, pkm89 as P, state, watcher

KEYS = tuple(F.FILES)
GAME, KIND = P.GAMES["shield"], P.EB


# --- la partida
@pytest.mark.parametrize("key", KEYS)
def test_reads_what_pkhex_wrote(key):
    snap, _ = P.read_save(F.save(key), key)
    who = {m.ref: m for m in snap.party}
    assert {r: (m.nick, m.level) for r, m in who.items()} == {
        "01020304": ("Brasa", 23), "DEADBEEF": ("", 22), "7F000001": ("Ñandú", 5)}
    assert who["DEADBEEF"].hp == 0 < who["7F000001"].hp
    assert {"CAFE0001", "CAFE0003"} <= {m.ref for m in snap.boxes} and snap.trainer


def test_a_game_does_not_take_the_save_of_another():
    for key in KEYS:
        for other in P.GAMES:
            if other != key:
                assert P.read_save(F.save(key), other) is None


def test_a_damaged_save_is_left_alone():
    data = bytearray(F.save("shield"))
    data[500] ^= 1
    assert P.read_save(bytes(data), "shield") is None
    for rubbish in (b"", b"\0" * 5000, F.save("shield")[:-1]):
        assert P.read_save(rubbish, "shield") is None


def test_every_game_has_gyms_that_match():
    for key in P.GAMES:
        gyms = games.gyms(key)
        caps = [g["limite"] for g in gyms]
        assert games.known(key) and caps == sorted(caps) and all(caps)


def test_badges_never_count_too_many():
    assert [P.badges(n) for n in (0, 1, 2, 4, 5, 8, 0b1111, 0xFF)] == [0, 1, 2, 4, 5, 8, 4, 8]
    assert P.badges(3) == 2 and P.badges(7) == 3


def shield_facts(badges, fame, began=(2026, 12, 26)):
    return {"medallas": bytes([badges]) + bytes(7), "salón": struct.pack("<q", int(fame.timestamp())),
            "tarjeta": bytes(368) + struct.pack("<HBB", *began) + bytes(92)}


def test_the_league_is_not_won_on_the_first_day():
    """El juego escribe la fecha del Hall de la Fama al empezar la partida."""
    first = datetime(2026, 12, 26, 12, 19, 34, tzinfo=timezone.utc)
    assert not any(P.progress(shield_facts(0, first), "shield").values())
    later = datetime(2027, 2, 1, tzinfo=timezone.utc)
    assert P.progress(shield_facts(7, later), "shield")[8] is False
    assert 8 not in P.progress(shield_facts(8, first), "shield")          # no está claro: a mano
    assert P.progress(shield_facts(8, later), "shield")[8] is True


@pytest.mark.parametrize("key", ("letsgopikachu", "brilliantdiamond", "scarlet"))
def test_no_league_without_every_badge(key):
    if key == "scarlet":
        facts = {**{f"gimnasio{i}": bytes([1]) for i in range(8)}, "liga": b"\2"}
    else:
        facts = {"sistema": bytes(b"\xff" * 4000)} if key == "letsgopikachu" else \
            {"sistema": struct.pack("<I", 1) * 1000}
        assert P.progress(facts, key)[8]
        data = bytearray(facts["sistema"])
        data[140 >> 3 if key == "letsgopikachu" else 4 * 124] = 0
        facts = {"sistema": bytes(data)}
    assert P.progress(facts, key)[8] is False


def test_finds_the_save_of_that_game(tmp_path):
    exe = tmp_path / "Ryujinx.exe"
    (tmp_path / "portable").mkdir()
    root = switch.save_dir(exe)
    for name, title in (("1", 0x0100ABF008968000), ("2", 0x01008DB008C2C000), ("3", 0)):
        for sub in ("0", "1"):
            (root / name / sub).mkdir(parents=True)
            (root / name / sub / "main").write_bytes(b"x")
        if title:
            (root / name / "ExtraData0").write_bytes(struct.pack("<Q", title).ljust(512, b"\0"))
    assert switch.game_saves(exe, "01008DB008C2C000") == [root / "2"]
    assert switch.game_saves(exe, "0100000000010000") == [root / "3"]      # la que no dice de quién es
    assert switch.game_saves(tmp_path / "otro" / "Ryujinx.exe", "01008DB008C2C000") == []
    assert watcher.SaveFile([root / "2"], "shield").find() == root / "2" / "0" / "main"


# --- la memoria de Ryujinx
BASE, SIZE = 0x7000_0000_0000, 64 << 20
SPOT = (0x100_0000, 0x180_0000)                       # equipo y cajas, dentro del bloque


class Ram:
    """El bloque de memoria del juego, visto dos veces como en Ryujinx."""

    def __init__(self):
        self.data, self.touched, self.looked = bytearray(SIZE), None, 0

    def map(self):
        for i, first in enumerate((BASE - (8 << 30), BASE)):
            yield first, first, SIZE, 0x1000, 4 if i else 2, 0x40000
            yield first + SIZE, 0, 1 << 20, 0x10000, 1, 0
        yield BASE + (100 << 30), BASE + (100 << 30), 1 << 20, 0x1000, 4, 0x20000

    def in_use(self, _at, pages):
        return None if self.touched is None else bytes(
            (_at - (BASE if _at >= BASE else BASE - (8 << 30))) // 4096 + i in self.touched for i in range(pages))

    def read(self, at, size):
        at -= BASE
        return bytes(self.data[at:at + size]) if 0 <= at <= SIZE - size else b""

    def chunks(self, at, size, step, extra):
        for off in range(0, size, step):
            self.looked += min(step, size - off)
            yield off, bytes(self.data[at - BASE + off:at - BASE + min(size, off + step) + extra])

    def put(self, at, raw):
        self.data[at:at + len(raw)] = raw


@pytest.fixture
def ram(monkeypatch):
    return Ram()


def reader(ram, key="shield", **kw):
    t = iter(range(1, 100_000))
    live = live89.LiveSwitch(ram, P.GAMES[key], key, clock=lambda: next(t), **kw)
    live.know(*P.read_save(F.save(key), key))
    return live


def search(live):
    live.scan()
    while live._pass:
        live.scan()


def team(key="shield"):
    k, raw = P.GAMES[key].kind, P.open_save(F.save(key), key)[0].party
    mons = [raw[i:i + k.party] for i in range(0, len(raw), k.party)]
    mons = [m for m in mons if P.mon(m, k)]
    return sorted(mons, key=lambda m: "01020304 DEADBEEF 7F000001".index(P.ref_of(m)))


def place(ram, at, mons, k=KIND, stride=None):
    stride = stride or k.party
    out = bytearray(6 * stride + 1)
    for i, m in enumerate(mons):
        out[i * stride:i * stride + k.party] = m
    if stride == k.party:
        out[-1] = len(mons)
    ram.put(at, out)


@pytest.mark.parametrize("key", KEYS)
def test_finds_the_team_wherever_it_is(ram, key):
    live, k, mons = reader(ram, key), P.GAMES[key].kind, team(key)
    search(live)
    assert live.read() is None                                  # aún en la pantalla de título
    place(ram, 0x123_4560, mons, k)
    search(live)
    assert [m.level for m in live.read().party] == [23, 22, 5]
    place(ram, 0x123_4560, [F.change(mons[0], k, level=24, hp=0), *mons[1:]], k)
    assert (live.read().party[0].level, live.read().party[0].hp) == (24, 0)
    place(ram, 0x123_4560, [*mons, F.change(mons[2], k, ref=0x55, level=9, hp=3)], k)
    assert [m.ref for m in live.read().party][3] == "00000055"


def test_known_place_needs_no_search(ram):
    place(ram, SPOT[0], team())
    apart(ram, team())
    live = reader(ram, spot={"equipo": [SPOT[0], KIND.party], "huecos": [[APART, GAP]]})
    live.scan()
    assert len(live.read().party) == 3 and live.direct and ram.looked <= 2 * live89.CHUNK
    assert live.spot["equipo"] == [SPOT[0], KIND.party]


def test_only_looks_at_memory_the_game_uses(ram):
    place(ram, 0x123_4000, team())
    ram.touched = {0x1234, 0x1235}
    live = reader(ram)
    search(live)
    assert live.read() and ram.looked == 0x2000


def test_battle_copy_tells_health_but_not_who_travels(ram):
    mons = team()
    place(ram, SPOT[0], mons)
    place(ram, 0x200_0000, mons[:2], stride=0x200)
    live = reader(ram, spot={"equipo": [SPOT[0], KIND.party]})
    search(live)
    live.read()
    assert len(live.tables) == 2
    place(ram, 0x200_0000, [F.change(mons[0], KIND, hp=1), mons[1]], stride=0x200)
    snap = live.read()
    assert snap.party[0].hp == 1 and len(snap.party) == 3
    ram.put(0x200_0000, bytes(range(256)) * 8)                  # acaba y ese sitio se reutiliza
    for _ in range(live89.MISSES + 1):
        assert len(live.read().party) == 3
    assert len(live.tables) == 1


def test_loose_pokemon_still_tell_their_level(ram):
    mons = team("scarlet")
    k = P.EP
    for i, m in enumerate(mons):
        ram.put(0x50_0000 + i * 0x9000, m)
    live = reader(ram, "scarlet")
    search(live)
    assert live.read() is None and len(live.copies) == 3        # nada nuevo respecto a lo guardado
    ram.put(0x50_0000, F.change(mons[0], k, level=30, hp=4))
    snap = live.read()
    assert (snap.party[0].level, len(snap.party)) == (30, 3) and not live.direct


def test_half_written_team_is_ignored(ram):
    place(ram, SPOT[0], team())
    live = reader(ram)
    search(live)
    live.read()
    ram.data[SPOT[0] + KIND.party + 50] ^= 0xFF
    assert len(live.read().party) == 3


def test_boxes_and_badges_live(ram):
    save = P.open_save(F.save("shield"), "shield")[0]
    place(ram, SPOT[0], team())
    ram.put(SPOT[1], save.box)
    misc = bytes(save.facts["medallas"])
    ram.put(0x90_0000, misc)
    live = reader(ram, spot={"equipo": [SPOT[0], KIND.party], "cajas": SPOT[1], "medallas": 0x90_0000})
    live.scan()
    snap = live.read()
    assert live.boxes and live.badges and snap.boxes is None and snap.done is None
    ram.data[0x90_0000] += 1
    assert sum(live.read().done.values()) == P.badges(misc[0]) + 1
    ram.put(SPOT[1] + 20 * GAME.slot, F.change(team()[2], KIND, ref=0x77, level=12))
    seen = [live.read().boxes for _ in range(live89.BOX_EVERY)][-1]
    assert [(m.ref, m.level) for m in seen] == [("00000077", 12)]


def test_a_game_just_started_is_followed_too(ram):
    """Un Pokémon, cero medallas y las cajas vacías: casi no hay nada por lo que reconocerlo."""
    save = P.open_save(F.save("shield"), "shield")[0]
    empty = bytes(8) + bytes(range(1, 256)) + bytes(GAME.slot - 263)
    save.box = empty * (GAME.boxes * P.BOX_SLOTS)
    misc = bytearray(540)
    misc[4:6], misc[live89.MARK:live89.MARK + 8] = b"\x34\x80", b"\xff" * 8
    save.facts = {**save.facts, "medallas": bytes(misc)}
    snap = P.read_save(F.save("shield"), "shield")[0]
    snap.party, snap.boxes = snap.party[:1], []
    live = live89.LiveSwitch(ram, GAME, "shield")
    live.know(snap, save)
    place(ram, 0x123_4560, team()[:1])
    ram.put(0x180_0000, save.box)
    ram.put(0x90_0000, misc)
    search(live)
    assert list(live.boxes) == [BASE + 0x180_0000] and live.badges[0] == BASE + 0x90_0000
    ram.data[0x90_0000] = 1
    ram.put(0x180_0000, F.change(team()[2], KIND, ref=0x77, level=4))
    place(ram, 0x123_4560, team()[:2])
    seen = [live.read() for _ in range(live89.BOX_EVERY)][-1]
    assert len(seen.party) == 2 and sum(seen.done.values()) == 1 and [m.level for m in seen.boxes] == [4]


# Como lo tiene el juego: el equipo de la partida, que solo cambia al guardar, y el de verdad, en
# seis huecos sueltos con otras cosas en medio
APART, GAP = 0x210_0000, 0x2C0


def apart(ram, mons, at=APART, gap=GAP, k=KIND, gaps=None):
    empty = bytes(8) + pkm67._crypt(bytes(k.stored - 8), 0)
    for i in range(6):
        where = at + (gaps[i] if gaps else i * gap)
        ram.put(where - 0x20, struct.pack("<4Q", 0x71_0000_1234, 1, where, 0x158))
        ram.put(where, mons[i][:k.stored] if i < len(mons) else empty)
        ram.put(where + k.stored + 0x20, mons[i][k.stored:k.party] if i < len(mons) else bytes(16))


def ball(raw, k=KIND, n=4, owner=None):
    d = bytearray(P.opened(raw, k))
    d[k.ball] = n
    if owner:
        struct.pack_into("<I", d, 12, owner)
    check = sum(struct.unpack_from(f"<{(k.stored - 8) // 2}H", d, 8)) & 0xFFFF
    struct.pack_into("<H", d, 6, check)
    return bytes(d)                                              # abierto: también vale así


def alone(ram, key="shield", **kw):
    """Una partida con uno solo en el equipo, como la de quien acaba de empezar."""
    k, mons = P.GAMES[key].kind, team(key)
    mons = [ball(m, k) for m in mons]
    snap, save = P.read_save(F.save(key), key)
    snap.party = [m for m in snap.party if m.ref == "01020304"]
    t = iter(range(1, 100_000))
    live = live89.LiveSwitch(ram, P.GAMES[key], key, clock=lambda: next(t), **kw)
    live.know(snap, save)
    return live, mons, k


def refs(live, times=1):
    return [m.ref for m in [live.read() for _ in range(times)][-1].party]


@pytest.mark.parametrize("key", KEYS)
def test_a_capture_shows_before_saving(ram, key):
    live, mons, k = alone(ram, key)
    place(ram, 0x123_4560, mons[:1], k)                          # el de la partida: no se mueve
    apart(ram, mons[:1], k=k)
    search(live)
    assert refs(live) == ["01020304"] and live.direct
    apart(ram, mons[:2], k=k)
    assert refs(live) == ["01020304", "DEADBEEF"]
    apart(ram, [F.change(mons[0], k, level=24), *mons[1:]], k=k)
    snap = live.read()
    assert [m.level for m in snap.party] == [24, 22, 5]
    if k.hp < k.stored:
        apart(ram, [F.change(mons[0], k, level=24, hp=0), *mons[1:]], k=k)
        assert live.read().party[0].hp == 0


def test_captured_while_still_looking(ram):
    live, mons, k = alone(ram)
    place(ram, SPOT[0], mons[:1])
    apart(ram, [F.change(mons[0], k, level=25), mons[1]])
    search(live)
    assert refs(live) == ["01020304", "DEADBEEF"] and live.read().party[0].level == 25
    assert live.spot["equipo"] == [SPOT[0], KIND.party]
    live.scan()                                                  # el de la partida, aún atrasado, no lo quita
    assert refs(live, 30) == ["01020304", "DEADBEEF"]


def test_a_capture_shows_even_if_the_team_is_scattered(ram):
    live, mons, k = alone(ram)
    gaps = [0, 0x900, 0x1390, 0x1A08, 0x3000, 0x4448]
    place(ram, SPOT[0], mons[:1])
    apart(ram, mons[:1], gaps=gaps)
    search(live)
    wild = ball(F.change(mons[2], k, ref=0x99), n=0)
    ram.put(APART + 0x5000, wild)                                # salvaje: aún no es tuyo
    ram.put(APART + 0x5800, ball(F.change(mons[2], k, ref=0x98), owner=7))
    assert refs(live, 40) == ["01020304"]
    apart(ram, mons[:2], gaps=gaps)
    assert refs(live, 40) == ["01020304", "DEADBEEF"]


def test_battle_copy_that_vanishes_does_not_empty_the_team(ram):
    live, mons, k = alone(ram)
    apart(ram, mons[:1])
    apart(ram, mons[:1], at=APART + 0x4_0000)
    search(live)
    assert len([t for t in live.tables.values() if t.apart]) == 2
    apart(ram, mons[:2])
    assert refs(live) == ["01020304", "DEADBEEF"]
    apart(ram, [], at=APART + 0x4_0000)
    assert refs(live, 40) == ["01020304", "DEADBEEF"]
    apart(ram, mons[1:2])                                        # y este sí se va
    assert refs(live, 3) == ["01020304", "DEADBEEF"]
    assert refs(live, 40) == ["DEADBEEF"]


def test_sent_to_the_pc_leaves_the_team(ram):
    live, mons, k = alone(ram, spot={"cajas": SPOT[1]})
    ram.put(SPOT[1], live.save.box)
    apart(ram, mons[:2])
    search(live)
    assert refs(live) == ["01020304", "DEADBEEF"]
    ram.put(SPOT[1] + 40 * GAME.slot, mons[1])
    assert refs(live, 2 * live89.BOX_EVERY) == ["01020304"]


def test_a_capture_seen_only_when_saving_is_looked_into(ram):
    live, mons, k = alone(ram)
    place(ram, SPOT[0], mons[:1])
    search(live)
    live.read()
    place(ram, SPOT[0], mons[:2])
    apart(ram, mons[:2])
    snap, save = P.read_save(F.save("shield"), "shield")
    snap.party = [m for m in snap.party if m.ref != "7F000001"]
    live.know(snap, save)
    assert live.hurry
    search(live)
    assert live.dump and live.direct and any("huecos del equipo" in x for x in live.log)
    assert live.spot["huecos"] == [[APART, GAP]]


# El combate: una ficha por Pokémon, dos veces (lo calculado y lo que se ve)
CARDS = (0x230_0000, 0x231_0000)


def card(raw, k, hp=None, top=None, exp=None, order="tml"):
    d = P.opened(raw, k)
    exp = exp or struct.unpack_from("<I", d, 0x10)[0]
    m = P.mon(raw, k)
    hp, top = m.hp if hp is None else hp, top or m.max_hp
    species = struct.unpack_from("<H", d, 8)[0]
    head = struct.pack("<IHHH", exp, species, top, hp) if order == "tml" else \
        struct.pack("<HHHHI", species, 0, hp, top, exp)
    return struct.pack("<2Q", 0x71_0000_4321, 0x71_0000_9999) + head + bytes(6) + bytes([m.level])


def fight(ram, mons, k=KIND, places=CARDS, order="tml", **changed):
    for at in places:
        for i, m in enumerate(mons):
            ram.put(at + i * 0x7A0, card(m, k, order=order, **(changed if i == 0 else {})))


def in_game(ram, key="shield", **kw):
    """Tres en el equipo, ya encontrados, sin combate."""
    k, mons = P.GAMES[key].kind, team(key)
    live = reader(ram, key, **kw)
    place(ram, 0x123_4560, mons, k)
    apart(ram, mons, k=k)
    search(live)
    live.read()
    return live, mons, k


def turn(live, ram, mons, k, **changed):
    """El juego calcula el turno y segundos después lo enseña. El panel no se adelanta."""
    was = live.read().party
    fight(ram, mons, k, places=CARDS[:1], **changed)
    for _ in range(12):
        assert live.read().party == was
    fight(ram, mons, k, **changed)
    assert live.read().party[0].hp == changed["hp"]


def hp(live, times=1):
    return [live.read() for _ in range(times)][-1].party[0].hp


@pytest.mark.parametrize("key", KEYS)
def test_a_death_shows_during_the_fight(ram, key):
    live, mons, k = in_game(ram, key)
    who = P.mon(mons[0], k)
    fight(ram, mons, k)
    live.scan()
    search(live)                                                 # la primera vez hay que encontrarlas
    assert live.read().party[0].hp in (who.hp, None) and live.spot["combate"]
    turn(live, ram, mons, k, hp=0)
    now = live.read().party
    assert [m.ref for m in now] == ["01020304", "DEADBEEF", "7F000001"] and now[2].hp != 0
    turn(live, ram, mons, k, hp=9, exp=F._curve(int(games.growth()[who.dex]))[24])
    assert (live.read().party[0].level, live.read().party[0].hp) == (25, 9)


def test_looks_for_the_cards_as_soon_as_a_fight_starts(ram):
    live, mons, k = in_game(ram, spot={"huecos": [[0x220_0000, 0x7A0]]})
    apart(ram, mons, at=0x220_0000, gap=0x7A0)
    live.read()
    assert live.hurry and len([t for t in live.tables.values() if t.apart]) == 2


def test_the_next_fight_is_seen_from_the_start(ram):
    live, mons, k = in_game(ram, spot={"combate": [CARDS[0] + 20, CARDS[1] + 20]})
    fight(ram, mons, k)
    before = hp(live)
    turn(live, ram, mons, k, hp=0)
    assert 0 <= live.spot["pantalla"] - CARDS[1] < 6 * 0x7A0
    for at in CARDS:
        ram.put(at, bytes(range(1, 255)) * 24)                   # acaba, y el equipo se pone al día
    apart(ram, [F.change(mons[0], k, hp=0), *mons[1:]])
    assert hp(live, 3) == 0
    apart(ram, mons)                                             # curado
    assert hp(live, 3) == before
    fight(ram, mons, k)
    turn(live, ram, mons, k, hp=7)


def test_without_the_screen_it_waits_for_the_next_turn(ram):
    """Solo se ve el grupo de los cálculos, como en el primer Escudo real."""
    live, mons, k = in_game(ram, spot={"combate": [CARDS[0] + 20]})
    fight(ram, mons, k, places=CARDS[:1])
    before = hp(live)
    fight(ram, mons, k, places=CARDS[:1], hp=0)
    assert hp(live, 20) == before
    ram.put(CARDS[0] + 2 * 0x7A0, card(mons[2], k, hp=1))        # el turno siguiente
    snap = live.read()
    assert snap.party[0].hp == 0 and snap.party[2].hp != 1


def test_without_the_screen_the_end_of_the_fight_tells(ram):
    live, mons, k = in_game(ram, spot={"combate": [CARDS[0] + 20]})
    fight(ram, mons, k, places=CARDS[:1])
    before = hp(live)
    fight(ram, mons, k, places=CARDS[:1], hp=0)
    assert hp(live, 20) == before
    apart(ram, [F.change(mons[0], k, hp=0), *mons[1:]])
    assert hp(live) == 0


def test_a_change_is_not_kept_forever(ram):
    live, mons, k = in_game(ram, spot={"combate": [CARDS[0] + 20, CARDS[1] + 20]})
    fight(ram, mons, k)
    live.read()
    fight(ram, mons, k, places=CARDS[:1], hp=0)
    assert hp(live, 60) == 0


def test_healing_back_does_not_confuse_the_screen(ram):
    live, mons, k = in_game(ram, spot={"combate": [CARDS[0] + 20, CARDS[1] + 20]})
    fight(ram, mons, k)
    live.read()
    for n in (12, 3, 12, 3):
        turn(live, ram, mons, k, hp=n)
    assert 0 <= live.spot["pantalla"] - CARDS[1] < 6 * 0x7A0


def test_the_team_kept_next_to_the_cards_gets_ahead_too(ram):
    """En Escudo cada ficha va pegada a una copia del Pokémon."""
    live, mons, k = in_game(ram, spot={"combate": [CARDS[0] + 20], "huecos": [[CARDS[0] + 0x4FC, 0x7A0]]})
    apart(ram, mons, at=CARDS[0] + 0x4FC, gap=0x7A0)
    fight(ram, mons, k, places=CARDS[:1])
    before = hp(live, 2)
    dead = [F.change(mons[0], k, hp=0), *mons[1:]]
    apart(ram, dead, at=CARDS[0] + 0x4FC, gap=0x7A0)
    fight(ram, mons, k, places=CARDS[:1], hp=0)
    assert hp(live, 20) == before


def test_leftovers_of_another_fight_do_not_kill_anyone(ram):
    live, mons, k = in_game(ram)
    before = hp(live)
    fight(ram, mons, k, places=[CARDS[0]], hp=0)
    live.scan()
    search(live)
    assert hp(live, 40) == before
    fight(ram, mons, k, places=[CARDS[0] + 0x3000])              # empieza otro al lado
    live.read()
    ram.put(CARDS[0] + 0x3000 + 0x7A0 * 2, card(mons[2], k, hp=1))
    assert hp(live, 100) == before and live.read().party[2].hp == 1


def test_cards_with_the_data_in_another_order(ram):
    k, mons = KIND, team()
    mons[0] = F.change(mons[0], k, hp=33)
    live = reader(ram, spot={"combate": [CARDS[0] + 16]})
    place(ram, 0x123_4560, mons)
    apart(ram, mons)
    search(live)
    live.read()
    fight(ram, mons, order="otro")
    live.read()
    assert any("otra forma" in x for x in live.log)
    fight(ram, mons, order="otro", hp=0)
    assert hp(live, 60) == 0


def test_a_fight_missed_leaves_what_is_needed_to_find_it(ram):
    live, mons, k = in_game(ram)
    apart(ram, [F.change(mons[0], k, hp=0), *mons[1:]])
    assert hp(live) == 0 and live.dump and live.hurry


def test_the_table_of_the_translator_is_not_game_memory():
    huge = [(1 << 40, 1 << 40, 1 << 39, 0x1000, 4, 0x40000)]
    assert live89.find_blocks(huge) == []


# --- exportar
def run_with(*mons):
    run = state.Run(state.new_state("j", "sun", "Prueba", "3ds"))
    for m in mons:
        run.apply({"tipo": "entra", **m})
    return run


def test_exports_what_is_in_the_game_now(monkeypatch):
    asked = []
    monkeypatch.setattr(pkhex, "showdown", lambda ask: asked.append(ask) or [
        {"ref": "01020304", "text": "A"}, {"ref": "7F000001", "text": "B"}])
    party = P.read_save(F.save("shield"), "shield")[0].party
    text, origin, _ = export.team("shield", party, None, run_with().s)
    assert (text, origin) == ("A\n\nB\n", export.NOW)
    assert asked[0]["context"] == "8" and base64.b64decode(asked[0]["mons"][0]) == team()[0]
    party = pkm67.read_save(fake67.save("sun"), "sun").party
    export.team("sun", party, None, run_with().s)
    assert asked[1]["context"] == "7" and len(base64.b64decode(asked[1]["mons"][0])) == pkm67.STORED


def test_exports_the_save_and_says_so(monkeypatch, tmp_path):
    (tmp_path / "main").write_bytes(b"x")
    monkeypatch.setattr(pkhex, "showdown", lambda ask: [{"ref": "", "text": "A"}])
    got = export.team("sun", [], tmp_path / "main", run_with().s)
    assert got[1] == export.SAVED and "guardado" in export.message(*got)


def test_exports_what_you_wrote_when_nothing_can_be_read(monkeypatch, tmp_path):
    def broken(_ask):
        raise pkhex.PKHeXError("no")
    monkeypatch.setattr(pkhex, "showdown", broken)
    run = run_with({"especie": 25, "mote": "Tru(e)no", "nivel": 22}, {"especie": 29, "nivel": 9},
                   {"especie": 984, "nivel": 50, "variocolor": True}, {"especie": 1, "nivel": 3})
    run.apply({"tipo": "cae", "pokemon": run.s["equipo"][3]["id"]})
    (tmp_path / "main").write_bytes(b"x")
    got = export.team(None, [], tmp_path / "main", run.s)
    assert got[1] == export.NOTED and got[0] == (
        "Tru e no (Pikachu)\nLevel: 22\n\nNidoran-F\nLevel: 9\n\nGreat Tusk\nLevel: 50\nShiny: Yes\n")
    assert export.message(*export.team(None, [], None, run_with().s)).startswith("No hay nadie")


def test_the_dead_are_not_exported(monkeypatch):
    sent = []
    monkeypatch.setattr(pkhex, "showdown", lambda ask: sent.append(ask) or [{"ref": "X", "text": "A"}])
    party = P.read_save(F.save("shield"), "shield")[0].party
    export.team("shield", party, None, {**run_with().s, "cementerio": [{"ref": "DEADBEEF"}]})
    assert len(sent[0]["mons"]) == 2

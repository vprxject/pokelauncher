"""El panel que se rellena solo: leer partidas y memoria de 3DS, y pasarlo al locke."""
import struct

import pytest

import fake67 as F
from pokedex.panel import games, live67, pkm67 as P, state, sync, watcher

KEYS = ("x", "omegaruby", "sun", "ultrasun")


def new_run(key="sun"):
    return state.Run(state.new_state("j", key, "Prueba", "3ds"))


def names(run, where="equipo"):
    return [state.name_of(m) for m in run.s[where]]


# --- leer la partida
@pytest.mark.parametrize("key", KEYS)
def test_reads_what_pkhex_wrote(key):
    snap = P.read_save(F.save(key), key)
    first = 725 if P.LAYOUTS[key].gen == 7 else 654
    assert [(m.dex, m.nick, m.level, m.hp) for m in snap.party] == [
        (first, "Brasa", 23, snap.party[0].max_hp), (25, "", 22, 0), (129, "Ñandú", 5, 17)]
    assert [(m.dex, m.nick, m.level, m.egg) for m in snap.boxes] == [
        (50, "Topo", 21, False), (19, "Rata", 100, False), (1, "", 1, True)]
    assert snap.trainer == 0x12345678 and all(m.place for m in snap.party + snap.boxes)
    done = [g["nombre"] for i, g in enumerate(games.gyms(key)) if snap.done[i]] \
        if P.LAYOUTS[key].gen == 7 else [i for i, on in snap.done.items() if on]
    assert done == (["Liam", "Nereida"] if P.LAYOUTS[key].gen == 7 else [0, 2])


def test_every_known_game_has_gyms():
    for key in P.LAYOUTS:
        gyms = games.gyms(key)
        assert games.known(key) and gyms[-1]["tipo"] == "liga"
        caps = [g["limite"] for g in gyms]
        assert caps == sorted(caps) and all(caps)
        if P.LAYOUTS[key].gen == 7:
            assert len({g["cristal"] for g in gyms[:-1]}) == len(gyms) - 1


@pytest.mark.parametrize("data", [b"", b"\0" * 0x6BE00, b"\xff" * 0x6BE00, b"x" * 100])
def test_rubbish_is_not_a_save(data):
    assert P.read_save(data, "sun") is None and P.read_save(data, "firered") is None


def test_a_broken_pokemon_is_noticed():
    raw = bytearray(F.team(F.save("sun"), "sun")[0])
    raw[60] ^= 1
    assert P.mon(bytes(raw[:P.STORED])) is None


def test_levels_at_the_edges():
    for dex in (25, 129, 143, 285, 313, 252):
        curve = P._curve(int(games.growth()[dex]))
        assert [P.level_of(dex, e) for e in (0, curve[49] - 1, curve[49], curve[99], 9_999_999)] \
            == [1, 49, 50, 100, 100]


# --- pasarlo al locke
def snap_of(key="sun", mons=None, **kw):
    data = F.save(key)
    snap = P.read_save(F.with_team(data, key, mons) if mons else data, key)
    for k, v in kw.items():
        setattr(snap, k, v)
    return snap


def test_first_time_fills_everything_in_one_go():
    run, told = new_run(), []
    run.listeners.append(told.append)
    assert sync.Sync(run).take(snap_of()) == sync.OK
    assert names(run) == ["Brasa", "Pikachu", "Ñandú"] and names(run, "reserva") == ["Topo", "Rata"]
    assert len(told) == 1 and told[0]["tipo"] == "configuracion"
    assert len(run.medals) == 11 and run.next_gym()[1]["nombre"] == "Kaudan"
    assert {c["ruta"] for c in run.s["capturas"]} >= {"Ruta 3", "Ruta 2"}
    assert len(run.s["dudas"]) == 1                      # uno estaba a cero


def test_level_evolution_and_fall():
    run = new_run()
    s = sync.Sync(run)
    a, b, c = F.team(F.save("sun"), "sun")
    b = F.change(b, hp=20)
    s.take(snap_of(mons=[a, b, c]))
    s.take(snap_of(mons=[F.change(a, level=24), b, c]))
    assert run.s["equipo"][0]["nivel"]["valor"] == 24 and "sube al nivel 24" in run.s["ultimo"]["texto"]
    s.take(snap_of(mons=[a, F.change(b, dex=26), c]))
    assert names(run)[1] == "Raichu"
    s.take(snap_of(mons=[a, b, F.change(c, hp=0)]))
    assert run.s["dudas"] == [run.s["equipo"][2]["id"]] and run.lives == 5
    s.take(snap_of(mons=[a, b, c]))                       # lo cura: la pregunta sigue
    assert len(run.s["dudas"]) == 1
    run.apply({"tipo": "cae", "pokemon": run.s["dudas"][0]})
    assert run.lives == 4
    s.take(snap_of(mons=[a, b, c]))
    assert run.lives == 4 and len(run.s["equipo"]) == 3 and not run.s["dudas"]
    s.take(snap_of(mons=[a, b]))                          # lo dejas en el PC: ya no ocupa hueco
    assert len(run.s["equipo"]) == 2 and len(run.s["cementerio"]) == 1
    s.take(snap_of(mons=[a, b, c]))
    back = run.s["equipo"][2]                             # y si lo sacas, sale, pero no resucita
    assert back["estado"]["valor"] == "caido" and run.lives == 4 and len(run.s["cementerio"]) == 1
    run.apply({"tipo": "quita", "pokemon": back["id"]})
    s.take(snap_of(mons=[a, b, c]))
    assert len(run.s["equipo"]) == 2                      # si lo quitas tú, no vuelve a salir


def test_nothing_new_changes_nothing():
    run = new_run()
    s = sync.Sync(run)
    s.take(snap_of())
    before, told = run.s["cambiado"], []
    run.listeners.append(told.append)
    s.take(snap_of())
    assert not told and run.s["cambiado"] == before


def test_deposit_withdraw_and_order():
    run = new_run()
    s = sync.Sync(run)
    a, b, c = F.team(F.save("sun"), "sun")
    s.take(snap_of(mons=[a, b, c]))
    ids = [m["id"] for m in run.s["equipo"]]
    s.take(snap_of(mons=[c, a]))
    assert [m["id"] for m in run.s["equipo"]] == [ids[2], ids[0]] and ids[1] in \
        [m["id"] for m in run.s["reserva"]]
    s.take(snap_of(mons=[c, a, b]))
    assert [m["id"] for m in run.s["equipo"]] == [ids[2], ids[0], ids[1]]


def test_what_you_wrote_by_hand_is_recognised():
    run = new_run()
    run.apply({"tipo": "entra", "especie": 725, "mote": "brasa", "nivel": 20})
    run.apply({"tipo": "entra", "especie": 25, "nivel": 20})
    run.apply({"tipo": "entra", "especie": 150, "nivel": 70})
    ids = [m["id"] for m in run.s["equipo"]]
    sync.Sync(run).take(snap_of())
    assert [m["id"] for m in run.s["equipo"]][:2] == ids[:2]
    assert run.s["equipo"][0]["nivel"]["valor"] == 23
    assert ids[2] in [m["id"] for m in run.s["equipo"]]   # el que no está en el juego no se toca


def test_a_full_team_by_hand_makes_room():
    run = new_run()
    for dex in (150, 151, 144, 145, 146, 143):
        run.apply({"tipo": "entra", "especie": dex, "nivel": 50})
    sync.Sync(run).take(snap_of())
    assert names(run)[:3] == ["Brasa", "Pikachu", "Ñandú"] and len(run.s["equipo"]) == 6
    assert len(run.s["reserva"]) == 3 + 2


def test_corrections_win():
    run = new_run()
    s = sync.Sync(run)
    a, b, c = F.team(F.save("sun"), "sun")
    s.take(snap_of())
    m = run.s["equipo"][0]
    run.apply({"tipo": "datos", "pokemon": m["id"], "nivel": 40})
    s.take(snap_of(mons=[F.change(a, level=25), b, c]))
    assert run.s["equipo"][0]["nivel"]["valor"] == 40
    run.apply({"tipo": "soltar"})
    assert run.s["equipo"][0]["nivel"]["valor"] == 25
    run.apply({"tipo": "quita", "pokemon": m["id"]})
    s.take(snap_of(mons=[F.change(a, level=26), b, c]))
    assert "Brasa" not in names(run)                      # lo has quitado tú
    s.take(snap_of(mons=[b, c]))
    s.take(snap_of(mons=[a, b, c]))
    assert "Brasa" in names(run)                          # salió y ha vuelto a entrar en el juego


def test_undoing_an_automatic_medal_sticks():
    run = new_run()
    s = sync.Sync(run)
    first = snap_of()
    first.done = {0: False}
    s.take(first)
    s.take(snap_of(done={0: True}))
    assert run.next_gym()[0] == 1
    run.undo()
    s.take(snap_of(done={0: True}))
    assert run.next_gym()[0] == 0


def test_changed_gym_list_only_gets_the_ones_that_match():
    run = new_run()
    run.edit(lambda s: s["gimnasios"].pop(0))
    sync.Sync(run).take(snap_of())
    assert not any(g["conseguido"]["valor"] for g in run.s["gimnasios"][:3])


def test_another_trainer_is_not_mixed():
    run = new_run()
    s = sync.Sync(run)
    s.take(snap_of())
    others = [F.change(m, owner=99, ref=500 + i) for i, m in enumerate(F.team(F.save("sun"), "sun"))]
    before = names(run)
    assert s.take(snap_of(mons=others, trainer=99)) == sync.OTHER and names(run) == before
    s.use_this()
    assert s.take(snap_of(mons=others, trainer=99)) == sync.OK


def test_new_try_waits_for_a_new_game(tmp_path, monkeypatch):
    from pokedex.panel import store
    monkeypatch.setattr(store, "PANEL_DIR", tmp_path)
    run = store._add(tmp_path / "j" / "a.json", state.new_state("j", "sun", "Prueba", "3ds"))
    sync.Sync(run).take(snap_of())
    again = store.next_try(run)
    s = sync.Sync(again)
    assert s.take(snap_of()) == sync.WAIT and not again.s["equipo"]
    new = [F.change(F.team(F.save("sun"), "sun")[0], owner=7, ref=77)]
    assert s.take(snap_of(mons=new, trainer=7, boxes=[])) == sync.OK and len(again.s["equipo"]) == 1
    s = sync.Sync(store.next_try(again))
    s.take(snap_of(mons=new, trainer=7))
    s.use_this()                                          # «Seguir con esta partida»
    assert s.take(snap_of(mons=new, trainer=7)) == sync.OK and len(s.run.s["equipo"]) == 1


def test_whole_team_down_counts_once():
    run = new_run()
    s = sync.Sync(run)
    mons = F.team(F.save("sun"), "sun")
    s.take(snap_of(mons=[F.change(m, hp=9) for m in mons]))
    down = snap_of(mons=[F.change(m, hp=0) for m in mons])
    s.take(down), s.take(down)
    assert run.s["contadores"]["derrotas"]["valor"] == 1
    s.take(snap_of(mons=[F.change(m, hp=9) for m in mons])), s.take(down)
    assert run.s["contadores"]["derrotas"]["valor"] == 2


def test_old_state_files_still_open():
    old = state.new_state("j", "sun", "Prueba", "3ds")
    for k in ("entrenador", "anterior", "apartados"):
        del old[k]
    assert state.clean(old)["apartados"] == []


# --- dentro del emulador
class Ram:
    """La memoria de la consola, encogida."""
    BASE = 0x10000

    def __init__(self, size=3 << 20):
        self.data = bytearray(size)

    def regions(self, _least):
        return [(self.BASE, len(self.data))]

    def read(self, at, size):
        at -= self.BASE
        return bytes(self.data[at:at + size]) if 0 <= at <= len(self.data) - size else b""

    def chunks(self, at, size, step, extra):
        for off in range(0, size, step):
            yield off, self.data[off:off + step + extra]

    def put(self, at, raw):
        self.data[at:at + len(raw)] = raw


@pytest.fixture
def ram():
    return Ram()


def reader(ram, key="sun", save=None, **kw):
    clock = iter(range(1, 10_000))
    live = live67.LiveParty(ram, P.LAYOUTS[key], games.gyms(key), clock=lambda: next(clock), **kw)
    data = save or F.save(key)
    live.know(P.read_save(data, key), data)
    return live


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("stride,stats,at", [(484, 344, 0x1F0010), (260, 232, 0x100), (512, 300, 0x2A0004)])
def test_finds_the_team_anywhere(ram, key, stride, stats, at):
    mons = F.team(F.save(key), key)
    live = reader(ram, key)
    assert not live.search() and live.read() is None        # todavía en la pantalla de título
    ram.put(at, F.in_ram(mons, stride, stats))
    assert live.search()
    assert [m.level for m in live.read().party] == [23, 22, 5]
    ram.put(at, F.in_ram([F.change(mons[0], level=24, hp=0), *mons[1:]], stride, stats))
    snap = live.read()
    assert (snap.party[0].level, snap.party[0].hp) == (24, 0)


def test_follows_the_copy_that_moves(ram):
    mons = F.team(F.save("sun"), "sun")
    ram.put(0x1000, F.in_ram(mons, 260, 232))              # la copia de la partida
    ram.put(0x9000, F.in_ram(mons))
    live = reader(ram)
    live.search()
    ram.put(0x9000, F.in_ram([F.change(mons[0], hp=1), *mons[1:]]))
    assert live.read().party[0].hp == 1 and live.spot == [0x9000, 484, 344]
    ram.put(0x20000, F.in_ram([F.change(mons[0], hp=1), *mons[1:]]))     # empieza un combate
    live.search()
    ram.put(0x20000, F.in_ram([F.change(mons[0], hp=0), *mons[1:]]))
    assert live.read().party[0].hp == 0
    ram.put(0x20000, bytes(range(256)) * 12)              # acaba y ese sitio se reutiliza
    for _ in range(live67.MISSES + 1):
        assert len(live.read().party) == 3
    assert len(live.tables) == 2


def test_half_written_team_is_ignored(ram):
    mons = F.team(F.save("sun"), "sun")
    ram.put(0x9000, F.in_ram(mons))
    live = reader(ram)
    live.search(), live.read()
    ram.data[0x9000 + 484 + 50] ^= 0xFF
    assert len(live.read().party) == 3
    ram.put(0x9000, F.in_ram(mons[:2]))
    assert len(live.read().party) == 2


def test_box_copies_are_not_the_team(ram):
    mons = F.team(F.save("sun"), "sun")
    for i, m in enumerate(mons):
        ram.put(0x9000 + i * P.STORED, m[:P.STORED])
    live = reader(ram)
    assert not live.search()


def test_remembers_the_place_for_a_game_without_save(ram):
    mons = F.team(F.save("sun"), "sun")
    ram.put(0x9000, F.in_ram(mons[:1]))
    live = live67.LiveParty(ram, P.LAYOUTS["sun"], games.gyms("sun"), spot=[0x9000, 484, 344])
    assert live.search() and len(live.read().party) == 1


@pytest.mark.parametrize("key", ("x", "sun"))
def test_medals_change_live(ram, key):
    lay, data = P.LAYOUTS[key], bytearray(F.save(key))
    if lay.badges:
        struct.pack_into("<I", data, lay.badges - 4, 123456)
        data[lay.badges + 4:lay.badges + 12] = b"abcdefgh"
    for i in range(40):
        struct.pack_into("<I", data, 0x9C0 + 4 * i, 17 + i | 3 << 10) if lay.crystals else None
    data = bytes(data)
    ram.put(0x9000, F.in_ram(F.team(data, key)))
    ram.put(0x40000, data[:0x5000])
    live = reader(ram, key, data)
    live.search()
    assert live.read().done is None                       # igual que lo guardado: nada que decir
    if lay.badges:
        ram.data[0x40000 + lay.badges] |= 0b10
        assert live.read().done[1]
    else:
        struct.pack_into("<I", ram.data, 0x40000 + lay.crystals + 8, 813 | 1 << 10)
        assert live.read().done[1] and not live.read().done[3]


# --- el archivo
def test_save_is_read_when_it_settles(tmp_path):
    t = [0.0]
    f = tmp_path / "data" / "00000001" / "main"
    s = watcher.SaveFile([tmp_path / "data"], "sun", clock=lambda: t[0])
    assert s.poll() is None                               # aún no hay partida
    f.parent.mkdir(parents=True)
    f.write_bytes(F.save("sun"))
    assert len(s.poll().party) == 3 and s.poll() is None
    f.write_bytes(F.save("sun")[:1000])                   # a medio escribir
    t[0] = 5
    assert s.poll() is None
    f.write_bytes(F.with_team(F.save("sun"), "sun", F.team(F.save("sun"), "sun")[:1]) + b"")
    assert s.poll() is None
    t[0] = 7
    assert len(s.poll().party) == 1


def test_watcher_without_emulator_reads_the_save(tmp_path):
    import threading
    (tmp_path / "main").write_bytes(F.save("sun"))
    got, ready = [], threading.Event()
    w = watcher.Watcher("sun", 0, [tmp_path], lambda s: (got.append(s), ready.set()))
    w.start()
    assert ready.wait(5) and not w.live
    w.stop()
    w.join(3)
    assert not w.is_alive() and len(got[0].party) == 3


def test_team_already_decrypted(ram):
    plain = [P.open_stored(m) + P._crypt(m[P.STORED:], struct.unpack_from("<I", m)[0])
             for m in F.team(F.save("sun"), "sun")]
    ram.put(0x9000, F.in_ram(plain))
    live = reader(ram)
    assert live.search() and [m.level for m in live.read().party] == [23, 22, 5]


def test_says_when_it_does_not_understand(ram):
    ram.put(0x9000, F.team(F.save("sun"), "sun")[0][:P.STORED])
    live = reader(ram)
    assert not live.search() and "ningún equipo" in live.log[-1]


def boxed_save(key="sun", where=(0,)):
    """Una partida con un Pokémon en cada uno de esos huecos de las cajas."""
    data, lay = bytearray(F.save(key)), P.LAYOUTS[key]
    for i in where:
        data[lay.box + i * P.STORED:lay.box + (i + 1) * P.STORED] = \
            F.change(F.team(F.save(key), key)[2], ref=0xB0C50000 + i, level=9)[:P.STORED]
    return bytes(data)


@pytest.mark.parametrize("key", ("x", "sun"))
def test_catch_that_goes_to_the_pc_is_seen_live(ram, key):
    lay, data = P.LAYOUTS[key], boxed_save(key, (31,))
    size = lay.boxes * P.BOX_SLOTS * P.STORED
    ram.put(0x9000, F.in_ram(F.team(data, key)))
    ram.put(0x80000, data[lay.box:lay.box + size])
    live = reader(ram, key, data)
    live.search()
    assert live.boxes and live.read().boxes is None
    new = F.change(F.team(data, key)[2], ref=0x77, level=12)[:P.STORED]
    ram.put(0x80000 + P.STORED, new)
    seen = [live.read().boxes for _ in range(live67.BOX_EVERY)][-1]
    assert [(m.ref, m.level) for m in seen] == [("00000077", 12)]
    ram.data[0x80000 + 3 * P.STORED + 9] ^= 0xFF              # ese sitio ya es otra cosa
    for _ in range(live67.BOX_EVERY):
        assert len(live.read().party) == 3
    assert not live.boxes

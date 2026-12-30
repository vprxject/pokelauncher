"""caps.tsv (de RandoCaps.java) -> pokedex/rando_caps.json: qué admite cada juego e idioma."""
import json
import re
import sys
from pathlib import Path

GAMES = {"Red": "red", "Blue": "blue", "Yellow": "yellow", "Gold": "gold", "Silver": "silver",
         "Crystal": "crystal", "Ruby": "ruby", "Sapphire": "sapphire", "Emerald": "emerald",
         "Fire Red": "firered", "Leaf Green": "leafgreen", "Diamond": "diamond", "Pearl": "pearl",
         "Platinum": "platinum", "HeartGold": "heartgold", "SoulSilver": "soulsilver",
         "Black 2": "black2", "White 2": "white2", "Black": "black", "White": "white", "X": "x",
         "Y": "y", "Omega Ruby": "omegaruby", "Alpha Sapphire": "alphasapphire", "Sun": "sun",
         "Moon": "moon", "Ultra Sun": "ultrasun", "Ultra Moon": "ultramoon"}
# Letra de idioma del código del cartucho (la última de «BPRS»)
LANGS = {"U": "E", "E": "P", "S": "S", "F": "F", "G": "D", "I": "I", "J": "J", "K": "K"}

lines = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
names = lines[0].split("\t")[2:]
out: dict = {}
for line in lines[1:]:
    name, tweaks, *flags = line.split("\t")
    m = re.match(r"([A-Za-z0-9 ]+?)(?: \(([A-Z])(?:, [A-Z])?\b[^)]*\).*)?$", name)
    if not m or m[1] not in GAMES or (m[2] and m[2] not in LANGS):
        print("Se salta:", name)
        continue
    caps = {n for n, f in zip(names, flags) if f == "1"}
    langs = [LANGS[m[2]]] if m[2] else [""]
    game = out.setdefault(GAMES[m[1]], {})
    for lang in {*langs, ""} if langs != ["J"] and langs != ["K"] else langs:
        old_t, old_c = game.get(lang, (0, []))
        game[lang] = (old_t | int(tweaks), sorted(caps | set(old_c)))
# Solo lo que usa el launcher, y los idiomas que cambian algo respecto al resto
used = set(re.findall(r'"((?:can|has|supports)[A-Z]\w+)"',
                      (Path(__file__).resolve().parents[2] / "pokedex" / "randomizer.py").read_text("utf-8")))
assert used <= set(names), used - set(names)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pokedex.randomizer import ALL_OPTS  # noqa: E402
bits = sum(int(o.default) for o in ALL_OPTS.values() if o.kind == "tweak")
for game, langs in out.items():
    langs = {k: (t & bits, [x for x in c if x in used]) for k, (t, c) in langs.items()}
    out[game] = {k: v for k, v in langs.items() if k == "" or v != langs[""]}
assert set(out) == set(GAMES.values()), set(GAMES.values()) - set(out)
dest = Path(__file__).resolve().parents[2] / "pokedex" / "rando_caps.json"
data = {g: {k: {"tweaks": t, **({"can": c} if k == "" or c != v[""][1] else {})}
            for k, (t, c) in sorted(v.items())} for g, v in out.items()}
dest.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
print(dest, dest.stat().st_size)

using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using PKHeX.Core;

namespace PokeBridge;

internal static partial class Bridge
{
    public static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = false,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    private static GameStrings ES => GameInfo.GetStrings("es");
    private static GameStrings EN => GameInfo.GetStrings("en");

    // Orden de estadísticas de PKHeX: PS, Ataque, Defensa, Velocidad, At. Esp., Def. Esp.
    private static readonly string[] StatNames = ["PS", "Ataque", "Defensa", "Velocidad", "Ataque Especial", "Defensa Especial"];

    // --- abrir / guardar ---------------------------------------------------------------------
    private static SaveFile Open(string path)
    {
        if (!File.Exists(path))
            throw new BridgeException("No se encuentra la partida: " + path);
        var raw = File.ReadAllBytes(path);
        if (raw.Length == 0 || raw.AsSpan().IndexOfAnyExcept(raw[0]) < 0)
            throw new BridgeException("La partida está vacía: guarda al menos una vez dentro del juego.");
        var sav = SaveUtil.GetSaveFile(raw, path)
                  ?? throw new BridgeException("PKHeX no reconoce este archivo como una partida de Pokémon.");
        return sav;
    }

    private static void Save(SaveFile sav, string path)
    {
        var flags = sav.Metadata.GetSuggestedFlags(Path.GetExtension(path));
        var data = sav.Write(flags);
        var tmp = path + ".pokebridge.tmp";
        File.WriteAllBytes(tmp, data.ToArray());
        File.Move(tmp, path, true);
    }

    public static JsonObject Blank(string version, string output)
    {
        if (!Enum.TryParse<GameVersion>(version, true, out var v))
            throw new BridgeException("Versión desconocida: " + version);
        var sav = BlankSaveFile.Get(v, "TEST");
        // Para pruebas: dos Pokémon en el equipo
        ushort[] team = sav.Context is EntityContext.Gen7b ? [25, 133] : [1, 4];
        FillTestParty(sav);
        var data = sav.Write();
        File.WriteAllBytes(output, data.ToArray());
        return new JsonObject { ["ok"] = true, ["size"] = data.Length };
    }

    private static void FillTestParty(SaveFile sav)
    {
        ushort[] team = sav.Context is EntityContext.Gen7b ? [25, 133] : [1, 4];
        for (int i = 0; i < team.Length; i++)
        {
            var pk = Generate(sav, team[i], 0, egg: false, shiny: false) ?? Fallback(sav, team[i], 0, 20, false);
            SetLevel(pk, 20);
            if (sav.Context is EntityContext.Gen7b)
            {
                sav.SetBoxSlotAtIndex(pk, FreeBoxSlot(sav));
                continue;
            }
            sav.SetPartySlotAtIndex(pk, i);
        }
    }

    /// <summary>Pruebas internas: aplica acciones a una partida vacía en memoria.</summary>
    public static JsonObject SelfTest(string version, string actionsJson)
    {
        if (!Enum.TryParse<GameVersion>(version, true, out var v))
            throw new BridgeException("Versión desconocida: " + version);
        var sav = BlankSaveFile.Get(v, "TEST");
        FillTestParty(sav);
        var results = new JsonArray();
        foreach (var node in JsonNode.Parse(actionsJson)!.AsArray())
        {
            try
            {
                results.Add(ApplyOn(sav, (JsonObject)node!.DeepClone()));
            }
            catch (Exception e)
            {
                results.Add("ERROR: " + e.Message);
            }
        }
        var info = Info(sav);
        info["results"] = results;
        info["catalog_sizes"] = new JsonObject(Catalog(sav).Select(kv => KeyValuePair.Create(kv.Key, (JsonNode?)kv.Value!.AsArray().Count)));
        var cat = Catalog(sav);
        info["sample_mt"] = cat["mt"]!.AsArray().Count > 0 ? cat["mt"]![0]!.DeepClone() : null;
        info["sample_mt_last"] = cat["mt"]!.AsArray().Count > 0 ? cat["mt"]![cat["mt"]!.AsArray().Count - 1]!.DeepClone() : null;
        return info;
    }

    // --- cargar -------------------------------------------------------------------------------
    public static JsonObject Load(string path)
    {
        var sav = Open(path);
        var o = Info(sav);
        o["catalog"] = Catalog(sav);
        return o;
    }

    private static JsonObject Info(SaveFile sav)
    {
        var s = ES;
        var gen = sav.Generation;
        var ctx = sav.Context;
        var items = ItemsInGame(sav);
        var party = new JsonArray();
        for (int i = 0; i < sav.PartyCount; i++)
        {
            var pk = sav.GetPartySlotAtIndex(i);
            if (pk.Species == 0)
                continue;
            var m = Mon(pk, s, sav);
            m["slot"] = i;
            party.Add(m);
        }

        var box = new JsonArray();
        int free = 0;
        var names = sav as IBoxDetailNameRead;
        for (int i = 0; i < sav.SlotCount; i++)
        {
            var b = i / sav.BoxSlotCount;
            var slot = i % sav.BoxSlotCount;
            if (sav.IsBoxSlotOverwriteProtected(b, slot))
                continue;
            if (sav is SAV7b lg && lg.Storage.IsParty(i))
                continue; // en Let's Go el equipo vive dentro del almacenamiento
            var pk = sav.GetBoxSlotAtIndex(b, slot);
            if (pk.Species == 0 || pk.Species > sav.MaxSpeciesID)
            {
                free++;
                continue;
            }
            box.Add(new JsonObject
            {
                ["box"] = b,
                ["slot"] = slot,
                ["box_name"] = SafeBoxName(names, b),
                ["species"] = pk.Species,
                ["form"] = pk.Form,
                ["name"] = pk.IsEgg ? "Huevo" : pk.Nickname,
                ["species_name"] = SpeciesName(s, pk.Species),
                ["level"] = pk.CurrentLevel,
                ["egg"] = pk.IsEgg,
                ["shiny"] = pk.IsShiny,
            });
        }

        bool eggs = gen >= 2 && ctx is not (EntityContext.Gen7b or EntityContext.Gen8a);
        return new JsonObject
        {
            ["ok"] = true,
            ["version"] = sav.Version.ToString(),
            ["generation"] = gen,
            ["context"] = ctx.ToString(),
            ["trainer"] = sav.OT,
            ["tid"] = sav.DisplayTID,
            ["money"] = SafeMoney(sav),
            ["max_money"] = sav.MaxMoney,
            ["played"] = sav.PlayTimeString,
            ["max_species"] = sav.MaxSpeciesID,
            ["box_count"] = sav.BoxCount,
            ["box_slots"] = sav.BoxSlotCount,
            ["box_free"] = free,
            ["max_iv"] = gen <= 2 ? 15 : 31,
            ["max_ev"] = gen <= 2 ? 65535 : 252,
            ["features"] = new JsonObject
            {
                ["held_items"] = gen >= 2,
                ["natures"] = gen >= 3,
                ["abilities"] = gen >= 3,
                ["hidden_ability"] = gen >= 5,
                ["eggs"] = eggs,
                ["evs"] = ctx is not (EntityContext.Gen7b or EntityContext.Gen8a),
                ["special_split"] = gen >= 3,
                ["mint_items"] = items.Any(id => IsMint(sav, id)),
                ["capsule_item"] = FindItem(sav, "Ability Capsule"),
                ["patch_item"] = FindItem(sav, "Ability Patch"),
                ["rare_candy"] = FindItem(sav, "Rare Candy"),
                ["shiny_charm"] = FindItem(sav, "Shiny Charm"),
            },
            ["party"] = party,
            ["boxed"] = box,
            ["stats"] = new JsonArray(StatNames.Select(n => (JsonNode)n).ToArray()),
            ["natures_list"] = gen >= 3
                ? new JsonArray(s.Natures.Take(25).Select(n => (JsonNode)n).ToArray())
                : new JsonArray(),
        };
    }

    private static uint SafeMoney(SaveFile sav)
    {
        try { return sav.Money; }
        catch { return 0; }
    }

    private static string SafeBoxName(IBoxDetailNameRead? names, int box)
    {
        try
        {
            var n = names?.GetBoxName(box);
            if (!string.IsNullOrWhiteSpace(n))
                return n;
        }
        catch { /* algunos juegos no tienen nombres de caja */ }
        return $"Caja {box + 1}";
    }

    private static string SpeciesName(GameStrings s, ushort species)
        => species < s.specieslist.Length ? s.specieslist[species] : $"#{species}";

    private static JsonObject Mon(PKM pk, GameStrings s, SaveFile sav)
    {
        var gen = sav.Generation;
        var ivs = new JsonArray();
        var evs = new JsonArray();
        for (int i = 0; i < 6; i++)
        {
            ivs.Add(pk.GetIV(i));
            evs.Add(pk.GetEV(i));
        }

        var itemNames = s.GetItemStrings(sav.Context, sav.Version);
        var abilities = new JsonArray();
        int abilityIndex = -1;
        if (gen >= 3 && pk.PersonalInfo is IPersonalAbility pa)
        {
            for (int i = 0; i < pa.AbilityCount; i++)
            {
                var id = pa.GetAbilityAtIndex(i);
                abilities.Add(new JsonObject { ["id"] = id, ["name"] = id < s.abilitylist.Length ? s.abilitylist[id] : $"#{id}" });
            }
            abilityIndex = pk.AbilityNumber switch { 1 => 0, 2 => 1, 4 => 2, _ => -1 };
        }

        return new JsonObject
        {
            ["species"] = pk.Species,
            ["form"] = pk.Form,
            ["name"] = pk.IsEgg ? "Huevo" : pk.Nickname,
            ["species_name"] = SpeciesName(s, pk.Species),
            ["level"] = pk.CurrentLevel,
            ["egg"] = pk.IsEgg,
            ["shiny"] = pk.IsShiny,
            ["held_item"] = pk.HeldItem,
            ["held_item_name"] = pk.HeldItem > 0 && pk.HeldItem < itemNames.Length ? itemNames[pk.HeldItem] : "",
            ["ability"] = gen >= 3 ? pk.Ability : 0,
            ["ability_name"] = gen >= 3 && pk.Ability < s.abilitylist.Length ? s.abilitylist[pk.Ability] : "",
            ["ability_index"] = abilityIndex,
            ["abilities"] = abilities,
            ["nature"] = gen >= 3 ? (int)pk.Nature : -1,
            ["stat_nature"] = gen >= 3 ? (int)pk.StatAlignment : -1,
            ["nature_name"] = gen >= 3 ? s.Natures[(int)pk.StatAlignment] : "",
            ["ivs"] = ivs,
            ["evs"] = evs,
            ["ev_total"] = pk.EVTotal,
        };
    }

    // --- catálogo -----------------------------------------------------------------------------
    /// <summary>Id de un objeto (por su nombre en inglés) en este juego, o 0 si no existe.</summary>
    private static ushort FindItem(SaveFile sav, string englishName)
    {
        var en = EN.GetItemStrings(sav.Context, sav.Version);
        var target = Norm(englishName);
        foreach (var id in ItemsInGame(sav))
        {
            if (id < en.Length && Norm(en[id]) == target)
                return id;
        }
        return 0;
    }

    private static string Norm(string text)
        => NonAlnum().Replace(text.ToLowerInvariant().Replace('é', 'e'), "");

    [GeneratedRegex("[^a-z0-9]")]
    private static partial Regex NonAlnum();

    [GeneratedRegex(@"^(TM|HM|TR)(\d+)$")]
    private static partial Regex MachineName();

    private static readonly HashSet<string> Competitive = new[]
    {
        "Choice Band", "Choice Specs", "Choice Scarf", "Life Orb", "Leftovers", "Focus Sash", "Assault Vest",
        "Rocky Helmet", "Eviolite", "Light Clay", "Black Sludge", "Expert Belt", "Weakness Policy",
        "Heavy-Duty Boots", "Air Balloon", "Toxic Orb", "Flame Orb", "Muscle Band", "Wise Glasses",
        "Scope Lens", "Quick Claw", "Shell Bell", "Big Root", "White Herb", "Mental Herb", "Power Herb",
        "Focus Band", "Bright Powder", "BrightPowder", "Shed Shell", "Red Card", "Eject Button", "Eject Pack",
        "Throat Spray", "Blunder Policy", "Room Service", "Utility Umbrella", "Booster Energy", "Covert Cloak",
        "Clear Amulet", "Mirror Herb", "Loaded Dice", "Punching Glove", "Ability Shield", "Safety Goggles",
        "Protective Pads", "Terrain Extender", "Wide Lens", "Zoom Lens", "Metronome", "Damp Rock", "Heat Rock",
        "Smooth Rock", "Icy Rock", "Grip Claw", "Binding Band", "Adrenaline Orb", "Electric Seed",
        "Grassy Seed", "Misty Seed", "Psychic Seed", "Light Ball", "Thick Club", "Lucky Punch", "Stick",
        "Leek", "Soul Dew", "Iron Ball", "Lagging Tail", "Float Stone", "Absorb Bulb", "Cell Battery",
        "Snowball", "Luminous Moss", "Weakness Policy", "Charcoal", "Mystic Water", "Miracle Seed", "Magnet",
        "Never-Melt Ice", "NeverMeltIce", "Black Belt", "Poison Barb", "Soft Sand", "Sharp Beak",
        "Twisted Spoon", "TwistedSpoon", "Silver Powder", "SilverPowder", "Hard Stone", "Spell Tag",
        "Dragon Fang", "Black Glasses", "BlackGlasses", "Silk Scarf", "Fairy Feather", "Polkadot Bow",
        "Pink Bow", "King's Rock", "Razor Claw", "Razor Fang", "Metal Coat",
    }.Select(Norm).ToHashSet();

    private static readonly HashSet<string> Evolution = new[]
    {
        "Fire Stone", "Water Stone", "Thunder Stone", "Thunderstone", "Leaf Stone", "Moon Stone", "Sun Stone",
        "Shiny Stone", "Dusk Stone", "Dawn Stone", "Ice Stone", "King's Rock", "Metal Coat", "Dragon Scale",
        "Up-Grade", "Dubious Disc", "Protector", "Electirizer", "Magmarizer", "Reaper Cloth", "Razor Claw",
        "Razor Fang", "Oval Stone", "Prism Scale", "Deep Sea Tooth", "DeepSeaTooth", "Deep Sea Scale",
        "DeepSeaScale", "Sachet", "Whipped Dream", "Tart Apple", "Sweet Apple", "Cracked Pot", "Chipped Pot",
        "Galarica Cuff", "Galarica Wreath", "Black Augurite", "Peat Block", "Auspicious Armor",
        "Malicious Armor", "Syrupy Apple", "Unremarkable Teacup", "Masterpiece Teacup", "Metal Alloy",
        "Linking Cord", "Strawberry Sweet", "Love Sweet", "Berry Sweet", "Clover Sweet", "Flower Sweet",
        "Star Sweet", "Ribbon Sweet", "Leader's Crest", "Scroll of Darkness", "Scroll of Waters",
    }.Select(Norm).ToHashSet();

    private static bool IsMint(SaveFile sav, ushort id)
    {
        var en = EN.GetItemStrings(sav.Context, sav.Version);
        return sav.Generation >= 8 && id < en.Length && en[id].EndsWith(" Mint", StringComparison.Ordinal);
    }

    /// <summary>Objetos que el juego admite en la mochila.</summary>
    private static HashSet<ushort> ItemsInGame(SaveFile sav)
    {
        var set = new HashSet<ushort>();
        foreach (var pouch in sav.Inventory.Pouches)
        {
            foreach (var id in pouch.GetAllItems())
                set.Add(id);
        }
        set.Remove(0);
        return set;
    }

    private static JsonObject Catalog(SaveFile sav)
    {
        var s = ES;
        var en = EN.GetItemStrings(sav.Context, sav.Version);
        var es = s.GetItemStrings(sav.Context, sav.Version);
        var items = ItemsInGame(sav).Where(id => id < en.Length && id < es.Length).OrderBy(id => id).ToArray();

        // Pokémon del juego (Pokédex Nacional)
        var species = new JsonArray();
        for (ushort sp = 1; sp <= sav.MaxSpeciesID; sp++)
        {
            var form = FormInGame(sav, sp);
            if (form < 0)
                continue;
            var o = new JsonObject { ["id"] = sp, ["n"] = SpeciesName(s, sp) };
            if (form > 0)
                o["f"] = form;
            if (SpeciesCategory.IsLegendary(sp))
                o["l"] = 1;
            else if (SpeciesCategory.IsSubLegendary(sp))
                o["l"] = 2;
            else if (SpeciesCategory.IsMythical(sp))
                o["l"] = 3;
            species.Add(o);
        }

        JsonArray Cat(Func<ushort, string, bool> pick, Func<ushort, string>? label = null)
        {
            var arr = new JsonArray();
            foreach (var id in items)
            {
                var nameEn = en[id];
                if (string.IsNullOrWhiteSpace(nameEn) || nameEn.StartsWith('?') || string.IsNullOrWhiteSpace(es[id]))
                    continue;
                if (!pick(id, nameEn))
                    continue;
                arr.Add(new JsonObject { ["id"] = id, ["n"] = label?.Invoke(id) ?? es[id] });
            }
            return arr;
        }

        var machines = MachineMoves(sav, en, items);
        var natures = s.Natures;
        var enNatures = EN.Natures.ToArray();
        return new JsonObject
        {
            ["species"] = species,
            ["competitivo"] = Cat((_, n) => Competitive.Contains(Norm(n))),
            ["evolutivo"] = Cat((_, n) => Evolution.Contains(Norm(n))),
            ["baya"] = Cat((_, n) => n.EndsWith("Berry", StringComparison.Ordinal)),
            ["menta"] = Cat((id, _) => IsMint(sav, id), id =>
            {
                // "Menta Firme (Firme)" -> se ve la naturaleza aunque el nombre ya la lleve
                var nat = Array.FindIndex(enNatures, z => en[id].StartsWith(z + " ", StringComparison.Ordinal));
                return nat >= 0 ? $"{es[id]} ({natures[nat]})" : es[id];
            }),
            ["mt"] = Cat((id, _) => machines.ContainsKey(id), id =>
            {
                var move = machines[id];
                var mv = move < s.movelist.Length ? s.movelist[move] : "";
                return string.IsNullOrEmpty(mv) ? es[id] : $"{es[id]} · {mv}";
            }),
        };
    }

    /// <summary>Forma con la que existe la especie en el juego (0 normalmente), o -1 si no está.</summary>
    private static int FormInGame(SaveFile sav, ushort species)
    {
        var pt = sav.Personal;
        if (!pt.IsSpeciesInGame(species))
            return -1;
        if (sav.Generation < 8 || sav.Context is EntityContext.Gen7b)
            return 0;
        var formCount = Math.Max((byte)1, pt[species].FormCount);
        for (byte f = 0; f < formCount; f++)
        {
            if (pt.IsPresentInGame(species, f))
                return f;
        }
        return -1;
    }

    /// <summary>MT/MO/DT del juego -> movimiento que enseñan.</summary>
    private static Dictionary<ushort, ushort> MachineMoves(SaveFile sav, string[] en, ushort[] items)
    {
        ushort[] tm = [], hm = [], tr = [];
        switch (sav.Context)
        {
            case EntityContext.Gen1:
                Split(PersonalInfo1.MachineMoves, 50, out tm, out hm); break;
            case EntityContext.Gen2:
                Split(PersonalInfo2.MachineMoves, 50, out tm, out hm); break;
            case EntityContext.Gen3:
                tm = PersonalInfo3.MachineMovesTechnical.ToArray();
                hm = PersonalInfo3.MachineMovesHidden.ToArray(); break;
            case EntityContext.Gen4:
                tm = PersonalInfo4.MachineMovesTechnical.ToArray();
                hm = sav.Version is GameVersion.HG or GameVersion.SS or GameVersion.HGSS
                    ? PersonalInfo4.MachineMovesHiddenHGSS.ToArray()
                    : PersonalInfo4.MachineMovesHiddenDPPt.ToArray(); break;
            case EntityContext.Gen5:
                Split(PersonalInfo5BW.MachineMoves, 95, out tm, out hm); break;
            case EntityContext.Gen6:
                Split(LearnSource6AO.MachineMoves, 100, out tm, out hm); break;
            case EntityContext.Gen7:
                tm = PersonalInfo7.MachineMoves.ToArray(); break;
            case EntityContext.Gen7b:
                tm = LearnSource7GG.MachineMoves.ToArray(); break;
            case EntityContext.Gen8:
                tm = PersonalInfo8SWSH.MachineMovesTechnical.ToArray();
                tr = PersonalInfo8SWSH.MachineMovesRecord.ToArray(); break;
            case EntityContext.Gen8b:
                tm = PersonalInfo8BDSP.MachineMoves.ToArray(); break;
            case EntityContext.Gen9:
                tm = PersonalInfo9SV.MachineMoves.ToArray(); break;
            case EntityContext.Gen9a:
                tm = PersonalInfo9ZA.MachineMoves.ToArray(); break;
        }

        var parsed = new List<(ushort Id, string Kind, int Num)>();
        foreach (var id in items)
        {
            var m = MachineName().Match(en[id]);
            if (m.Success)
                parsed.Add((id, m.Groups[1].Value, int.Parse(m.Groups[2].Value)));
        }
        // Espada/Escudo empiezan en MT00/DT00; el resto en MT01 / MT001
        bool zeroTM = parsed.Any(p => p.Kind == "TM" && p.Num == 0);
        var map = new Dictionary<ushort, ushort>();
        foreach (var (id, kind, num) in parsed)
        {
            var table = kind switch { "TM" => tm, "HM" => hm, _ => tr };
            var index = kind switch { "TM" => zeroTM ? num : num - 1, "HM" => num - 1, _ => num };
            if (index >= 0 && index < table.Length && table[index] != 0)
                map[id] = table[index];
        }
        return map;
    }

    private static void Split(ReadOnlySpan<byte> all, int tmCount, out ushort[] tm, out ushort[] hm)
    {
        var arr = new ushort[all.Length];
        for (int i = 0; i < all.Length; i++)
            arr[i] = all[i];
        Split(arr, tmCount, out tm, out hm);
    }

    private static void Split(ReadOnlySpan<ushort> all, int tmCount, out ushort[] tm, out ushort[] hm)
    {
        var n = Math.Min(tmCount, all.Length);
        tm = all[..n].ToArray();
        hm = all[n..].ToArray();
    }
}

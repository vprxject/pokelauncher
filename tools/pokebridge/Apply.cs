using System.Text.Json.Nodes;
using PKHeX.Core;

namespace PokeBridge;

internal static partial class Bridge
{
    public static JsonObject Apply(string path, JsonObject action)
    {
        var sav = Open(path);
        var message = ApplyOn(sav, action);
        Save(sav, path);
        return new JsonObject { ["ok"] = true, ["message"] = message };
    }

    public static string ApplyOn(SaveFile sav, JsonObject action)
    {
        var op = action["op"]?.GetValue<string>() ?? throw new BridgeException("Falta la acción.");
        var message = op switch
        {
            "give_item" => GiveItem(sav, U16(action, "item"), I32(action, "count", 1)),
            "add_pokemon" => AddPokemon(sav, U16(action, "species"), (byte)I32(action, "form", 0),
                                        (byte)Math.Clamp(I32(action, "level", 5), 1, 100), Bool(action, "shiny")),
            "add_egg" => AddEgg(sav, U16(action, "species", 0)),
            "max_iv" => MaxIV(sav, I32(action, "slot"), I32(action, "stat")),
            "max_ev" => MaxEV(sav, I32(action, "slot"), I32(action, "stat")),
            "hidden_ability" => SetAbility(sav, I32(action, "slot"), hidden: true),
            "swap_ability" => SetAbility(sav, I32(action, "slot"), hidden: false),
            "set_nature" => SetNature(sav, I32(action, "slot"), I32(action, "nature")),
            "remove_held_item" => RemoveHeldItem(sav, I32(action, "slot")),
            "half_money" => HalfMoney(sav),
            "party_to_box" => PartyToBox(sav, I32(action, "slot")),
            "release_box" => ReleaseBox(sav, I32(action, "box"), I32(action, "slot")),
            _ => throw new BridgeException("Acción desconocida: " + op),
        };
        return message;
    }

    private static int I32(JsonObject o, string key, int? fallback = null)
    {
        var node = o[key];
        if (node is null)
            return fallback ?? throw new BridgeException("Falta el dato: " + key);
        return node.GetValue<int>();
    }

    private static ushort U16(JsonObject o, string key, int? fallback = null) => (ushort)I32(o, key, fallback);
    private static bool Bool(JsonObject o, string key) => o[key]?.GetValue<bool>() ?? false;

    private static string ItemName(SaveFile sav, ushort item)
    {
        var names = ES.GetItemStrings(sav.Context, sav.Version);
        return item < names.Length ? names[item] : $"objeto #{item}";
    }

    private static PKM PartyMon(SaveFile sav, int slot)
    {
        if (slot < 0 || slot >= sav.PartyCount)
            throw new BridgeException("Ese Pokémon ya no está en el equipo. Vuelve a cargar la partida.");
        var pk = sav.GetPartySlotAtIndex(slot);
        if (pk.Species == 0)
            throw new BridgeException("Hueco del equipo vacío.");
        if (pk.IsEgg)
            throw new BridgeException("No se puede aplicar a un huevo.");
        return pk;
    }

    private static void StorePartyMon(SaveFile sav, PKM pk, int slot)
    {
        pk.ResetPartyStats();
        pk.RefreshChecksum();
        sav.SetPartySlotAtIndex(pk, slot);
    }

    private static string MonName(PKM pk) => pk.IsEgg ? "el huevo" : pk.Nickname;

    // --- objetos ------------------------------------------------------------------------------
    private static string GiveItem(SaveFile sav, ushort item, int count)
    {
        if (item == 0)
            throw new BridgeException("No se ha elegido ningún objeto.");
        var bag = sav.Inventory;
        foreach (var pouch in bag.Pouches)
        {
            if (!pouch.CanContain(item))
                continue;
            var before = pouch.Items.FirstOrDefault(z => z.Index == item)?.Count ?? 0;
            var result = pouch.GiveItem(bag, item, Math.Max(1, count));
            if (result < 0)
                throw new BridgeException("No queda hueco en ese bolsillo de la mochila.");
            if (result <= before)
                throw new BridgeException($"Ya tienes el máximo de {ItemName(sav, item)}.");
            bag.CopyTo(sav);
            var added = result - before;
            return added > 1 ? $"{ItemName(sav, item)} ×{added} a la mochila." : $"{ItemName(sav, item)} a la mochila.";
        }
        throw new BridgeException($"{ItemName(sav, item)} no existe en este juego.");
    }

    // --- Pokémon a la caja --------------------------------------------------------------------
    private static int FreeBoxSlot(SaveFile sav)
    {
        for (int i = 0; i < sav.SlotCount; i++)
        {
            var b = i / sav.BoxSlotCount;
            var s = i % sav.BoxSlotCount;
            if (sav.IsBoxSlotOverwriteProtected(b, s))
                continue;
            if (sav is SAV7b lg && lg.Storage.IsParty(i))
                continue;
            var pk = sav.GetBoxSlotAtIndex(b, s);
            if (pk.Species == 0)
                return i;
        }
        throw new BridgeException("Las cajas del PC están llenas.");
    }

    private static string PutInBox(SaveFile sav, PKM pk)
    {
        var index = FreeBoxSlot(sav);
        if (pk is not null && pk.GetType() != sav.PKMType)
        {
            var conv = EntityConverter.ConvertToType(pk, sav.PKMType, out _)
                       ?? throw new BridgeException("No se pudo adaptar el Pokémon a este juego.");
            pk = conv;
        }
        pk!.RefreshChecksum();
        sav.SetBoxSlotAtIndex(pk, index);
        var box = index / sav.BoxSlotCount;
        return SafeBoxName(sav as IBoxDetailNameRead, box);
    }

    private static string AddPokemon(SaveFile sav, ushort species, byte form, byte level, bool shiny)
    {
        if (species == 0 || species > sav.MaxSpeciesID || !sav.Personal.IsSpeciesInGame(species))
            throw new BridgeException("Ese Pokémon no está en este juego.");
        if (sav.Generation >= 8 && !sav.Personal.IsPresentInGame(species, form))
        {
            var f = FormInGame(sav, species);
            if (f < 0)
                throw new BridgeException("Ese Pokémon no está en este juego.");
            form = (byte)f;
        }

        var pk = Generate(sav, species, form, egg: false, shiny) ?? Fallback(sav, species, form, level, shiny);
        if (pk.Species != species || pk.Form != form)
        {
            // El encuentro era de su preevolución: lo evolucionamos
            var abilityIndex = pk.AbilityNumber >> 1;
            pk.Species = species;
            pk.Form = form;
            pk.ClearNickname();
            if (sav.Generation >= 3)
                pk.RefreshAbility(abilityIndex);
        }
        SetLevel(pk, level);
        var box = PutInBox(sav, pk);
        return $"{SpeciesName(ES, species)} (nivel {level}) enviado a {box}.";
    }

    private static string AddEgg(SaveFile sav, ushort species)
    {
        if (sav.Generation < 2 || sav.Context is EntityContext.Gen7b or EntityContext.Gen8a)
            throw new BridgeException("Este juego no tiene huevos.");
        var rnd = Util.Rand;
        var candidates = new List<ushort>();
        if (species != 0)
            candidates.Add(species);
        else
        {
            for (ushort sp = 1; sp <= sav.MaxSpeciesID; sp++)
            {
                if (FormInGame(sav, sp) == 0 && !SpeciesCategory.IsSpecialPokemon(sp))
                    candidates.Add(sp);
            }
            for (int i = candidates.Count - 1; i > 0; i--)
            {
                var j = rnd.Next(i + 1);
                (candidates[i], candidates[j]) = (candidates[j], candidates[i]);
            }
        }

        foreach (var sp in candidates.Take(60))
        {
            var pk = Generate(sav, sp, 0, egg: true, shiny: false);
            if (pk is null || !pk.IsEgg)
                continue;
            var box = PutInBox(sav, pk);
            return $"Huevo de {SpeciesName(ES, pk.Species)} enviado a {box}.";
        }
        throw new BridgeException("No se pudo generar un huevo para este juego.");
    }

    private static PKM? Generate(SaveFile sav, ushort species, byte form, bool egg, bool shiny)
    {
        var template = sav.BlankPKM;
        EntityTemplates.TemplateFields(template, sav);
        template.Species = species;
        template.Form = form;
        template.Gender = template.GetSaneGender();
        var versions = GameUtil.GetVersionsInGeneration(sav.Context, sav.Version);
        // Primero la versión exacta de la partida
        versions = [.. versions.OrderBy(v => v == sav.Version ? 0 : 1)];
        var criteria = EncounterCriteria.Unrestricted with { Shiny = shiny ? Shiny.Always : Shiny.Never };

        try
        {
            EncounterMovesetGenerator.PriorityList = egg
                ? [EncounterTypeGroup.Egg]
                : [EncounterTypeGroup.Slot, EncounterTypeGroup.Static, EncounterTypeGroup.Trade, EncounterTypeGroup.Egg];
            var encounters = EncounterMovesetGenerator.GenerateEncounters(template, sav, ReadOnlyMemory<ushort>.Empty, versions);
            foreach (var enc in encounters.Take(40))
            {
                if (enc.Context != sav.Context)
                    continue;
                if (enc is not IEncounterConvertible conv)
                    continue;
                PKM pk;
                try
                {
                    pk = conv.ConvertToPKM(sav, criteria);
                }
                catch
                {
                    continue;
                }
                if (egg && enc is not IEncounterEgg)
                    continue;
                if (pk.GetType() != sav.PKMType)
                {
                    var c = EntityConverter.ConvertToType(pk, sav.PKMType, out _);
                    if (c is null)
                        continue;
                    pk = c;
                }
                if (egg)
                    MakeEgg(pk, sav);
                return pk;
            }
        }
        finally
        {
            EncounterMovesetGenerator.ResetFilters();
        }
        return null;
    }

    /// <summary>Los encuentros de huevo de PKHeX salen ya eclosionados: lo devolvemos a huevo.</summary>
    private static void MakeEgg(PKM pk, SaveFile sav)
    {
        pk.IsEgg = true;
        pk.OriginalTrainerFriendship = (byte)Math.Max(EggStateLegality.GetMinimumEggHatchCycles(pk), pk.PersonalInfo.HatchCycles);
        if (pk.Format >= 4)
        {
            pk.MetLocation = LocationEdits.GetNoneLocation(pk);
            pk.MetDate = null;
        }
        pk.IsNicknamed = EggStateLegality.IsNicknameFlagSet(pk);
        pk.Nickname = PKHeX.Core.SpeciesName.GetEggName(pk.Language, pk.Format);
        if (pk.Format >= 6)
            pk.ClearMemories();
        if (pk is PK9)
            pk.Version = 0;
        pk.Heal();
        pk.ResetPartyStats();
        pk.RefreshChecksum();
    }

    /// <summary>Si el juego no tiene ningún encuentro de ese Pokémon, se crea «a mano».</summary>
    private static PKM Fallback(SaveFile sav, ushort species, byte form, byte level, bool shiny)
    {
        var pk = sav.BlankPKM;
        EntityTemplates.TemplateFields(pk, sav);
        pk.Species = species;
        pk.Form = form;
        pk.CurrentLevel = level;
        pk.MetLevel = level;
        if (sav.Generation >= 3)
        {
            pk.Gender = pk.GetSaneGender();
            pk.PID = EntityPID.GetRandomPID(Util.Rand, species, pk.Gender, pk.Version, (Nature)Util.Rand.Next(25), form, 0);
            if (pk.Format >= 6)
                pk.SetRandomEC();
            pk.Nature = (Nature)(pk.Format >= 5 ? Util.Rand.Next(25) : (int)(pk.PID % 25));
            pk.StatAlignment = pk.Nature;
            pk.RefreshAbility(Util.Rand.Next(2));
        }
        pk.SetRandomIVs();
        pk.ClearNickname();
        if (shiny)
            pk.SetShiny();
        else
            pk.SetUnshiny();
        pk.OriginalTrainerFriendship = pk.PersonalInfo.BaseFriendship;
        return pk;
    }

    private static void SetLevel(PKM pk, byte level)
    {
        if (pk.IsEgg)
            return;
        pk.CurrentLevel = level;
        if (pk.MetLevel > level)
            pk.MetLevel = level;
        try
        {
            pk.SetMoveset();
        }
        catch
        {
            // si no hay sugerencia de movimientos, se quedan los del encuentro
        }
        pk.HealPP();
        pk.ResetPartyStats();
        pk.Heal();
        pk.RefreshChecksum();
    }

    // --- IVs / EVs ----------------------------------------------------------------------------
    private static string MaxIV(SaveFile sav, int slot, int stat)
    {
        var pk = PartyMon(sav, slot);
        if (stat is < 0 or > 5)
            throw new BridgeException("Estadística no válida.");
        if (pk.Format <= 2)
        {
            // En Gen 1/2 el DV de PS sale de los demás: para subirlo, los demás tienen que ser impares
            if (stat == 0)
            {
                for (int i = 1; i < 5; i++)
                {
                    var v = pk.GetIV(i);
                    if ((v & 1) == 0)
                        pk.SetIV(i, Math.Min(15, v + 1));
                }
            }
            else
            {
                pk.SetIV(stat == 5 ? 4 : stat, 15);
            }
        }
        else
        {
            pk.SetIV(stat, pk.MaxIV);
        }
        StorePartyMon(sav, pk, slot);
        return $"IVs de {StatLabel(pk, stat)} de {MonName(pk)} al máximo.";
    }

    private static string MaxEV(SaveFile sav, int slot, int stat)
    {
        var pk = PartyMon(sav, slot);
        if (stat is < 0 or > 5)
            throw new BridgeException("Estadística no válida.");
        if (sav.Context is EntityContext.Gen7b or EntityContext.Gen8a)
            throw new BridgeException("Este juego no usa EVs.");
        if (pk.Format <= 2 && stat == 5)
            stat = 4;
        var before = pk.GetEV(stat);
        var max = pk.GetMaximumEV(stat);
        if (max <= before)
            throw new BridgeException(pk.Format >= 3 && pk.EVTotal >= 510
                ? $"{MonName(pk)} ya tiene 510 EVs en total: no caben más."
                : $"{MonName(pk)} ya tiene esos EVs al máximo.");
        pk.SetEV(stat, max);
        StorePartyMon(sav, pk, slot);
        return $"EVs de {StatLabel(pk, stat)} de {MonName(pk)}: {before} → {max}.";
    }

    private static string StatLabel(PKM pk, int stat)
        => pk.Format <= 2 && stat >= 4 ? "Especial" : StatNames[stat];

    // --- habilidad / naturaleza ---------------------------------------------------------------
    private static string SetAbility(SaveFile sav, int slot, bool hidden)
    {
        var pk = PartyMon(sav, slot);
        if (pk.Format < 3)
            throw new BridgeException("Este juego no tiene habilidades.");
        if (pk.PersonalInfo is not IPersonalAbility pa)
            throw new BridgeException("No se puede cambiar la habilidad.");
        var current = pk.AbilityNumber switch { 1 => 0, 2 => 1, 4 => 2, _ => 0 };
        int target;
        if (hidden)
        {
            if (pk.Format < 5 || pa.AbilityCount < 3)
                throw new BridgeException("Este juego no tiene habilidades ocultas.");
            if (current == 2)
                throw new BridgeException($"{MonName(pk)} ya tiene su habilidad oculta.");
            target = 2;
        }
        else
        {
            target = current == 0 ? 1 : 0;
            if (pa.GetAbilityAtIndex(0) == pa.GetAbilityAtIndex(1))
                throw new BridgeException($"{MonName(pk)} solo tiene una habilidad normal.");
        }
        var wasShiny = pk.IsShiny;
        if (wasShiny && pk.Format is >= 3 and <= 5 && !(pk is PK5 && target == 2))
            throw new BridgeException($"{MonName(pk)} es variocolor: en este juego perdería el brillo.");
        pk.SetAbilityIndex(target);
        if (wasShiny && !pk.IsShiny && pk.Format >= 6)
            pk.SetShiny();
        StorePartyMon(sav, pk, slot);
        var abilityName = pk.Ability < ES.abilitylist.Length ? ES.abilitylist[pk.Ability] : "";
        return $"{MonName(pk)} ahora tiene {abilityName}.";
    }

    private static string SetNature(SaveFile sav, int slot, int nature)
    {
        var pk = PartyMon(sav, slot);
        if (pk.Format < 3)
            throw new BridgeException("Este juego no tiene naturalezas.");
        if (nature is < 0 or > 24)
            throw new BridgeException("Naturaleza no válida.");
        if (pk.IsShiny && pk.Format is 3 or 4)
            throw new BridgeException($"{MonName(pk)} es variocolor: en este juego perdería el brillo.");
        pk.SetNature((Nature)nature);
        StorePartyMon(sav, pk, slot);
        return $"{MonName(pk)} ahora tiene naturaleza {ES.Natures[nature]}.";
    }

    // --- castigos -----------------------------------------------------------------------------
    private static string RemoveHeldItem(SaveFile sav, int slot)
    {
        var pk = PartyMon(sav, slot);
        if (pk.Format < 2)
            throw new BridgeException("En este juego los Pokémon no llevan objetos.");
        if (pk.HeldItem == 0)
            throw new BridgeException($"{MonName(pk)} no lleva ningún objeto.");
        var name = ItemName(sav, (ushort)pk.HeldItem);
        pk.HeldItem = 0;
        StorePartyMon(sav, pk, slot);
        return $"{MonName(pk)} ha perdido {name}.";
    }

    private static string HalfMoney(SaveFile sav)
    {
        var before = sav.Money;
        sav.Money = before / 2;
        return $"Dinero: {before} → {sav.Money}.";
    }

    private static string PartyToBox(SaveFile sav, int slot)
    {
        var pk = PartyMon(sav, slot);
        var alive = 0;
        for (int i = 0; i < sav.PartyCount; i++)
        {
            var p = sav.GetPartySlotAtIndex(i);
            if (i != slot && p.Species != 0 && !p.IsEgg)
                alive++;
        }
        if (alive == 0)
            throw new BridgeException("No puedes quedarte sin Pokémon en el equipo.");
        var name = MonName(pk);
        if (sav is SAV7b lg)
        {
            // En Let's Go el equipo son punteros al almacenamiento: basta con sacarlo del equipo
            lg.Storage.ClearPartySlot(slot);
            return $"{name} enviado a la caja.";
        }
        var box = PutInBox(sav, pk);
        sav.DeletePartySlot(slot);
        return $"{name} enviado a {box}.";
    }

    private static string ReleaseBox(SaveFile sav, int box, int slot)
    {
        if (box < 0 || box >= sav.BoxCount || slot < 0 || slot >= sav.BoxSlotCount)
            throw new BridgeException("Hueco de caja no válido.");
        if (sav.IsBoxSlotOverwriteProtected(box, slot))
            throw new BridgeException("Ese hueco está bloqueado por el juego.");
        if (sav is SAV7b lg && lg.Storage.IsParty(box * sav.BoxSlotCount + slot))
            throw new BridgeException("Ese Pokémon está en el equipo.");
        var pk = sav.GetBoxSlotAtIndex(box, slot);
        if (pk.Species == 0)
            throw new BridgeException("Ese hueco de la caja ya está vacío.");
        var name = pk.IsEgg ? "El huevo" : pk.Nickname;
        sav.SetBoxSlotAtIndex(sav.BlankPKM, box, slot);
        return $"{name} ha sido liberado.";
    }
}

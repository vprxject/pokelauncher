using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using PKHeX.Core;

namespace PokeBridge;

// El equipo en el formato de texto de Pokémon Showdown. Solo lee.
internal static partial class Bridge
{
    /// <summary>
    /// Con "mons" (cada Pokémon en base64, tal como está en la memoria del juego, y "context", su
    /// generación) o con "save" (el archivo de una partida).
    /// </summary>
    public static JsonObject Team(JsonObject ask)
    {
        var team = ask["mons"] is JsonArray mons ? FromBytes(mons, (string?)ask["context"] ?? "")
                                                 : FromSave((string?)ask["save"] ?? "");
        var sets = new JsonArray();
        foreach (var pk in team.Where(z => z.Species != 0 && !z.IsEgg))
            sets.Add(new JsonObject { ["ref"] = pk.EncryptionConstant.ToString("X8"), ["text"] = ShowdownText(pk) });
        return new JsonObject { ["ok"] = true, ["sets"] = sets };
    }

    private static List<PKM> FromSave(string path)
    {
        var sav = Open(path);
        return Enumerable.Range(0, sav.PartyCount).Select(i => sav.GetPartySlotAtIndex(i)).ToList();
    }

    private static List<PKM> FromBytes(JsonArray mons, string context)
    {
        var team = new List<PKM>();
        foreach (var node in mons)
        {
            var raw = Convert.FromBase64String((string)node!);
            PKM pk = context switch
            {
                "6" => new PK6(raw),
                "7" => new PK7(raw),
                "gg" => new PB7(raw),
                "8" => new PK8(raw),
                "8a" => new PA8(raw),
                "8b" => new PB8(raw),
                "9" => new PK9(raw),
                _ => throw new BridgeException("Generación desconocida: " + context),
            };
            if (!pk.ChecksumValid)
                throw new BridgeException("Un Pokémon se ha leído a medias. Vuelve a intentarlo.");
            team.Add(pk);
        }
        return team;
    }

    internal static string ShowdownText(PKM pk)
    {
        // Showdown separa el mote de la especie con estos signos: dentro del mote, lo confundirían
        var nick = NotInNickname().Replace(pk.Nickname, " ").Trim();
        if (nick != pk.Nickname && nick.Length > 0)
            pk.Nickname = nick;
        if (pk.Species is (ushort)Species.Mothim or (ushort)Species.Scatterbug or (ushort)Species.Spewpa)
            pk.Form = 0;                        // por fuera son iguales y Showdown no las distingue
        var set = new ShowdownSet(pk);
        if (pk is PB7 lg)                       // en Let's Go no hay EVs: Showdown pone ahí los VCs
            new int[] { lg.AV_HP, lg.AV_ATK, lg.AV_DEF, lg.AV_SPE, lg.AV_SPA, lg.AV_SPD }.CopyTo(set.EVs, 0);
        if (pk.Format <= 2)
        {
            for (int i = 0; i < 6; i++)         // de la escala antigua a la que usa Showdown
            {
                set.IVs[i] *= 2;
                set.EVs[i] = Math.Min(252, (int)Math.Ceiling(Math.Sqrt(set.EVs[i])) / 4 * 4);
            }
        }
        bool ability = pk.Format >= 3 && pk is not PB7 && pk.Ability > 0;
        return string.Join('\n', set.GetSetLines()
            .Where(z => ability || !z.StartsWith("Ability:", StringComparison.Ordinal))
            .Where(z => pk.Format >= 3 || !z.EndsWith(" Nature", StringComparison.Ordinal))
            .Select(z => z.Replace("Friendship:", "Happiness:").Replace("Pichu-Spiky", "Pichu-Spiky-eared")));
    }

    [GeneratedRegex(@"[()@\r\n]+")]
    private static partial Regex NotInNickname();
}

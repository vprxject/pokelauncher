// PokeBridge: puente de línea de comandos entre PokeLauncher y PKHeX.Core.
// Lee una partida, devuelve información en JSON y aplica cambios sencillos
// (dar objetos, meter Pokémon en la caja, subir IVs/EVs, castigos de la ruleta...).
//
// Uso:
//   dotnet PokeBridge.dll load  <partida>                 -> info + catálogo (JSON)
//   dotnet PokeBridge.dll apply <partida> <json-acción>   -> aplica y guarda (JSON)
//   dotnet PokeBridge.dll team  <json>                    -> equipo en formato Showdown (no escribe)
//   dotnet PokeBridge.dll blank <versión> <salida>        -> crea una partida vacía (pruebas)
//
// La copia de seguridad la hace PokeLauncher antes de llamar a "apply".
// Licencia: GPL-3.0-or-later (usa PKHeX.Core, GPL-3.0-or-later).
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using PKHeX.Core;

namespace PokeBridge;

internal static class Program
{
    private static int Main(string[] args)
    {
        Console.OutputEncoding = new UTF8Encoding(false);
        try
        {
            if (args.Length < 1)
                return Fail("Faltan argumentos.");
            var result = args[0] switch
            {
                "load" when args.Length >= 2 => Bridge.Load(args[1]),
                "apply" when args.Length >= 3 => Bridge.Apply(args[1], ReadJson(args[2])),
                "team" when args.Length >= 2 => Bridge.Team(ReadJson(args[1])),
                "selftest" when args.Length >= 3 => Bridge.SelfTest(args[1], args[2]),
                "blank" when args.Length >= 3 => Bridge.Blank(args[1], args[2]),
                "version" => new JsonObject { ["ok"] = true, ["bridge"] = "1.0.0", ["core"] = typeof(SaveFile).Assembly.GetName().Version?.ToString() },
                _ => throw new BridgeException("Orden no válida."),
            };
            Console.WriteLine(result.ToJsonString(Bridge.JsonOptions));
            return 0;
        }
        catch (BridgeException e)
        {
            return Fail(e.Message);
        }
        catch (Exception e)
        {
            return Fail("Error inesperado: " + e.Message, e.ToString());
        }
    }

    private static JsonObject ReadJson(string arg)
    {
        // "@ruta" -> lee el JSON de un archivo (evita problemas de comillas en Windows)
        var text = arg.StartsWith('@') ? File.ReadAllText(arg[1..], Encoding.UTF8) : arg;
        return JsonNode.Parse(text) as JsonObject ?? throw new BridgeException("JSON de acción no válido.");
    }

    private static int Fail(string message, string? detail = null)
    {
        var o = new JsonObject { ["ok"] = false, ["error"] = message };
        if (detail != null)
            o["detail"] = detail;
        Console.WriteLine(o.ToJsonString(Bridge.JsonOptions));
        return 1;
    }
}

internal sealed class BridgeException(string message) : Exception(message);

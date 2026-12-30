"""Punto de entrada del randomizer de Espada/Escudo (lo lanza la pestaña Randomizar).

    swsh_cli.py <carpeta de datos> <title id> <salida .pkmod> <semilla> <opciones.json>

Para editar uno ya creado, el JSON es {"values": …, "first": opciones de la primera vez, "current": su .pkmod}:
cambia solo lo que toca y dice qué cambia, como el puente de Java.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pokedex import swsh  # noqa: E402


def main(argv) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    data, title_id, out, seed, options = argv
    try:
        values = json.loads(Path(options).read_text(encoding="utf-8"))
        current, starts = values.get("current"), None
        if current:
            if values["first"]:
                print("Repitiendo la primera randomización para no cambiar lo que no has tocado...")
                first = swsh.Randomizer(Path(data), title_id, int(seed), values["first"], say=lambda _t: None)
                first.run()
                starts = first.starts
            values = values["values"]
        files = swsh.Randomizer(Path(data), title_id, int(seed), values, starts=starts).run()
        swsh.write_pack(Path(out), files, title_id)
        if current:
            changes = swsh.differences(Path(data), swsh.read_pack(Path(current)), files)
            print("CHANGES=" + ",".join(f"{k}:{n}" for k, n in changes.items()))
        print(f"Mod creado con {len(files)} archivos cambiados.")
        return 0
    except swsh.SwshError as e:
        print(f"ERROR: {e}")
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc(file=sys.stdout)
        print(f"ERROR: {type(e).__name__}: {e}")
    finally:
        Path(options).unlink(missing_ok=True)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

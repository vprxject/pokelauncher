"""Punto de entrada del randomizer de Espada/Escudo (lo lanza la pestaña Randomizar).

    swsh_cli.py <carpeta de datos> <title id> <salida .pkmod> <semilla> <opciones.json>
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
        files = swsh.Randomizer(Path(data), title_id, int(seed), values).run()
        swsh.write_pack(Path(out), files, title_id)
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

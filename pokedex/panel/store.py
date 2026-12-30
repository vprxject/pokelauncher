"""Dónde se guardan las partidas de locke: data/panel/<juego>/<partida>.json.

Aparte de la partida del juego, que aquí no se toca. Cada archivo lleva al lado la versión
anterior (.bak): si el bueno se daña, se recupera sola. Uno dañado nunca se borra: se aparta.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from ..config import DATA_DIR, Config
from ..logs import log
from . import games, state
from .state import Run, StateError

PANEL_DIR = DATA_DIR / "panel"
DEFAULTS = {"on": False, "style": "locke", "side": "right", "width": None, "strip": False,
            "immersive": False, "auto": True, "anim": True, "live": True, "sound": True, "volume": 100,
            "spot": None, "run": "", "design": ""}

_open: dict[Path, Run] = {}          # una sola copia viva de cada una: panel, ficha y ruleta


def settings(config: Config, game_id: str) -> dict:
    """Preferencias del panel de ese juego (se guardan en config.json)."""
    s = config.game(game_id).setdefault("panel", {})
    for k, v in DEFAULTS.items():
        s.setdefault(k, v)
    return s


def folder(game_id: str) -> Path:
    return PANEL_DIR / (re.sub(r"[^\w-]", "_", game_id) or "juego")


def medal_path(game_id: str, name: str) -> Path:
    """Imagen propia de una medalla. En el estado va solo el nombre, no la ruta."""
    return folder(game_id) / "medallas" / Path(name).name


def _read(path: Path) -> dict:
    try:
        return state.clean(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as e:
        raise StateError(f"No se puede leer ({type(e).__name__}).") from e


def _write(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())                   # que un apagón no deje el archivo a medias
    if path.exists():
        path.replace(path.with_suffix(".bak"))
    tmp.replace(path)


def _saver(run_path: Path):
    def save(data: dict):
        run = _open.get(run_path)
        try:
            _write(run_path, data)
            error = ""
        except OSError as e:
            log.error("Panel: no se pudo guardar la partida de locke: %s", e)
            error = "No se ha podido guardar. ¿Queda sitio en el disco?"
        if run:
            run.save_error = error
    return save


def open_run(path: Path) -> tuple[Run, str]:
    """La partida y, si ha hecho falta repararla, un aviso para enseñar."""
    if path in _open:
        return _open[path], ""
    note = ""
    try:
        data = _read(path)
    except StateError as first:
        if "más nueva" in str(first):
            raise
        data = _read(path.with_suffix(".bak"))        # si tampoco vale, que lo diga quien llama
        note = "El archivo estaba dañado: se ha recuperado la versión anterior."
        log.warning("Panel: partida de locke dañada, recuperada de la copia")
        if path.exists():
            path.replace(path.with_suffix(".dañado"))
        _write(path, data)
    run = Run(data, _saver(path))
    run.save_error = ""
    run.path = path
    _open[path] = run
    return run, note


def create(game, kind: str = "nuzlocke") -> Run:
    """Partida de locke nueva para ese juego, con sus gimnasios y valores por defecto."""
    data = state.new_state(game.id, game.entry.key if game.entry else None, game.title,
                           game.platform, kind, games.percent_of(game))
    return _add(folder(game.id) / f"{data['id']}.json", data)


def _add(path: Path, data: dict) -> Run:
    run = Run(data, _saver(path))
    run.save_error = ""
    run.path = path
    _open[path] = run
    run._store()
    return run


def next_try(run: Run) -> Run:
    """Nuevo intento con las mismas reglas: equipo, medallas y vidas a cero. El anterior se guarda."""
    old = run.s
    data = state.new_state(old["juego"]["id"], old["juego"]["clave"], old["juego"]["titulo"],
                           old["juego"]["consola"], old["tipo"])
    data["nombre"], data["reglas"] = old["nombre"], [dict(r) for r in old["reglas"]]
    data["vidas"].update(total=old["vidas"]["total"], modo=old["vidas"]["modo"],
                         quedan=state.fact(old["vidas"]["total"]))
    data["gimnasios"] = [{**state.new_gym(g), "imagen": g["imagen"]} for g in old["gimnasios"]]
    data["limite"]["niveles"] = old["limite"]["niveles"]
    data["confirmar_solo"] = old["confirmar_solo"]
    data["rival"]["nombre"] = old["rival"]["nombre"]
    data["contadores"]["intentos"] = state.fact(old["contadores"]["intentos"]["valor"] + 1)
    data["anterior"] = old["entrenador"]       # hasta que empieces partida nueva en el juego
    run.s["terminado"] = True
    run._store()
    return _add(run.path.parent / f"{data['id']}.json", data)


def list_runs(game_id: str) -> list[tuple[Path, dict]]:
    """Las partidas de locke de un juego, la última usada primero. Las dañadas no salen."""
    out = []
    for f in folder(game_id).glob("*.json"):
        try:
            out.append((f, _open[f].s if f in _open else _read(f)))
        except StateError as e:
            log.warning("Panel: partida de locke ilegible: %s", e)
            continue
    return sorted(out, key=lambda x: x[1]["cambiado"], reverse=True)


def active(config: Config, game, make: bool = True) -> tuple[Run | None, str]:
    """La partida de locke elegida para ese juego. Si no hay ninguna y `make`, crea una."""
    s = settings(config, game.id)
    paths = []
    if s["run"]:
        paths.append(folder(game.id) / f"{Path(s['run']).name}.json")
    paths += [p for p, d in list_runs(game.id) if p not in paths]
    problem = ""
    for p in paths:
        try:
            run, note = open_run(p)
        except StateError as e:
            if not problem and (p.exists() or p.with_suffix(".bak").exists()):
                problem = str(e) if "más nueva" in str(e) else (
                    "Una partida de locke está dañada y no se puede abrir. El archivo sigue en "
                    "data/panel.")
            continue
        if s["run"] != run.s["id"]:
            choose(config, game.id, run)
        run.follow_levels(games.percent_of(game))
        return run, problem or note
    if not make:
        return None, problem
    run = create(game, "randomlocke" if getattr(game, "randomized", False) else "nuzlocke")
    choose(config, game.id, run)
    return run, problem


def choose(config: Config, game_id: str, run: Run):
    settings(config, game_id)["run"] = run.s["id"]
    config.save()


def delete(run: Run):
    """Aparta la partida (se puede rescatar cambiándole el nombre): nunca se borra del todo."""
    _open.pop(run.path, None)
    if run.path.exists():
        run.path.replace(run.path.with_suffix(".borrado"))
    run.path.with_suffix(".bak").unlink(missing_ok=True)


def note_spin(config: Config, game, wheel: str, name: str):
    """La ruleta apunta su resultado en la partida de locke del juego, si usa el panel."""
    if not game or not settings(config, game.id)["on"]:
        return
    try:
        run, _ = active(config, game, make=False)
        if run:
            run.apply({"tipo": "ruleta", "rueda": wheel, "nombre": name})
    except OSError as e:
        log.warning("Panel: la ruleta no ha podido apuntar el resultado: %s", e)

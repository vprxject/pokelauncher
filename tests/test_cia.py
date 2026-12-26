"""Pruebas del soporte de .cia (con .cia de mentira: solo cabeceras)."""
import stat
import struct
import sys
import zipfile

import pytest

from pokedex import cia, romscan

AS = "000400000011C500"          # Zafiro Alfa (EUR)


def make_cia(path, title_id=AS, encrypted=False, ncch_crypto=False, version=0, size_pad=0):
    def align(n):
        return (n + 63) // 64 * 64
    cert, ticket = 0xA00, 0x350
    sig_len, pad = 0x100, 0x3C
    h = 4 + sig_len + pad
    tmd = bytearray(h + 0xC4 + 0x900 + 0x30)
    struct.pack_into(">I", tmd, 0, 0x10004)
    struct.pack_into(">Q", tmd, h + 0x4C, int(title_id, 16))
    struct.pack_into(">HH", tmd, h + 0x9C, version, 1)
    struct.pack_into(">IHHQ", tmd, h + 0xC4 + 0x900, 0, 0, 1 if encrypted else 0, 0x200)
    ncch = bytearray(0x200)
    ncch[0x100:0x104] = b"NCCH"
    struct.pack_into("<Q", ncch, 0x118, int(title_id, 16))
    ncch[0x18F] = 0 if ncch_crypto else 0x4
    header = bytearray(0x2020)
    struct.pack_into("<IHHIIII", header, 0, 0x2020, 0, 0, cert, ticket, len(tmd), 0)
    struct.pack_into("<Q", header, 0x18, len(ncch))
    data = bytearray(header)
    data += b"\0" * (align(len(data)) - len(data)) + b"\0" * align(cert) + b"\0" * align(ticket)
    data += tmd + b"\0" * (align(len(tmd)) - len(tmd)) + ncch + b"\0" * size_pad
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(data))
    return path


def test_read_cia(tmp_path):
    c = cia.read_cia(make_cia(tmp_path / "a.cia", version=0x1C10))
    assert (c.title_id, c.kind, c.encrypted) == (AS, "game", False)
    assert c.version_text == "v7.1.0"
    assert cia.read_cia(make_cia(tmp_path / "b.cia", encrypted=True)).encrypted
    assert cia.read_cia(make_cia(tmp_path / "c.cia", ncch_crypto=True)).encrypted
    (tmp_path / "x.cia").write_bytes(b"no soy un cia" * 100)
    assert cia.read_cia(tmp_path / "x.cia") is None


def test_related(tmp_path):
    game = cia.read_cia(make_cia(tmp_path / "g.cia"))
    make_cia(tmp_path / "u1.cia", "0004000E0011C500", version=0x400)
    upd2 = make_cia(tmp_path / "u2.cia", "0004000E0011C500", version=0x1C10)
    dlc = make_cia(tmp_path / "d.cia", "0004008C0011C500")
    make_cia(tmp_path / "otro.cia", "0004000E0011C400")
    found = cia.related(game, cia.find_cias(tmp_path))
    assert [c.path for c in found] == [upd2, dlc]


def test_scan_cia_and_dedupe(tmp_path):
    roms = tmp_path / "roms"
    make_cia(roms / "Zafiro (Legit Cia).cia", encrypted=True)
    make_cia(roms / "Zafiro update.cia", "0004000E0011C500")
    games = romscan.scan(roms)
    assert len(games) == 1 and games[0].is_cia and games[0].title == "Pokémon Zafiro Alfa"
    # Ya instalado en Azahar: el .cia deja de salir
    user = tmp_path / "azahar"
    content = user / "sdmc/Nintendo 3DS/aa/bb/title/00040000/0011c500/content"
    content.mkdir(parents=True)
    ncch = bytearray(0x200)
    ncch[0x100:0x104] = b"NCCH"
    struct.pack_into("<Q", ncch, 0x118, int(AS, 16))
    (content / "00000000.app").write_bytes(bytes(ncch))
    games = romscan.scan(roms, user)
    assert len(games) == 1 and not games[0].is_cia
    assert cia.installed(user, AS) and not cia.installed(user, "0004000E0011C500")


def test_import_decryptor(tmp_path, monkeypatch):
    monkeypatch.setattr(cia, "DEFAULT_DIR", tmp_path / "herramientas" / "CIA Decryptor")
    z = tmp_path / "tool.zip"
    with zipfile.ZipFile(z, "w") as f:
        for name in ("bin/decrypt.exe", "bin/makerom.exe", "bin/ctrtool.exe"):
            f.writestr("tool/" + name, b"x")
        f.writestr("tool/Decryptor.bat", b"@echo off")
    out = cia.import_decryptor(z)
    assert cia.tool_ok(out)
    bad = tmp_path / "malo.zip"
    with zipfile.ZipFile(bad, "w") as f:
        f.writestr("algo.txt", b"x")
    with pytest.raises(ValueError):
        cia.import_decryptor(bad)


@pytest.mark.skipif(sys.platform == "win32", reason="usa scripts de shell")
def test_decrypt_and_install_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(cia, "DATA_DIR", tmp_path / "data")
    tool = tmp_path / "tool"
    (tool / "bin").mkdir(parents=True)
    for name in ("decrypt.exe", "makerom.exe", "ctrtool.exe"):
        (tool / "bin" / name).write_bytes(b"x")
    # El .bat de mentira hace lo que el de verdad: deja «<nombre> Game-decrypted.cia»
    (tool / "Decryptor.bat").write_text(
        'cp entrada.cia "entrada Game-decrypted.cia"\n')
    src = make_cia(tmp_path / "roms" / "Zafiro (ñ).cia", encrypted=True)
    info = cia.read_cia(src)
    out, work = cia.decrypt(info, tool)
    assert out.exists() and out.name == "entrada Game-decrypted.cia"
    assert src.exists()
    azahar = tmp_path / "azahar.sh"
    azahar.write_text('#!/bin/sh\n[ "$1" = "-i" ] && [ -f "$2" ] && exit 0\nexit 4\n')
    azahar.chmod(azahar.stat().st_mode | stat.S_IEXEC)
    assert cia.install(out, azahar) == (True, "Instalado")
    cia.cleanup(work)
    assert not work.exists() and src.exists()
    azahar.write_text("#!/bin/sh\nexit 7\n")
    ok, msg = cia.install(out, azahar)
    assert not ok and "cifrado" in msg
    # Si no sale nada, error claro y sin restos
    (tool / "Decryptor.bat").write_text("true\n")
    with pytest.raises(RuntimeError):
        cia.decrypt(info, tool)
    assert not any((tmp_path / "data" / "tmp").iterdir())

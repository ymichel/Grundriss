"""Warteschlange: Reihenfolge, Spuren, Abhängigkeiten, Pausieren und Abbrechen mit Schein-Schritten."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from grundriss_importer.arbeiter import Arbeiter
from grundriss_importer.config import load_settings
from grundriss_importer.db import migrate

TEST_DB = "grundriss_test_auftraege"
# BE: kurz, HH: läuft bis zum Anhalten, HE: scheitert
SCHRITT = """
import sys, time
land = sys.argv[sys.argv.index("--land") + 1]
print(" ".join(sys.argv[1:]), flush=True)
if land == "HH": time.sleep(60)
if land == "HE": raise SystemExit("kaputt")
"""


@pytest.fixture
def arbeiter(tmp_path: Path):
    dsn = load_settings().dsn
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {TEST_DB}")
    skript = tmp_path / "schein_schritt.py"
    skript.write_text(SCHRITT)
    with psycopg.connect(make_conninfo(**{**conninfo_to_dict(dsn), "dbname": TEST_DB})) as c:
        migrate(c)
        a = Arbeiter(c, tmp_path, befehl=[sys.executable, str(skript)])
        yield a
        for lauf in a.laeufe.values():
            lauf.prozess.kill()


def neu(a, land, phase, nach=(), rang=0.0, art="boris", aktion="laden"):
    return a.conn.execute(
        "INSERT INTO meta.auftrag (gruppe, land, aktion, art, phase, nach, rang) VALUES (1, %s, %s, %s, %s, %s, %s) RETURNING id",
        (land, aktion, art, phase, list(nach), rang)).fetchone()["id"]


def status(a, i):
    return a.conn.execute("SELECT status FROM meta.auftrag WHERE id = %s", (i,)).fetchone()["status"]


def bis(a, bedingung, sekunden=15):
    ende = time.monotonic() + sekunden
    while time.monotonic() < ende:
        a.schritt()
        if bedingung():
            return
        time.sleep(0.05)
    raise AssertionError("Zeit abgelaufen: " + str(a.conn.execute("SELECT id, status, meldung FROM meta.auftrag ORDER BY id").fetchall()))


def test_abhaengigkeit_und_rang(arbeiter):
    d = neu(arbeiter, "BE", "download", rang=2)
    i = neu(arbeiter, "BE", "import", [d], rang=2)
    vor = neu(arbeiter, "BB", "download", rang=1)
    arbeiter.schritt()
    assert (status(arbeiter, vor), status(arbeiter, d), status(arbeiter, i)) == ("laeuft", "wartet", "wartet")
    bis(arbeiter, lambda: status(arbeiter, i) == "fertig")
    assert status(arbeiter, d) == "fertig"


def test_spuren_laufen_nebeneinander(arbeiter):
    ids = [neu(arbeiter, "HH", p) for p in ("download", "import", "download", "import")]
    arbeiter.schritt()
    assert [status(arbeiter, i) for i in ids] == ["laeuft", "laeuft", "wartet", "wartet"]


def test_fehler_ueberspringt_folgeschritte(arbeiter):
    d = neu(arbeiter, "HE", "download")
    i = neu(arbeiter, "HE", "import", [d])
    j = neu(arbeiter, "HE", "import", [i])
    k = neu(arbeiter, "BE", "import")
    bis(arbeiter, lambda: status(arbeiter, j) == "uebersprungen" and status(arbeiter, k) == "fertig")
    assert (status(arbeiter, d), status(arbeiter, i)) == ("fehler", "uebersprungen")
    assert arbeiter.conn.execute("SELECT meldung FROM meta.auftrag WHERE id = %s", (d,)).fetchone()["meldung"] == "kaputt"


def test_pause_und_abbruch(arbeiter):
    d, i = neu(arbeiter, "HH", "download"), neu(arbeiter, "HH", "import")
    arbeiter.schritt()
    arbeiter.conn.execute("UPDATE meta.auftrag SET wunsch = CASE phase WHEN 'download' THEN 'pause' ELSE 'abbruch' END")
    bis(arbeiter, lambda: status(arbeiter, d) != "laeuft" and status(arbeiter, i) != "laeuft")
    assert (status(arbeiter, d), status(arbeiter, i)) == ("pausiert", "abgebrochen")


def test_neustart_reiht_wieder_ein(arbeiter):
    d = neu(arbeiter, "HH", "download")
    arbeiter.schritt()
    prozess = arbeiter.laeufe["download"].prozess
    arbeiter.laeufe.clear()
    # Prozess einsammeln, damit ps ihn nach dem Signal nicht mehr als Zombie zeigt
    import threading
    threading.Thread(target=prozess.wait, daemon=True).start()
    arbeiter.aufraeumen()
    assert status(arbeiter, d) == "wartet"
    assert prozess.poll() is not None


def test_endet_im_leerlauf(arbeiter):
    i = neu(arbeiter, "BE", "import")
    p = neu(arbeiter, "BB", "download")
    arbeiter.conn.execute("UPDATE meta.auftrag SET status = 'pausiert' WHERE id = %s", (p,))
    arbeiter.laufen(leerlauf=0)
    assert (status(arbeiter, i), status(arbeiter, p)) == ("fertig", "pausiert")

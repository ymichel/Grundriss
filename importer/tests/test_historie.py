"""Historisierung der Flurstücke, gegen eine eigene Testdatenbank (grundriss_test).

Braucht die laufende Datenbank aus docker compose. Die Testdatenbank wird bei jedem Lauf neu angelegt.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from grundriss_importer import alkis_flurstuecke, pruefung
from grundriss_importer.config import load_settings
from grundriss_importer.db import migrate

TEST_DB = "grundriss_test"
META = {"url": "test", "anzahl_quelle": 0, "vollstaendig": True}


@pytest.fixture(scope="module")
def conn():
    dsn = load_settings().dsn
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {TEST_DB}")
    test_dsn = make_conninfo(**{**conninfo_to_dict(dsn), "dbname": TEST_DB})
    with psycopg.connect(test_dsn) as c:
        migrate(c)
        yield c


def quadrat(x: float, y: float, a: float = 20.0) -> dict:
    return {"type": "MultiPolygon", "coordinates": [[[[x, y], [x + a, y], [x + a, y + a], [x, y + a], [x, y]]]]}


def flurstueck(uuid: str, zae: str, geom: dict, afl: float = 400) -> dict:
    return {
        "properties": {
            "uuid": uuid, "fsko": f"110570176{zae:0>5}____", "zae": zae, "nen": "", "gmk": "0570",
            "namgmk": "Marzahn", "fln": "176", "gdz": "11000010", "namgem": "Marzahn-Hellersdorf",
            "zde": None, "dst": "1133", "beg": "2016-11-14", "afl": afl,
        },
        "geometry": geom,
    }


def lauf(conn, stichtag: date, features: list[dict]) -> alkis_flurstuecke.Ergebnis:
    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.alkis_flurstueck")
        with cur.copy("COPY staging.alkis_flurstueck (objekt_id, properties, geojson) FROM STDIN") as cp:
            for f in features:
                cp.write_row((f["properties"]["uuid"], json.dumps(f["properties"]), json.dumps(f["geometry"])))
    conn.commit()
    return alkis_flurstuecke.abgleichen(conn, "BE", stichtag, META, Path("/tmp"), erzwingen=True)


def versionen(conn, uuid: str) -> list[tuple]:
    return conn.execute(
        "SELECT gueltig_von, gueltig_bis FROM alkis.flurstueck WHERE objekt_id = %s ORDER BY gueltig_von",
        (uuid,),
    ).fetchall()


def test_historie(conn):
    a = flurstueck("A", "1", quadrat(0, 0))
    b = flurstueck("B", "2", quadrat(100, 0))
    c = flurstueck("C", "3", quadrat(200, 0))

    # 1. Erstimport
    e = lauf(conn, date(2026, 1, 1), [a, b, c])
    assert (e.neu, e.geaendert, e.entfallen, e.unveraendert) == (3, 0, 0, 0)

    # 2. Gleiche Daten, nur Ringe anders herum und Startpunkt verschoben: keine neue Version
    b_umsortiert = flurstueck("B", "2", {"type": "MultiPolygon", "coordinates": [[[
        [120, 20], [120, 0], [100, 0], [100, 20], [120, 20]]]]})
    e = lauf(conn, date(2026, 4, 1), [a, b_umsortiert, c])
    assert (e.neu, e.geaendert, e.entfallen, e.unveraendert) == (0, 0, 0, 3)

    # 3. A geändert (Fläche), C geteilt in D und E (C entfällt, zwei neue Objekte)
    a2 = flurstueck("A", "1", quadrat(0, 0, 21), afl=441)
    d = flurstueck("D", "3", quadrat(200, 0, 10))  # Zähler 3 bleibt als Stamm
    e_ = flurstueck("E", "4", quadrat(210, 0, 10))
    e = lauf(conn, date(2026, 7, 1), [a2, b, d, e_])
    assert (e.neu, e.geaendert, e.entfallen, e.unveraendert) == (2, 1, 1, 1)

    assert versionen(conn, "A") == [(date(2026, 1, 1), date(2026, 7, 1)), (date(2026, 7, 1), None)]
    assert versionen(conn, "B") == [(date(2026, 1, 1), None)]
    assert versionen(conn, "C") == [(date(2026, 1, 1), date(2026, 7, 1))]
    assert versionen(conn, "D") == [(date(2026, 7, 1), None)]

    # Stand zu einem Stichtag
    am = lambda t: {r[0] for r in conn.execute(
        "SELECT objekt_id FROM alkis.flurstueck_am(%s)", (t,)).fetchall()}
    assert am(date(2026, 5, 1)) == {"A", "B", "C"}
    assert am(date(2026, 8, 1)) == {"A", "B", "D", "E"}
    assert conn.execute(
        "SELECT amtliche_flaeche FROM alkis.flurstueck_aktuell WHERE objekt_id = 'A'").fetchone()[0] == 441


def test_stichtag_rueckwaerts_wird_abgelehnt(conn):
    with pytest.raises(RuntimeError, match="liegt vor dem letzten Import"):
        lauf(conn, date(2025, 1, 1), [flurstueck("A", "1", quadrat(0, 0))])
    conn.rollback()


def test_duplikate(conn):
    a = flurstueck("A", "1", quadrat(0, 0, 21), afl=441)
    # Gleiche Daten doppelt (z. B. aus zwei Kreispaketen): werden zusammengeführt
    e = lauf(conn, date(2026, 10, 1), [a, a])
    assert e.unveraendert == 1
    # Abweichende Geometrie bei gleicher ID: Abbruch
    a_anders = flurstueck("A", "1", quadrat(5, 5, 21), afl=441)
    with pytest.raises(RuntimeError, match="Widersprüchliche Duplikate"):
        lauf(conn, date(2026, 10, 1), [a, a_anders])
    conn.rollback()


def test_hash_berlin_bleibt_mit_neuen_feldern_gleich(conn):
    # Migration 003 hat lage und nutzung_text in den Hash aufgenommen. Sind beide NULL (Berlin),
    # muss der Hash der alten Definition aus Migration 002 entsprechen.
    alt, neu = conn.execute("""
        WITH g AS (SELECT ST_GeomFromText('MULTIPOLYGON(((0 0,10 0,10 10,0 10,0 0)))', 25833) AS geom)
        SELECT sha256(convert_to(concat_ws(E'\\x1f', 'K', '', 'G', '1', '2', '', '', '', '100.00', '',
                                           '', '2020-01-01'), 'UTF8')
                      || ST_AsBinary(ST_Normalize(ST_SnapToGrid(geom, 0.001)))),
               alkis.flurstueck_hash('K', NULL, 'G', '1', '2', NULL, NULL, NULL, 100.00, NULL, NULL,
                                     '2020-01-01', NULL, NULL, geom)
        FROM g""").fetchone()
    assert alt == neu


def test_brandenburg_mapping(conn):
    conn.execute("DELETE FROM alkis.flurstueck WHERE land = 'BB'")
    p = {
        "idflurst": "DEBBAL010007AASa", "flstkennz": "12040104000040______", "gemaschl": "120401",
        "gemarkung": "Frankfurt (Oder)", "flurschl": "120401040", "flstnrzae": "40", "flstnrnen": None,
        "gmdschl": "12053000", "gemeinde": "Frankfurt (Oder)", "flaeche": 2695.0, "aktualit": "2024-06-04Z",
        "lagebeztxt": "Oderpromenade", "tntext": "Weg;2693|Platz;2",
    }
    wkb = conn.execute("SELECT ST_AsBinary(ST_GeomFromText('POLYGON((0 0,50 0,50 50,0 50,0 0))'))").fetchone()[0]
    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.alkis_flurstueck")
        with cur.copy("COPY staging.alkis_flurstueck (objekt_id, properties, wkb) FROM STDIN") as cp:
            cp.write_row((p["idflurst"], json.dumps(p), wkb))
    conn.commit()
    e = alkis_flurstuecke.abgleichen(conn, "BB", date(2026, 10, 1), META, Path("/tmp"), erzwingen=True)
    assert e.neu == 1
    row = conn.execute("""SELECT flur, zaehler, nenner, alkis_beginn, lage, nutzung_text, amtliche_flaeche,
                                 GeometryType(geom)
                          FROM alkis.flurstueck_aktuell WHERE land = 'BB'""").fetchone()
    assert row == ("40", "40", None, date(2024, 6, 4), "Oderpromenade", "Weg;2693|Platz;2", 2695, "MULTIPOLYGON")
    assert conn.execute("SELECT quellenangabe FROM meta.import_lauf WHERE id = %s",
                        (e.import_lauf,)).fetchone()[0].startswith("GeoBasis-DE/LGB")


def test_entfernen_leert_nur_das_land(conn):
    # läuft zuletzt: entfernt Berlin, ein Flurstück in Hamburg bleibt
    with conn.transaction():
        conn.execute("""INSERT INTO alkis.flurstueck (land, objekt_id, kennzeichen, geom, hash, gueltig_von, import_lauf_von)
                        SELECT 'HH', 'hh1', 'x', geom, hash, gueltig_von, import_lauf_von
                        FROM alkis.flurstueck WHERE land = 'BE' LIMIT 1""")
        conn.execute("""INSERT INTO bplan.grz_abgleich (fs_version, land, plan_id, grz_zulaessig, geom)
                        SELECT version_id, land, 'p', 0.4, geom FROM alkis.flurstueck WHERE land IN ('BE', 'HH')""")
    vorher = conn.execute("SELECT count(*) FROM alkis.flurstueck WHERE land = 'BE'").fetchone()[0]
    meldung, betroffen = pruefung.entfernen(conn, "BE", test=False)
    assert vorher > 0 and f"{vorher} flurstuecke" in meldung
    assert "flurstuecke" in betroffen
    assert conn.execute("SELECT count(*) FILTER (WHERE land = 'BE'), count(*) FILTER (WHERE land = 'HH') FROM alkis.flurstueck").fetchone() == (0, 1)
    assert conn.execute("SELECT DISTINCT land FROM bplan.grz_abgleich").fetchall() == [("HH",)]

"""Gewichteter Bodenrichtwert je Flurstück bei sich überlagernden Zonen (Testdatenbank grundriss_test)."""

from __future__ import annotations

from test_historie import conn  # noqa: F401  (gleiche Testdatenbank)


def rechteck(x0, y0, x1, y1):
    return f"SRID=25833;MULTIPOLYGON((({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0})))"


def test_bodenwert_mit_ueberlagerung(conn):  # noqa: F811
    x = 100_000  # weit weg von den Daten der anderen Tests
    lauf = conn.execute(
        "INSERT INTO meta.import_lauf (quelle, land, stichtag) VALUES ('test', 'BE', '2026-01-01') RETURNING id"
    ).fetchone()[0]
    flurstueck = conn.execute(
        """INSERT INTO alkis.flurstueck (land, objekt_id, kennzeichen, amtliche_flaeche, geom, hash,
                                         gueltig_von, import_lauf_von)
           VALUES ('BE', 'BW-TEST', 'BW-TEST', 400, %s, '\\x00', '2026-01-01', %s) RETURNING version_id""",
        (rechteck(x, 0, x + 20, 20), lauf),
    ).fetchone()[0]

    def zone(zone_id, stichtag, brw, nutzung_code, ez, geom):
        conn.execute(
            """INSERT INTO boris.brw_zone (land, stichtag, zone_id, zonen_nr, brw, entwicklungszustand,
                                           nutzung_code, attribute, geom, hash, gueltig_von, import_lauf_von)
               VALUES ('BE', %s, %s, %s, %s, %s, %s, '{}', %s, '\\x00', '2026-01-01', %s)""",
            (stichtag, zone_id, zone_id, brw, ez, nutzung_code, geom, lauf),
        )

    # Linke Hälfte: zwei Wohnzonen übereinander (GFZ-Stufen), darunter überall eine Gewerbezone
    zone("W-hoch", "2026-01-01", 300, "W", "B", rechteck(x, 0, x + 10, 20))
    zone("W-niedrig", "2026-01-01", 50, "W", "B", rechteck(x, 0, x + 10, 20))
    zone("G", "2026-01-01", 300, "G", "B", rechteck(x - 50, -50, x + 50, 50))
    zone("LF", "2026-01-01", 2, "LF-A", "LF", rechteck(x - 50, -50, x + 50, 50))
    # Älterer Stichtag zählt nicht
    zone("alt", "2025-01-01", 9999, "W", "B", rechteck(x, 0, x + 20, 20))

    zonen = conn.execute(
        "SELECT zonen_nr, flaeche_m2, flaeche_wirksam_m2 FROM boris.zonen_flurstueck(%s)", (flurstueck,)
    ).fetchall()
    assert [(z, float(a), float(w)) for z, a, w in zonen] == [
        ("W-niedrig", 200, 200),  # gleicher Rang wie W-hoch, niedrigerer Wert gewinnt
        ("W-hoch", 200, 0),
        ("G", 400, 200),          # nur die rechte Hälfte bleibt wirksam
        ("LF", 400, 0),           # vollständig von baureifem Land überdeckt
    ]

    stichtag, flaeche, brw, bodenwert, abdeckung, anzahl, ueberlagert = conn.execute(
        "SELECT * FROM boris.bodenwert_flurstueck(%s)", (flurstueck,)
    ).fetchone()
    assert str(stichtag) == "2026-01-01"
    assert brw == 175                # (200 × 50 + 200 × 300) / 400
    assert bodenwert == 70_000       # 400 m² × 175 €/m²
    assert abdeckung == 1 and anzahl == 2 and ueberlagert
    conn.rollback()

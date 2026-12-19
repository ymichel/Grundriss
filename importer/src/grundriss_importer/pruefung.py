"""Kennzahlen je Land (für Testläufe) und Entfernen aller Daten eines Landes."""

from __future__ import annotations

import shutil
from pathlib import Path

import psycopg

from .db import PARTITIONIERT, partition

ABFRAGEN = [
    ("Flurstücke", """
        SELECT count(*), count(DISTINCT kennzeichen), round(sum(amtliche_flaeche) / 1e6, 1),
               round((sum(ST_Area(geom)) / 1e6)::numeric, 1), count(*) FILTER (WHERE NOT ST_IsValid(geom)),
               count(gemarkung), count(flur), count(zaehler), count(lage), count(nutzung_text),
               min(alkis_beginn), max(alkis_beginn)
        FROM alkis.flurstueck_aktuell WHERE land = %(land)s""",
     "anzahl, kennzeichen eindeutig, km² amtlich, km² Geometrie (UTM33), ungültig, mit Gemarkung, Flur, Zähler, Lage, Nutzung, älteste/jüngste Fortführung"),
    ("Lage (WGS84)", """
        SELECT round(ST_XMin(e)::numeric, 2), round(ST_YMin(e)::numeric, 2), round(ST_XMax(e)::numeric, 2), round(ST_YMax(e)::numeric, 2)
        FROM (SELECT ST_Transform(ST_SetSRID(ST_Extent(geom), 25833), 4326) e FROM alkis.flurstueck_aktuell WHERE land = %(land)s) x""",
     "Ausdehnung lon/lat min, max"),
    ("Flächenabweichung", """
        SELECT count(*) FILTER (WHERE abs(ST_Area(geom) / nullif(amtliche_flaeche, 0) - 1) > 0.05 AND amtliche_flaeche > 100)
        FROM alkis.flurstueck_aktuell WHERE land = %(land)s""",
     "Flurstücke > 100 m² mit mehr als 5 % Abweichung Geometrie zu amtlich"),
    ("Adressen", "SELECT count(*), count(DISTINCT gemeinde) FROM adresse.adresse WHERE land = %(land)s",
     "anzahl, Gemeinden"),
    ("Bodenrichtwerte", """
        SELECT count(*), count(DISTINCT stichtag), max(stichtag) FROM boris.brw_zone_aktuell WHERE land = %(land)s""",
     "Zonen, Stichtage, neuester"),
    ("Beispiele", """
        SELECT string_agg(format('%%s | %%s %%s/%%s | %%s m² | %%s', kennzeichen, gemarkung, zaehler, nenner, amtliche_flaeche, lage), E'\\n  ')
        FROM (SELECT * FROM alkis.flurstueck_aktuell WHERE land = %(land)s AND lage ~ '\\d' LIMIT 3) x""",
     ""),
]


def kennzahlen(conn: psycopg.Connection, land: str) -> list[str]:
    zeilen = []
    for titel, sql, erklaerung in ABFRAGEN:
        werte = conn.execute(sql, {"land": land}).fetchone()
        zeilen.append(f"{titel}: {', '.join(str(w) for w in werte)}" + (f"   ({erklaerung})" if erklaerung else ""))
    return zeilen


# Datenart -> (Tabelle, Quelle in meta.import_lauf)
ARTEN = {
    "flurstuecke": ("alkis.flurstueck", "alkis_flurstuecke"),
    "adressen": ("adresse.adresse", "adressen"),
    "bodenrichtwerte": ("boris.brw_zone", "boris"),
    "gebaeude": ("gebaeude.gebaeude", "lod2"),
    "bplaene": ("bplan.plan", "bplan"),
}


def bestand_zaehlen(conn: psycopg.Connection, land: str, art: str) -> None:
    """Zählstand für die Seite /daten neu ermitteln (nach jedem Import)."""
    with conn.transaction():
        conn.execute("SELECT meta.bestand_aktualisieren(%s, %s)", (land, ARTEN[art][1]))


def entfernen(conn: psycopg.Connection, land: str, art: str | None = None, test: bool = True) -> tuple[str, list[str]]:
    """Löscht alle Daten eines Landes (oder nur eine Datenart) samt Historie. Die Importläufe bleiben als Protokoll.

    Gibt die Meldung und die Datenarten zurück, bei denen wirklich etwas gelöscht wurde.
    """
    arten = [art] if art else list(ARTEN)
    vermerk = ("Testlauf, " if test else "") + "Daten am "
    teile, betroffen = [], []
    # Partitionen zuletzt: TRUNCATE sperrt sie bis zum Ende der Transaktion
    arten.sort(key=lambda a: ARTEN[a][0] in PARTITIONIERT)
    with conn.transaction():
        # vorab zählen, damit die Sperre kurz bleibt
        anzahl = {a: conn.execute(f"SELECT count(*) FROM {partition(ARTEN[a][0], land)}").fetchone()[0]
                  for a in arten if ARTEN[a][0] in PARTITIONIERT}
        for a in arten:
            tabelle, quelle = ARTEN[a]
            if a in anzahl:
                n = anzahl[a]
                if a == "flurstuecke":
                    conn.execute("DELETE FROM bplan.grz_abgleich WHERE land = %s", (land,))
                if n:
                    conn.execute(f"TRUNCATE {partition(tabelle, land)}")
            else:
                n = conn.execute(f"DELETE FROM {tabelle} WHERE land = %s", (land,)).rowcount
                if a == "bplaene":
                    conn.execute("DELETE FROM bplan.baugebiet WHERE land = %s", (land,))
            conn.execute("UPDATE meta.import_lauf SET bemerkung = concat_ws('; ', bemerkung, %s || current_date || ' entfernt') "
                         "WHERE land = %s AND quelle = %s AND coalesce(bemerkung, '') NOT LIKE '%%entfernt%%'",
                         (vermerk, land, quelle))
            conn.execute("DELETE FROM meta.bestand WHERE land = %s AND quelle = %s", (land, quelle))
            teile.append(f"{n} {a}")
            if n:
                betroffen.append(a)
    return f"{land} entfernt: " + ", ".join(teile), betroffen


def rohdaten_loeschen(data_dir: Path, land: str, art: str | None = None) -> str:
    """Löscht die heruntergeladenen Rohdaten eines Landes (raw/<Land> bzw. raw/<Land>/<Quelle>)."""
    if not (len(land) == 2 and land.isalpha() and land.isupper() and land != "DE"):
        raise ValueError(f"ungültiges Land: {land!r}")
    ordner = data_dir / "raw" / land
    if art:
        ordner = ordner / ARTEN[art][1]
    if ordner.is_symlink() or not ordner.is_dir():
        return "keine Rohdaten vorhanden"
    groesse = sum(f.stat().st_size for f in ordner.rglob("*") if f.is_file())
    shutil.rmtree(ordner)
    return f"Rohdaten gelöscht: {groesse / 1e9:.1f} GB"


def platz_freigeben(conn: psycopg.Connection, data_dir: Path, arten: list[str]) -> None:
    """Gibt den Platz gelöschter Zeilen an das Betriebssystem zurück (VACUUM FULL).

    Ein DELETE allein macht den Platz nur innerhalb der Datenbank wieder nutzbar. VACUUM FULL schreibt jede
    Tabelle neu; sie ist so lange gesperrt, und es braucht vorübergehend Platz für die Kopie. Nötig ist das nur
    bei den kleinen Tabellen: geleerte Partitionen geben ihren Platz sofort frei.
    """
    arten = [a for a in arten if ARTEN[a][0] not in PARTITIONIERT]
    conn.commit()
    conn.autocommit = True
    vorher = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    for a in arten:
        tabelle = ARTEN[a][0]
        groesse = conn.execute("SELECT pg_total_relation_size(%s::regclass)", (tabelle,)).fetchone()[0]
        print(f"Plattenplatz freigeben, Tabelle {tabelle} ({groesse / 1e9:.1f} GB) …", flush=True)
        if shutil.disk_usage(data_dir).free < 1.2 * groesse:
            print("  zu wenig freier Platz für das Neuschreiben, nur zur Wiederverwendung freigegeben", flush=True)
            conn.execute(f"VACUUM (ANALYZE) {tabelle}")
        else:
            conn.execute(f"VACUUM (FULL, ANALYZE) {tabelle}")
    nachher = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    print(f"Datenbank: {vorher / 1e9:.1f} GB -> {nachher / 1e9:.1f} GB", flush=True)

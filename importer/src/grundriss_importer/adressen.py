"""Adressen für die Suche, je Land komplett ersetzt (keine Historie, nur Suchhilfe).

Berlin:      WFS https://gdi.berlin.de/services/wfs/adressen_berlin (amtliche Adressen), dl-de/zero-2.0
Brandenburg: Lagebezeichnungen der Gebäude (GebauedeBauwerk) und Flurstücke aus den
             AdV-ALKIS-Shape-Paketen des LGB, die der Flurstücks-Import schon geladen hat.
Baden-Württemberg: amtliche Hauskoordinaten des LGL (hk_bw.zip), dl-de/by-2.0
Hessen:      Lagebezeichnungen der Flurstücke (schon in alkis.flurstueck). Die amtlichen
             Hauskoordinaten gibt es nur als Suchdienst (höchstens 10.000 Treffer, kein Paging).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import psycopg
import pyogrio

from . import bw_opendata, lgb_shape, wfs
from .db import partition
from .wfs import WfsQuelle

QUELLE = "adressen"
BE_WFS = WfsQuelle(
    url="https://gdi.berlin.de/services/wfs/adressen_berlin",
    typename="adressen_berlin:adressen_berlin",
    sort_by="adressid",
)
QUELLENANGABE = {
    "BE": "Geoportal Berlin / Adressen Berlin, dl-de/zero-2.0",
    "BB": lgb_shape.QUELLENANGABE,
    "BW": bw_opendata.QUELLENANGABE,
}

# "Bad Doberaner Straße 32a" -> Straße + Hausnummer; die Nummer ist der letzte Teil, der mit einer Ziffer beginnt
HNR_REGEX = r"^(.*\D)\s+(\d+\s*[a-zA-Z]?(\s*[-/]\s*\d+\s*[a-zA-Z]?)?)$"


def _bb_rohdaten(data_dir: Path) -> Path:
    ordner = sorted(p for p in (data_dir / "raw" / "BB" / "alkis_flurstuecke").glob("20*") if "_" not in p.name)
    if not ordner:
        raise SystemExit("Keine Brandenburger ALKIS-Pakete gefunden. Bitte zuerst: grundriss flurstuecke --land BB")
    return ordner[-1]


def nur_aus_flurstuecken(conn: psycopg.Connection, land: str) -> dict:
    from .alkis_flurstuecke import QUELLENANGABE as FS_QUELLEN
    """Adressen aus den Lagebezeichnungen der aktuellen Flurstücke (eine Lage kann mehrere
    durch Komma getrennte Adressen enthalten). Punkt: Mittelpunkt des Flurstücks."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT max(import_lauf_von), count(*) FROM alkis.flurstueck WHERE land = %s AND gueltig_bis IS NULL",
                    (land,))
        quelllauf, anzahl_fs = cur.fetchone()
        if not anzahl_fs:
            raise SystemExit(f"Keine Flurstücke für {land}. Bitte zuerst: grundriss flurstuecke --land {land}")
        cur.execute(
            """INSERT INTO meta.import_lauf (quelle, land, stichtag, quelle_url, anzahl_quelle, quellenangabe)
               SELECT %s, %s, stichtag, quelle_url, %s, %s FROM meta.import_lauf WHERE id = %s RETURNING id""",
            (QUELLE, land, anzahl_fs, FS_QUELLEN[land], quelllauf),
        )
        lauf = cur.fetchone()[0]
        cur.execute("DELETE FROM adresse.adresse WHERE land = %s", (land,))
        cur.execute(
            f"""
            -- Lagen wie „Römerberg 6, 6a, 8; Saalgasse 20, 28“: Gruppen durch Semikolon, innerhalb einer
            -- Gruppe erben reine Hausnummern die Straße des ersten Teils
            WITH teile AS (
                SELECT CASE WHEN trim(t) ~ '^\\d' AND s.strasse IS NOT NULL THEN s.strasse || ' ' || trim(t) ELSE trim(t) END AS lage,
                       f.gemeinde, f.gemeinde_nr, f.amtliche_flaeche, f.geom
                FROM alkis.flurstueck_aktuell f,
                     regexp_split_to_table(f.lage, '\\s*;\\s*') g,
                     LATERAL (SELECT (regexp_match(trim(split_part(g, ',', 1)), '{HNR_REGEX}'))[1] AS strasse) s,
                     regexp_split_to_table(g, '\\s*,\\s*') t
                WHERE f.land = %(land)s AND f.lage ~ '\\d'
            ), eindeutig AS (
                SELECT DISTINCT ON (gemeinde_nr, lage) lage, gemeinde, ST_PointOnSurface(geom) AS geom
                FROM teile WHERE lage ~ '{HNR_REGEX}' AND lage !~ '^[a-zäöü]'  -- nicht 'südlich …', 'gegenüber …'
                ORDER BY gemeinde_nr, lage, amtliche_flaeche
            )
            INSERT INTO adresse.adresse (land, strasse, hausnummer, ort, gemeinde, quelle, suchtext, geom, import_lauf)
            SELECT %(land)s, m[1], regexp_replace(m[2], '\\s+', '', 'g'), gemeinde, gemeinde, 'alkis_flurstueck',
                   adresse.normalisieren(concat_ws(' ', m[1], regexp_replace(m[2], '\\s+', '', 'g'), gemeinde)),
                   geom, %(lauf)s
            FROM eindeutig, LATERAL regexp_match(lage, '{HNR_REGEX}') m
            """,
            {"land": land, "lauf": lauf},
        )
        anzahl = cur.rowcount
        cur.execute("UPDATE meta.import_lauf SET beendet = clock_timestamp(), status = 'ok', anzahl_neu = %s, "
                    "bemerkung = 'aus Lagebezeichnungen der Flurstücke' WHERE id = %s", (anzahl, lauf))
    conn.autocommit = True
    conn.execute(f"VACUUM (ANALYZE) {partition('adresse.adresse', land)}")
    conn.autocommit = False
    return {"import_lauf": lauf, "anzahl": anzahl}


def hauskoordinaten_bw(conn: psycopg.Connection, ordner: Path) -> dict:
    meta = json.loads((ordner / "meta.json").read_text(encoding="utf-8"))
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE hk (strasse text, hausnummer text, gemeinde text, ost float8, nord float8) ON COMMIT DROP")
        with cur.copy("COPY hk FROM STDIN") as cp:
            for zeile in bw_opendata.adressen_lesen(ordner):
                cp.write_row(zeile)
        cur.execute("SELECT count(*) FROM hk")
        anzahl_roh = cur.fetchone()[0]
        if anzahl_roh < 1_000_000:
            raise RuntimeError(f"Hauskoordinaten BW: nur {anzahl_roh} Adressen, Abruf unvollständig?")
        cur.execute(
            """INSERT INTO meta.import_lauf (quelle, land, stichtag, quelle_url, rohdaten, anzahl_quelle, quellenangabe)
               VALUES (%s, 'BW', %s, %s, %s, %s, %s) RETURNING id""",
            (QUELLE, date.fromisoformat(meta["stand"]), meta["url"], str(ordner), anzahl_roh, QUELLENANGABE["BW"]))
        lauf = cur.fetchone()[0]
        cur.execute("DELETE FROM adresse.adresse WHERE land = 'BW'")
        cur.execute(
            """INSERT INTO adresse.adresse (land, strasse, hausnummer, ort, gemeinde, quelle, suchtext, geom, import_lauf)
               SELECT 'BW', strasse, hausnummer, gemeinde, gemeinde, 'hauskoordinaten',
                      adresse.normalisieren(concat_ws(' ', strasse, hausnummer, gemeinde)),
                      ST_Transform(ST_SetSRID(ST_MakePoint(ost, nord), 25832), 25833), %s
               FROM hk""", (lauf,))
        anzahl = cur.rowcount
        cur.execute("UPDATE meta.import_lauf SET beendet = clock_timestamp(), status = 'ok', anzahl_neu = %s WHERE id = %s",
                    (anzahl, lauf))
    conn.autocommit = True
    conn.execute(f"VACUUM (ANALYZE) {partition('adresse.adresse', 'BW')}")
    conn.autocommit = False
    return {"import_lauf": lauf, "anzahl": anzahl}


def importieren(conn: psycopg.Connection, data_dir: Path, land: str, abrufdatum: date,
                nur_download: bool = False, nur_import: bool = False) -> dict | None:
    if land == "BW":
        basis = data_dir / "raw" / "BW" / QUELLE
        if not nur_import:
            bw_opendata.adressen_herunterladen(basis)
        return None if nur_download else hauskoordinaten_bw(conn, lgb_shape.neuester_ordner(basis))
    if nur_download:
        # außer BW hat nur Berlin eine eigene Quelle, überall sonst stammen die Adressen aus den Flurstücken
        if land == "BE":
            wfs.herunterladen(BE_WFS, data_dir / "raw" / "BE" / QUELLE / abrufdatum.isoformat())
        return None
    if land not in ("BE", "BB"):
        return nur_aus_flurstuecken(conn, land)
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS staging.adresse")
        cur.execute("CREATE UNLOGGED TABLE staging.adresse (attribute jsonb, geojson text, wkb bytea)")
        if land == "BE":
            ordner = data_dir / "raw" / "BE" / QUELLE / abrufdatum.isoformat()
            meta = (json.loads((ordner / "meta.json").read_text(encoding="utf-8")) if nur_import
                    else wfs.herunterladen(BE_WFS, ordner))
            url = BE_WFS.url
            with cur.copy("COPY staging.adresse (attribute, geojson) FROM STDIN") as cp:
                for f in wfs.features_lesen(ordner):
                    cp.write_row((json.dumps(f["properties"], ensure_ascii=False), json.dumps(f["geometry"])))
        else:
            ordner = _bb_rohdaten(data_dir)
            meta = json.loads((ordner / "meta.json").read_text(encoding="utf-8"))
            url = lgb_shape.BASIS_URL
            with cur.copy("COPY staging.adresse (attribute, wkb) FROM STDIN") as cp:
                for zip_ in sorted(ordner.glob("alkis_shape_*.zip")):
                    m, _, geoms, felder = pyogrio.raw.read(
                        f"/vsizip/{zip_}/GebauedeBauwerk.shp", columns=["lagebeztxt", "gmdschl"], encoding="UTF-8"
                    )
                    namen = list(m["fields"])
                    for i, g in enumerate(geoms):
                        attr = {n: felder[j][i] for j, n in enumerate(namen)}
                        if attr["lagebeztxt"] and g is not None:
                            cp.write_row((json.dumps(attr, ensure_ascii=False), g))
        conn.commit()
        cur.execute("SELECT count(*) FROM staging.adresse")
        anzahl_roh = cur.fetchone()[0]
        print(f"  {anzahl_roh} Rohadressen in staging")
    conn.commit()

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """INSERT INTO meta.import_lauf (quelle, land, stichtag, quelle_url, rohdaten, anzahl_quelle, quellenangabe)
               VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (QUELLE, land, date.fromisoformat((meta.get("stand") or meta["abgerufen"])[:10]), url, str(ordner),
             anzahl_roh, QUELLENANGABE[land]),
        )
        lauf = cur.fetchone()[0]
        cur.execute("DELETE FROM adresse.adresse WHERE land = %s", (land,))
        if land == "BE":
            cur.execute(
                """
                INSERT INTO adresse.adresse (land, strasse, hausnummer, plz, ort, gemeinde, quelle, suchtext, geom, import_lauf)
                SELECT 'BE', a->>'str_name', concat(a->>'hnr', a->>'hnr_zusatz'), a->>'plz', a->>'ort_name',
                       a->>'bez_name', 'adressen_berlin',
                       adresse.normalisieren(concat_ws(' ', a->>'str_name', concat(a->>'hnr', a->>'hnr_zusatz'),
                                                       a->>'plz', a->>'ort_name', a->>'bez_name', 'berlin')),
                       ST_SetSRID(ST_GeomFromGeoJSON(geojson), 25833), %s
                FROM staging.adresse, LATERAL (SELECT attribute AS a) x
                WHERE a->>'str_name' IS NOT NULL
                """,
                (lauf,),
            )
        else:
            # Gebäudeadressen (Mittelpunkt des Gebäudes); eine Lagebezeichnung kann mehrere,
            # durch Komma getrennte Adressen enthalten. Gemeindename über die Flurstücke.
            cur.execute(
                """CREATE TEMP TABLE gemeindename ON COMMIT DROP AS
                   SELECT DISTINCT ON (gemeinde_nr) gemeinde_nr, gemeinde
                   FROM alkis.flurstueck_aktuell WHERE land = 'BB'"""
            )
            cur.execute(
                f"""
                WITH roh AS (
                    SELECT trim(teil) AS lage, s.attribute->>'gmdschl' AS gmd,
                           ST_PointOnSurface(ST_SetSRID(ST_GeomFromWKB(s.wkb), 25833)) AS geom
                    FROM staging.adresse s, regexp_split_to_table(s.attribute->>'lagebeztxt', '\\s*,\\s*') teil
                    WHERE trim(teil) ~ '{HNR_REGEX}'
                ), geb AS (
                    SELECT DISTINCT ON (gmd, lage) * FROM roh ORDER BY gmd, lage
                ), flst AS (
                    -- Flurstücke mit Hausnummer in der Lage, deren Adresse kein Gebäude hat (z. B. unbebaut)
                    SELECT DISTINCT ON (f.gemeinde_nr, f.lage) f.lage, f.gemeinde_nr AS gmd, ST_PointOnSurface(f.geom) AS geom
                    FROM alkis.flurstueck_aktuell f
                    WHERE f.land = 'BB' AND f.lage ~ '{HNR_REGEX}'
                      AND NOT EXISTS (SELECT 1 FROM geb WHERE geb.gmd = f.gemeinde_nr AND geb.lage = f.lage)
                    ORDER BY f.gemeinde_nr, f.lage, f.amtliche_flaeche DESC
                ), alle AS (
                    SELECT lage, gmd, geom, 'alkis_gebaeude' AS quelle FROM geb
                    UNION ALL SELECT lage, gmd, geom, 'alkis_flurstueck' FROM flst
                )
                INSERT INTO adresse.adresse (land, strasse, hausnummer, ort, gemeinde, quelle, suchtext, geom, import_lauf)
                SELECT 'BB', m[1], regexp_replace(m[2], '\\s+', '', 'g'), g.gemeinde, g.gemeinde, alle.quelle,
                       adresse.normalisieren(concat_ws(' ', m[1], regexp_replace(m[2], '\\s+', '', 'g'), g.gemeinde)),
                       alle.geom, %s
                FROM alle LEFT JOIN gemeindename g ON g.gemeinde_nr = alle.gmd,
                     LATERAL regexp_match(alle.lage, '{HNR_REGEX}') m
                """,
                (lauf,),
            )
        cur.execute("SELECT count(*), count(*) FILTER (WHERE quelle = 'alkis_flurstueck') FROM adresse.adresse WHERE land = %s", (land,))
        anzahl, aus_flurstueck = cur.fetchone()
        cur.execute(
            "UPDATE meta.import_lauf SET beendet = clock_timestamp(), status = 'ok', anzahl_neu = %s, bemerkung = %s WHERE id = %s",
            (anzahl, f"{aus_flurstueck} Adressen aus Flurstücks-Lagen" if land == "BB" else None, lauf),
        )
        cur.execute("DROP TABLE staging.adresse")
    conn.autocommit = True
    conn.execute(f"VACUUM (ANALYZE) {partition('adresse.adresse', land)}")
    conn.autocommit = False
    return {"import_lauf": lauf, "anzahl": anzahl}

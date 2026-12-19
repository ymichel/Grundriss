"""ALKIS-Flurstücke importieren, mit Historie (gueltig_von/gueltig_bis und Hash).

Ablauf:
1. Download in den Rohdaten-Ordner (GRUNDRISS_DATA_DIR):
   Berlin aus dem WFS (Ordner je Abruftag), Brandenburg als Shape-Pakete des LGB (Ordner je Datenstand).
2. Rohdaten per COPY in staging.alkis_flurstueck laden.
3. In einer Transaktion abgleichen: Versionen mit geändertem Hash oder ohne Gegenstück in
   der Quelle bekommen gueltig_bis = Stichtag; neue und geänderte Objekte eine neue Version
   mit gueltig_von = Stichtag. Unveränderte Objekte bleiben unberührt.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import psycopg

from . import bw_opendata, lgb_shape, sh_flurstuecke, wfs
from .db import partition
from .wfs import WfsQuelle

QUELLE = "alkis_flurstuecke"

WFS = {
    # Datenlizenz Deutschland – Zero – 2.0, Senatsverwaltung für Stadtentwicklung, Bauen und Wohnen
    "BE": WfsQuelle(
        url="https://gdi.berlin.de/services/wfs/alkis_flurstuecke",
        typename="alkis_flurstuecke:flurstuecke",
        sort_by="uuid",
    ),
}

# Länder mit dem AdV-Produkt „ALKIS vereinfacht“ als WFS 2.0 (Typ ave:Flurstueck, gleiche Feldnamen).
# Paging mit STARTINDEX und SORTBY=oid funktioniert überall, auch wo der Dienst es nicht meldet.
# (URL, EPSG der Lieferung, Quellenvermerk laut Dienst)
VEREINFACHT = {
    "HE": ("https://www.gds.hessen.de/wfs2/aaa-suite/cgi-bin/alkis/vereinf/wfs", 25832,
           "Hessische Verwaltung für Bodenmanagement und Geoinformation (HVBG), frei nach § 18 HVGG, Daten bearbeitet"),
    "NW": ("https://www.wfs.nrw.de/geobasis/wfs_nw_alkis_vereinfacht", 25832,
           "Geobasis NRW, dl-de/zero-2.0"),
    "NI": ("https://opendata.lgln.niedersachsen.de/doorman/noauth/alkis_wfs_einfach", 25832,
           "LGLN, CC BY 4.0, Daten bearbeitet"),
    "SN": ("https://geodienste.sachsen.de/aaa/public_alkis/vereinf/wfs", 25833,
           "GeoSN (Landesamt für Geobasisinformation Sachsen), dl-de/by-2.0"),
    "MV": ("https://www.geodaten-mv.de/dienste/alkis_wfs_einfach", 25833,
           "© GeoBasis-DE/M-V {jahr}"),
    "RP": ("https://www.geoportal.rlp.de/registry/wfs/519", 25832,
           "©GeoBasis-DE / LVermGeoRP {jahr}, dl-de/by-2-0, www.lvermgeo.rlp.de [Daten bearbeitet]"),
    "ST": ("https://www.geodatenportal.sachsen-anhalt.de/wss/service/ST_LVermGeo_ALKIS_WFS_OpenData/guest", 25832,
           "© GeoBasis-DE / LVermGeo ST, dl-de/by-2.0, Daten bearbeitet"),
    "TH": ("https://www.geoproxy.geoportal-th.de/geoproxy/services/adv_alkis_wfs", 25832,
           "© GDI-Th, CC BY 4.0, Daten bearbeitet"),
    "HH": ("https://geodienste.hamburg.de/WFS_HH_ALKIS_vereinfacht", 25832,
           "Freie und Hansestadt Hamburg, Landesbetrieb Geoinformation und Vermessung (LGV)"),
    "HB": ("https://geodienste.bremen.de/wfs_hduk2958loah3976niun", 25832,
           "Landesamt GeoInformation Bremen, CC BY 4.0, Daten bearbeitet"),
    # nur gespeicherte Abfragen je Gemeinde, siehe sh_flurstuecke
    "SH": (sh_flurstuecke.URL, 25832, "© GeoBasis-DE/LVermGeo SH/CC BY 4.0, Daten bearbeitet"),
    "SL": ("https://geoportal.saarland.de/registry/wfs/414", 25832,
           "© GeoBasis DE/LVGL-SL ({jahr}), dl-de/by-2-0, www.lvgl.saarland.de, Daten bearbeitet"),
}
# Bremen und das Saarland liefern dieselben Felder unter einem eigenen Namen. Der saarländische Dienst
# lehnt SORTBY ab, liefert aber fest nach der laufenden Nummer (FID) sortiert.
TYPNAME = {"HB": "app:flurstuecke", "SL": "ALKIS_ALKIS_WFS_ohne_Eig:Flurstueck"}
OHNE_SORTIERUNG = {"SL"}
for _land, (_url, _srid, _) in VEREINFACHT.items():
    WFS[_land] = WfsQuelle(url=_url, typename=TYPNAME.get(_land, "ave:Flurstueck"), sort_by=None if _land in OHNE_SORTIERUNG else "oid",
                           srs=f"urn:ogc:def:crs:EPSG::{_srid}", seitengroesse=10_000, format="gml")

# Koordinatensystem der Rohdaten, falls nicht ETRS89/UTM33 (wird beim Abgleich transformiert)
QUELL_SRID = {"BW": 25832, **{land: srid for land, (_, srid, _) in VEREINFACHT.items()}}

# Länder mit Shape-Paketen: Ordner und Stichtag nach dem Datenstand der Pakete, nicht nach dem Abruftag
PAKETE = {"BB": lgb_shape, "BW": bw_opendata}
LAENDER = ["BE", *PAKETE, *VEREINFACHT]

# Je Land: SQL-Ausdruck für jede Zielspalte, bezogen auf s.properties (jsonb) der Staging-Tabelle
SPALTEN = {
    "BE": {
        "kennzeichen": "p->>'fsko'",
        "gemarkung_nr": "nullif(p->>'gmk', '')",
        "gemarkung": "nullif(p->>'namgmk', '')",
        "flur": "nullif(p->>'fln', '')",
        "zaehler": "nullif(p->>'zae', '')",
        "nenner": "nullif(p->>'nen', '')",
        "gemeinde_nr": "nullif(p->>'gdz', '')",
        "gemeinde": "nullif(p->>'namgem', '')",
        "amtliche_flaeche": "(p->>'afl')::numeric(14, 2)",
        "entstehung": "(p->>'zde')::date",
        "zustaendige_stelle": "nullif(p->>'dst', '')",
        "alkis_beginn": "(p->>'beg')::date",
        "lage": "NULL::text",
        "nutzung_text": "NULL::text",
    },
    # AdV-ALKIS-Shape des LGB
    "BB": {
        "kennzeichen": "p->>'flstkennz'",
        "gemarkung_nr": "nullif(p->>'gemaschl', '')",
        "gemarkung": "nullif(p->>'gemarkung', '')",
        "flur": "nullif(ltrim(right(p->>'flurschl', 3), '0'), '')",  # '120401040' -> '40'
        "zaehler": "nullif(p->>'flstnrzae', '')",
        "nenner": "nullif(p->>'flstnrnen', '')",
        "gemeinde_nr": "nullif(p->>'gmdschl', '')",
        "gemeinde": "nullif(p->>'gemeinde', '')",
        "amtliche_flaeche": "(p->>'flaeche')::numeric(14, 2)",
        "entstehung": "NULL::date",
        "zustaendige_stelle": "NULL::text",
        "alkis_beginn": "left(p->>'aktualit', 10)::date",                # '2024-06-04Z'
        "lage": "nullif(p->>'lagebeztxt', '')",
        "nutzung_text": "nullif(p->>'tntext', '')",
    },
}
# ALKIS vereinfacht (WFS): wie das AdV-Shape, aber nicht jedes Land liefert jedes Feld.
# Fehlendes wird aus dem Flurstückskennzeichen abgeleitet (LLGGGGFFFZZZZZNNNN__, '_' = leer).
# Thüringen (Schema 1.0) hat nur flurstnr ('701/2'), Sachsen keine Fluren.
_FLUR = "coalesce(right(nullif(p->>'flurschl', ''), 3), substr(p->>'flstkennz', 7, 3))"
SPALTEN_VEREINFACHT = {
    "kennzeichen": "p->>'flstkennz'",
    "gemarkung_nr": "coalesce(nullif(p->>'gemaschl', ''), left(p->>'flstkennz', 6))",
    "gemarkung": "nullif(p->>'gemarkung', '')",
    "flur": f"nullif(ltrim(replace({_FLUR}, '_', ''), '0'), '')",
    "zaehler": "coalesce(nullif(p->>'flstnrzae', ''), nullif(split_part(p->>'flurstnr', '/', 1), ''))",
    "nenner": "coalesce(nullif(p->>'flstnrnen', ''), nullif(split_part(p->>'flurstnr', '/', 2), ''))",
    "gemeinde_nr": "nullif(p->>'gmdschl', '')",
    "gemeinde": "nullif(p->>'gemeinde', '')",
    "amtliche_flaeche": "(p->>'flaeche')::numeric(14, 2)",
    "entstehung": "NULL::date",
    "zustaendige_stelle": "NULL::text",
    "alkis_beginn": "left(p->>'aktualit', 10)::date",
    "lage": "nullif(p->>'lagebeztxt', '')",
    "nutzung_text": "nullif(coalesce(p->>'tntext', p->>'tntxt'), '')",
}

QUELLENANGABE = {
    "BE": "Geoportal Berlin / ALKIS Berlin Flurstücke, dl-de/zero-2.0",
    **{land: modul.QUELLENANGABE for land, modul in PAKETE.items()},
}
SPALTEN["BW"] = SPALTEN_VEREINFACHT  # dieselben Felder, ohne Schlüssel für Gemarkung und Flur

for _land, (_, _, _vermerk) in VEREINFACHT.items():
    SPALTEN[_land] = SPALTEN_VEREINFACHT
    QUELLENANGABE[_land] = _vermerk.replace("{jahr}", str(date.today().year))
SPALTEN["HB"] = {**SPALTEN_VEREINFACHT, "gemeinde": "nullif(regexp_replace(p->>'gemeinde', '^Stadtgemeinde ', ''), '')"}

# Saarland: hinter der Hausnummer steht der Schlüssel des Ortsteils ('Ringstraße 11, Ortsteil 0020')
SPALTEN["SL"] = {**SPALTEN_VEREINFACHT, "lage": "nullif(regexp_replace(p->>'lagebeztxt', ',? *Ortsteil [0-9]+', '', 'g'), '')"}

HASH_SPALTEN = [
    "kennzeichen", "gemarkung_nr", "gemarkung", "flur", "zaehler", "nenner", "gemeinde_nr",
    "gemeinde", "amtliche_flaeche", "entstehung", "zustaendige_stelle", "alkis_beginn", "lage", "nutzung_text", "geom",
]


@dataclass
class Ergebnis:
    import_lauf: int
    anzahl_quelle: int
    neu: int
    geaendert: int
    entfallen: int
    unveraendert: int
    ungueltige_geometrien: int


def rohdaten_ordner(data_dir: Path, land: str, abrufdatum: date, limit: int | None) -> Path:
    name = abrufdatum.isoformat() + (f"_test-{limit}" if limit else "")
    return data_dir / "raw" / land / QUELLE / name


def staging_laden(conn: psycopg.Connection, land: str, ordner: Path) -> int:
    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.alkis_flurstueck")
        n = 0
        with cur.copy("COPY staging.alkis_flurstueck (objekt_id, properties, geojson, wkb) FROM STDIN") as copy:
            if land == "BE":
                for f in wfs.features_lesen(ordner):
                    p = f["properties"]
                    copy.write_row((p["uuid"], json.dumps(p, ensure_ascii=False), json.dumps(f["geometry"]), None))
                    n += 1
            elif land in WFS:
                for p, wkb in wfs.gml_lesen(ordner):
                    p = {k.lower(): w for k, w in p.items()}  # das Saarland schreibt die Feldnamen groß
                    copy.write_row((p["idflurst"], json.dumps(p, ensure_ascii=False), None, wkb))
                    n += 1
            else:
                for p, wkb in PAKETE[land].flurstuecke_lesen(ordner):
                    copy.write_row((p["idflurst"], json.dumps(p, ensure_ascii=False), None, wkb))
                    n += 1
    conn.commit()
    print(f"  {n} Objekte in staging geladen")
    return n


def abgleichen(
    conn: psycopg.Connection,
    land: str,
    stichtag: date,
    meta: dict,
    ordner: Path,
    erzwingen: bool = False,
) -> Ergebnis:
    spalten = SPALTEN[land]
    ziel_spalten = ", ".join(spalten)
    ausdruecke = ",\n               ".join(f"{expr} AS {name}" for name, expr in spalten.items())
    hash_args = ", ".join(f"n.{c}" for c in HASH_SPALTEN)

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """INSERT INTO meta.import_lauf
                   (quelle, land, stichtag, quelle_url, rohdaten, anzahl_quelle, quellenangabe)
               VALUES (%s, %s, %s, %s, %s, (SELECT count(*) FROM staging.alkis_flurstueck), %s)
               RETURNING id""",
            (QUELLE, land, stichtag, meta["url"], str(ordner), QUELLENANGABE[land]),
        )
        lauf = cur.fetchone()[0]

        cur.execute(
            "SELECT max(gueltig_von), count(*) FILTER (WHERE gueltig_bis IS NULL) "
            "FROM alkis.flurstueck WHERE land = %s",
            (land,),
        )
        letzter_stichtag, anzahl_aktuell = cur.fetchone()
        if letzter_stichtag and stichtag < letzter_stichtag:
            raise RuntimeError(f"Stichtag {stichtag} liegt vor dem letzten Import ({letzter_stichtag})")

        # Duplikate: Brandenburg liefert Flurstücke an Kreisgrenzen teils in zwei Paketen.
        # Erlaubt nur, wenn Geometrie und Attribute (außer Paket und Nutzungstext) gleich sind.
        cur.execute(
            """
            SELECT objekt_id FROM staging.alkis_flurstueck
            GROUP BY objekt_id
            HAVING count(DISTINCT (properties - '_paket' - 'tntext',
                                   coalesce(md5(wkb), md5(geojson)))) > 1
            LIMIT 5
            """
        )
        konflikte = [r[0] for r in cur.fetchall()]
        if konflikte:
            raise RuntimeError(f"Widersprüchliche Duplikate in der Quelle: {', '.join(konflikte)}")

        # Je Objekt eine Zeile; bei Duplikaten gewinnt das Paket des Kreises, zu dem das
        # Flurstück gehört (häufigster Kreisschlüssel im Paket).
        cur.execute(
            """
            CREATE TEMP TABLE quelle ON COMMIT DROP AS
            WITH pk AS (
                SELECT properties->>'_paket' AS paket,
                       mode() WITHIN GROUP (ORDER BY properties->>'kreisschl') AS kreis
                FROM staging.alkis_flurstueck GROUP BY 1
            )
            SELECT DISTINCT ON (s.objekt_id) s.*
            FROM staging.alkis_flurstueck s
            LEFT JOIN pk ON pk.paket IS NOT DISTINCT FROM s.properties->>'_paket'
            ORDER BY s.objekt_id, (s.properties->>'kreisschl' = pk.kreis) DESC NULLS LAST,
                     s.properties->>'_paket'
            """
        )
        cur.execute("SELECT (SELECT count(*) FROM staging.alkis_flurstueck) - count(*) FROM quelle")
        duplikate = cur.fetchone()[0]

        # Typisierte Kopie der Staging-Daten mit Hash
        cur.execute(
            f"""
            CREATE TEMP TABLE neu ON COMMIT DROP AS
            WITH t AS (
                SELECT s.objekt_id,
                       {ausdruecke},
                       ST_Multi(ST_Force2D(ST_Transform(ST_SetSRID(
                           coalesce(ST_GeomFromWKB(s.wkb), ST_GeomFromGeoJSON(s.geojson)), {QUELL_SRID.get(land, 25833)}), 25833)))
                           ::geometry(MultiPolygon, 25833) AS geom
                FROM quelle s, LATERAL (SELECT s.properties AS p) x
            )
            SELECT n.*, alkis.flurstueck_hash({hash_args}) AS hash FROM t n
            """
        )
        cur.execute("CREATE UNIQUE INDEX ON neu (objekt_id)")
        cur.execute("ANALYZE neu")
        cur.execute("SELECT count(*), count(*) FILTER (WHERE NOT ST_IsValid(geom)) FROM neu")
        anzahl_neu_gesamt, ungueltig = cur.fetchone()

        if meta.get("vollstaendig") is False and not erzwingen:
            raise RuntimeError("Rohdaten sind nur ein Ausschnitt (--limit). Abgleich würde Objekte "
                               "fälschlich als entfallen markieren. Mit --erzwingen trotzdem ausführen.")
        if anzahl_aktuell and anzahl_neu_gesamt < 0.9 * anzahl_aktuell and not erzwingen:
            raise RuntimeError(
                f"Quelle hat nur {anzahl_neu_gesamt} Objekte, in der Datenbank sind {anzahl_aktuell} aktuell. "
                "Das sieht nach einem unvollständigen Download aus. Mit --erzwingen trotzdem ausführen."
            )

        # 1. Aktuelle Versionen schließen, die entfallen sind oder sich geändert haben
        cur.execute(
            """
            WITH geschlossen AS (
                UPDATE alkis.flurstueck f
                SET gueltig_bis = %(stichtag)s, import_lauf_bis = %(lauf)s
                WHERE f.land = %(land)s AND f.gueltig_bis IS NULL
                  AND NOT EXISTS (SELECT 1 FROM neu n WHERE n.objekt_id = f.objekt_id AND n.hash = f.hash)
                RETURNING f.objekt_id
            )
            SELECT count(*) FILTER (WHERE n.objekt_id IS NULL),
                   count(*) FILTER (WHERE n.objekt_id IS NOT NULL)
            FROM geschlossen g LEFT JOIN neu n USING (objekt_id)
            """,
            {"stichtag": stichtag, "lauf": lauf, "land": land},
        )
        entfallen, geaendert = cur.fetchone()

        # 2. Neue Versionen für alles, was jetzt keine aktuelle Version mehr hat
        # Erst die Kennungen sammeln, dann einfügen: ein NOT EXISTS gegen die Tabelle, in die gerade
        # geschrieben wird, liest bei leerer Statistik die wachsende Partition für jede Zeile neu.
        cur.execute(
            """CREATE TEMP TABLE einfuegen ON COMMIT DROP AS
               SELECT n.objekt_id FROM neu n
               LEFT JOIN alkis.flurstueck f ON f.land = %(land)s AND f.gueltig_bis IS NULL AND f.objekt_id = n.objekt_id
               WHERE f.objekt_id IS NULL""",
            {"land": land},
        )
        cur.execute("ANALYZE einfuegen")
        cur.execute(
            f"""
            INSERT INTO alkis.flurstueck
                (land, objekt_id, {ziel_spalten}, geom, hash, gueltig_von, import_lauf_von)
            SELECT %(land)s, n.objekt_id, {", ".join("n." + c for c in spalten)}, n.geom, n.hash,
                   %(stichtag)s, %(lauf)s
            FROM neu n WHERE n.objekt_id IN (SELECT objekt_id FROM einfuegen)
            """,
            {"stichtag": stichtag, "lauf": lauf, "land": land},
        )
        eingefuegt = cur.rowcount
        neu = eingefuegt - geaendert
        unveraendert = anzahl_neu_gesamt - eingefuegt

        cur.execute(
            """UPDATE meta.import_lauf
               SET beendet = clock_timestamp(), status = 'ok', anzahl_neu = %s, anzahl_geaendert = %s,
                   anzahl_entfallen = %s, anzahl_unveraendert = %s, bemerkung = %s
               WHERE id = %s""",
            (neu, geaendert, entfallen, unveraendert,
             "; ".join(filter(None, [
                 f"{ungueltig} ungültige Geometrien (unverändert übernommen)" if ungueltig else None,
                 f"{duplikate} doppelte Objekte aus mehreren Paketen zusammengeführt" if duplikate else None,
             ])) or None,
             lauf),
        )

    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.alkis_flurstueck")
    conn.commit()
    conn.autocommit = True
    conn.execute(f"ANALYZE {partition('alkis.flurstueck', land)}")
    conn.autocommit = False

    return Ergebnis(lauf, anzahl_neu_gesamt, neu, geaendert, entfallen, unveraendert, ungueltig)


def importieren(
    conn: psycopg.Connection,
    data_dir: Path,
    land: str,
    abrufdatum: date,
    rohdaten: Path | None = None,
    limit: int | None = None,
    kreise: list[str] | None = None,
    nur_download: bool = False,
    erzwingen: bool = False,
    nur_import: bool = False,
) -> Ergebnis | None:
    basis = data_dir / "raw" / land / QUELLE
    if nur_import:
        rohdaten = rohdaten_ordner(data_dir, land, abrufdatum, limit) if land in WFS else lgb_shape.neuester_ordner(basis)
    if rohdaten:
        ordner = rohdaten
        meta = json.loads((ordner / "meta.json").read_text(encoding="utf-8"))
    elif land in WFS:
        ordner = rohdaten_ordner(data_dir, land, abrufdatum, limit)
        meta = sh_flurstuecke.herunterladen(ordner, limit) if land == "SH" else wfs.herunterladen(WFS[land], ordner, limit)
    elif land == "BB":
        ordner, meta = lgb_shape.herunterladen(basis, kreise)
    elif land == "BW":
        ordner, meta = bw_opendata.herunterladen(basis, limit)
    else:
        raise SystemExit(f"Für {land} gibt es keinen Flurstücks-Importer")
    if nur_download:
        return None

    # WFS (Berlin, Hessen): Tag des Abrufs, die Dienste liefern keinen Datenstand. Brandenburg, Baden-Württemberg: Datenstand der Pakete.
    stichtag = date.fromisoformat(meta["stand"] if land in PAKETE else meta["abgerufen"][:10])
    print(f"Lade {ordner} (Stichtag {stichtag})")
    staging_laden(conn, land, ordner)
    return abgleichen(conn, land, stichtag, meta, ordner, erzwingen)

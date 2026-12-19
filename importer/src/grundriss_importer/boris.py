"""Bodenrichtwerte (BORIS), alle Stichtage, die die Länder als Dienst anbieten.

Berlin:      je Jahrgang ein WFS https://gdi.berlin.de/services/wfs/brw<JAHR> (GeoJSON), dl-de/zero-2.0
Brandenburg: ein WFS https://isk.geobasis-bb.de/ows/boris_wfs mit allen Stichtagen (nur GML),
             Attribute (BR_Bodenrichtwert) und Flächen (BR_BodenrichtwertFlaeche) getrennt, dl-de/by-2.0
Hessen:      je Stichtag ein WFS https://www.gds.hessen.de/wfs2/boris/cgi-bin/brw/<JAHR>/wfs (GML, BRM 2.1,
             Geometrie am Objekt, UTM32), frei nach § 17 Abs. 4 BauGB-AV. Stichtage alle zwei Jahre.

Abgleich je (Land, Stichtag): eine Zone bekommt nur dann eine neue Version, wenn sich ihr Hash
aus Originalattributen und Geometrie ändert. Zonen eines im Lauf enthaltenen Stichtags, die in der
Quelle fehlen, bekommen gueltig_bis. Stichtage, die im Lauf nicht vorkommen, bleiben unberührt.
"""

from __future__ import annotations

import gzip
import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import httpx
import psycopg

from . import wfs
from .wfs import USER_AGENT, WfsQuelle

QUELLE = "boris"
BE_URL = "https://gdi.berlin.de/services/wfs/brw{jahr}"
BB_URL = "https://isk.geobasis-bb.de/ows/boris_wfs"
HE_URL = "https://www.gds.hessen.de/wfs2/boris/cgi-bin/brw/{jahr}/wfs"
# Niedersachsen (mit Bremen): gleiches AdV-Modell wie Hessen, ein Dienst mit dem aktuellen Stichtag
NI_URL = "https://opendata.lgln.niedersachsen.de/doorman/noauth/boris_wfs"
QUELLENANGABE = {
    "BE": "Geoportal Berlin / Bodenrichtwerte (Gutachterausschuss für Grundstückswerte in Berlin), dl-de/zero-2.0",
    "BB": "GeoBasis-DE/LGB, Gutachterausschüsse für Grundstückswerte im Land Brandenburg, dl-de/by-2.0",
    "HE": "Gutachterausschüsse für Immobilienwerte in Hessen / HVBG, BORIS Hessen, frei nach § 17 Abs. 4 BauGB-AV",
    "NI": "Gutachterausschüsse für Grundstückswerte in Niedersachsen / LGLN, BORIS.NI, dl-de/by-2.0",
}
QUELL_SRID = {"HE": 25832, "NI": 25832}

GML = "{http://www.opengis.net/gml/3.2}"
WFS_NS = "{http://www.opengis.net/wfs/2.0}"
ADV = "{http://www.adv-online.de/namespaces/adv/gid/7.1}"
BR = "{http://www.adv-online.de/namespaces/adv/br/3.0}"
XLINK = "{http://www.w3.org/1999/xlink}href"


@dataclass
class Ergebnis:
    import_lauf: int
    stichtage: int
    anzahl_quelle: int
    neu: int
    geaendert: int
    entfallen: int
    unveraendert: int
    ohne_geometrie: int


# --------------------------------------------------------------------------- Download

def _be_jahrgaenge(client: httpx.Client, bis: int) -> dict[int, str]:
    """Jahr -> Featuretype-Name für alle Berliner Jahrgänge, die der Server anbietet."""
    gefunden = {}
    for jahr in range(2002, bis + 1):
        r = client.get(BE_URL.format(jahr=jahr), params={"SERVICE": "WFS", "REQUEST": "GetCapabilities"})
        if r.status_code != 200:
            continue
        name = re.search(r"<Name>([^<]+)</Name>", r.text)
        if name:
            gefunden[jahr] = name.group(1)
    return gefunden


def herunterladen(basis: Path, land: str, abrufdatum: date, jahre: list[int] | None = None) -> tuple[Path, dict]:
    ordner = basis / (abrufdatum.isoformat() + (f"_jahre-{'-'.join(map(str, jahre))}" if jahre else ""))
    teile: dict[str, dict] = {}
    if land == "BE":
        with httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}) as client:
            jahrgaenge = _be_jahrgaenge(client, abrufdatum.year + 1)
        if jahre:
            jahrgaenge = {j: t for j, t in jahrgaenge.items() if j in jahre}
        print(f"BORIS Berlin: {len(jahrgaenge)} Jahrgänge ({min(jahrgaenge)}–{max(jahrgaenge)}) -> {ordner}")
        for jahr, typename in sorted(jahrgaenge.items()):
            q = WfsQuelle(url=BE_URL.format(jahr=jahr), typename=typename, sort_by="brwid")
            teile[str(jahr)] = wfs.herunterladen(q, ordner / str(jahr))
    elif land == "BB":
        if jahre:
            raise SystemExit("--jahre gibt es nur für Berlin")
        print(f"BORIS Brandenburg -> {ordner}")
        for typ in ("BR_Bodenrichtwert", "BR_BodenrichtwertFlaeche"):
            # Der Dienst kann nicht sortieren. Das Paging ist trotzdem reproduzierbar; die
            # Vollständigkeit wird beim Lesen geprüft (jede ID genau einmal).
            q = WfsQuelle(url=BB_URL, typename=f"br:{typ}", sort_by=None, seitengroesse=5000, format="gml")
            teile[typ] = wfs.herunterladen(q, ordner / typ)
    elif land == "HE":
        with httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}) as client:
            vorhanden = [j for j in range(2008, abrufdatum.year + 2)
                         if client.get(HE_URL.format(jahr=j), params={"SERVICE": "WFS", "REQUEST": "GetCapabilities"}).status_code == 200]
        if jahre:
            vorhanden = [j for j in vorhanden if j in jahre]
        print(f"BORIS Hessen: Stichtage {', '.join(map(str, vorhanden))} -> {ordner}")
        for jahr in vorhanden:
            # ohne Sortierung (Dienst ignoriert SORTBY); Vollständigkeit wird beim Lesen geprüft
            q = WfsQuelle(url=HE_URL.format(jahr=jahr), typename="boris:BR_BodenrichtwertZonal", sort_by=None,
                          srs="urn:ogc:def:crs:EPSG::25832", seitengroesse=5000, format="gml")
            teile[str(jahr)] = wfs.herunterladen(q, ordner / str(jahr))
    elif land == "NI":
        q = WfsQuelle(url=NI_URL, typename="boris:BR_BodenrichtwertZonal", sort_by=None,
                      srs="urn:ogc:def:crs:EPSG::25832", seitengroesse=5000, format="gml")
        teile["aktuell"] = wfs.herunterladen(q, ordner / "aktuell")
    else:
        raise SystemExit(f"Für {land} gibt es keinen BORIS-Importer")

    meta = {
        "land": land,
        "url": {"BB": BB_URL, "BE": BE_URL, "HE": HE_URL, "NI": NI_URL}[land],
        "teile": teile,
        "vollstaendig": not jahre,
        "abgerufen": min(t["abgerufen"] for t in teile.values()),
    }
    (ordner / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return ordner, meta


# --------------------------------------------------------------------------- Lesen

def _lokal(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _blaetter(el: ET.Element, pfad: tuple[str, ...] = ()) -> Iterator[tuple[str, str]]:
    """Alle Blattwerte eines GML-Objekts als (pfad, wert). Typ-Hüllen (Großbuchstabe) fallen weg."""
    for kind in el:
        name = _lokal(kind.tag)
        neuer_pfad = pfad if name[:1].isupper() else pfad + (name,)
        if XLINK in kind.attrib:
            yield ".".join(neuer_pfad), kind.attrib[XLINK].rstrip("/").rsplit("/", 1)[-1].removeprefix("urn:adv:oid:")
        elif len(kind):
            yield from _blaetter(kind, neuer_pfad)
        elif kind.text and kind.text.strip():
            yield ".".join(neuer_pfad), kind.text.strip()


def _members(ordner: Path, endung: str) -> Iterator[ET.Element]:
    for datei in sorted(ordner.glob(f"seite_*.{endung}")):
        with gzip.open(datei, "rb") as f:
            for _, el in ET.iterparse(f):
                if el.tag == WFS_NS + "member":
                    yield list(el)[0]
                    el.clear()


def bb_zonen_lesen(ordner: Path) -> Iterator[tuple[str, str | None, dict]]:
    for obj in _members(ordner / "BR_Bodenrichtwert", "gml.gz"):
        attr: dict = {}
        for k, v in _blaetter(obj):
            if k in attr:
                attr[k] = attr[k] if isinstance(attr[k], list) else [attr[k]]
                attr[k].append(v)
            else:
                attr[k] = v
        attr.pop("identifier", None)
        yield obj.attrib[GML + "id"], attr.get("gehoertZu"), attr


def bb_flaechen_lesen(ordner: Path) -> Iterator[tuple[str, str]]:
    for obj in _members(ordner / "BR_BodenrichtwertFlaeche", "gml.gz"):
        pos = obj.find(ADV + "position")
        if pos is not None and len(pos):
            yield obj.attrib[GML + "id"], ET.tostring(list(pos)[0], encoding="unicode")


def he_zonen_lesen(ordner: Path) -> Iterator[tuple[str, str, dict, str]]:
    """(zone_id, flaeche_id, Attribute, GML der Fläche) je Zone und Stichtag."""
    for jahr_ordner in sorted(p for p in ordner.iterdir() if p.is_dir()):
        for obj in _members(jahr_ordner, "gml.gz"):
            # adv:position, je nach Land im Namensraum gid/6.0 oder 7.1
            pos = next((k for k in obj if _lokal(k.tag) == "position"), None)
            gml = None
            if pos is not None:
                gml = ET.tostring(list(pos)[0], encoding="unicode") if len(pos) else None
                obj.remove(pos)
            attr: dict = {}
            for k, v in _blaetter(obj):
                if k in attr:
                    attr[k] = attr[k] if isinstance(attr[k], list) else [attr[k]]
                    attr[k].append(v)
                else:
                    attr[k] = v
            for k in ("identifier", "inversZu_dientZurDarstellungVon_AP_PTO"):
                attr.pop(k, None)
            zone_id = obj.attrib[GML + "id"]
            yield zone_id, f"{jahr_ordner.name}:{zone_id}", attr, gml


def staging_laden(conn: psycopg.Connection, land: str, ordner: Path) -> int:
    n = 0
    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.boris_brw, staging.boris_flaeche")
        with cur.copy("COPY staging.boris_brw (land, zone_id, flaeche_id, attribute, geojson) FROM STDIN") as cp:
            if land == "BE":
                for jahr_ordner in sorted(p for p in ordner.iterdir() if p.is_dir()):
                    for f in wfs.features_lesen(jahr_ordner):
                        p = f["properties"]
                        cp.write_row(("BE", p["brwid"], None, json.dumps(p, ensure_ascii=False), json.dumps(f["geometry"])))
                        n += 1
            elif land in ("HE", "NI"):
                flaechen = []
                for zone_id, flaeche_id, attr, gml in he_zonen_lesen(ordner):
                    cp.write_row((land, zone_id, flaeche_id, json.dumps(attr, ensure_ascii=False), None))
                    if gml:
                        flaechen.append((flaeche_id, gml))
                    n += 1
            else:
                for zone_id, flaeche_id, attr in bb_zonen_lesen(ordner):
                    cp.write_row(("BB", zone_id, flaeche_id, json.dumps(attr, ensure_ascii=False), None))
                    n += 1
        if land in ("HE", "NI"):
            with cur.copy("COPY staging.boris_flaeche (flaeche_id, gml) FROM STDIN") as cp:
                for row in flaechen:
                    cp.write_row(row)
            teile = json.loads((ordner / "meta.json").read_text())["teile"]
            erwartet = sum(t["anzahl_quelle"] for t in teile.values())
            cur.execute("SELECT count(DISTINCT flaeche_id) FROM staging.boris_brw")
            eindeutig = cur.fetchone()[0]
            if eindeutig != erwartet or n != erwartet:
                raise RuntimeError(f"Zonen unvollständig: {n} gelesen, {eindeutig} eindeutig, {erwartet} erwartet "
                                   "(Paging des Dienstes nicht stabil?). Bitte erneut herunterladen.")
        if land == "BB":
            m = 0
            with cur.copy("COPY staging.boris_flaeche (flaeche_id, gml) FROM STDIN") as cp:
                for fid, gml in bb_flaechen_lesen(ordner):
                    cp.write_row((fid, gml))
                    m += 1
            print(f"  {m} Flächen gelesen")
            cur.execute("SELECT count(*) - count(DISTINCT flaeche_id) FROM staging.boris_flaeche")
            doppelt = cur.fetchone()[0]
            erwartet = json.loads((ordner / "meta.json").read_text())["teile"]["BR_BodenrichtwertFlaeche"]["anzahl_quelle"]
            if doppelt or m != erwartet:
                raise RuntimeError(f"Flächen unvollständig: {m} gelesen, {erwartet} erwartet, {doppelt} doppelt "
                                   "(Paging des Dienstes nicht stabil?). Bitte erneut herunterladen.")
    conn.commit()
    print(f"  {n} Zonen in staging geladen")
    return n


# --------------------------------------------------------------------------- Abgleich

# Typisierung je Land, Ausdrücke über a = attribute (jsonb)
SPALTEN = {
    "BE": {
        "stichtag": "(a->>'stichtag')::date",
        "zonen_nr": "a->>'brwid'",
        "zonen_name": "NULL::text",
        "brw": "(a->>'brw')::numeric",
        # Berlin liefert keinen Entwicklungszustand; er steckt im Nutzungskürzel (LF-…, SF-…)
        "entwicklungszustand": """CASE WHEN a->>'nutzung' LIKE 'LF%' THEN 'LF'
                                       WHEN a->>'nutzung' LIKE 'SF%' THEN 'SF' ELSE 'B' END""",
        "nutzung": "nullif(trim(split_part(a->>'nutzung', ' - ', 2) || CASE WHEN split_part(a->>'nutzung', ' - ', 3) <> '' THEN ' - ' || split_part(a->>'nutzung', ' - ', 3) ELSE '' END), '')",
        "nutzung_code": "nullif(trim(split_part(a->>'nutzung', ' - ', 1)), '')",
        "beitragszustand": "a->>'beitragszustand'",
        "gfz": "(a->>'gfz')::numeric",
        "grz": "NULL::numeric",
        "flaeche_ref": "NULL::numeric",
        "tiefe_ref": "NULL::numeric",
        "vollgeschosse": "NULL::text",
        "gemeinde": "a->>'bezirk'",
    },
    "BB": {
        "stichtag": "(a->>'stichtag')::date",
        "zonen_nr": "a->>'bodenrichtwertNummer'",
        "zonen_name": "a->>'bodenrichtwertzoneName'",
        "brw": "boris.zahl(a->'bodenrichtwert')",
        "entwicklungszustand": "(SELECT kuerzel FROM boris.code_entwicklungszustand WHERE code = a->>'entwicklungszustand')",
        "nutzung": "(SELECT bezeichnung FROM boris.code_art_nutzung WHERE code = a->>'nutzung.art')",
        "nutzung_code": "a->>'nutzung.art'",
        "beitragszustand": "a->>'beitragsrechtlicherZustand'",
        "gfz": "coalesce(boris.zahl(a->'wertrelevanteGeschossflaechenzahl'), boris.zahl(a->'geschossflaechenzahl'))",
        "grz": "boris.zahl(a->'grundflaechenzahl')",
        "flaeche_ref": "boris.zahl(a->'flaeche')",
        "tiefe_ref": "boris.zahl(a->'tiefe')",
        "vollgeschosse": "CASE jsonb_typeof(a->'vollgeschosszahl') WHEN 'array' THEN (SELECT string_agg(e, '–') FROM jsonb_array_elements_text(a->'vollgeschosszahl') e) ELSE a->>'vollgeschosszahl' END",
        # Gemeindeschlüssel (8-stellig); Zonen über mehrere Gemeinden liefern Listen -> kommagetrennt
        "gemeinde": """CASE jsonb_typeof(a->'gemeinde.gemeinde')
                           WHEN 'array' THEN (SELECT string_agg(concat(a->'gemeinde.land'->>i, a->'gemeinde.regierungsbezirk'->>i,
                                                                       a->'gemeinde.kreis'->>i, a->'gemeinde.gemeinde'->>i), ',')
                                              FROM generate_series(0, jsonb_array_length(a->'gemeinde.gemeinde') - 1) i)
                           ELSE concat(a->>'gemeinde.land', a->>'gemeinde.regierungsbezirk',
                                       a->>'gemeinde.kreis', a->>'gemeinde.gemeinde') END""",
    },
}

# Hessen (BRM 2.1): Entwicklungszustand und Nutzung stehen als Kürzel im Objekt
# Zahlen stehen in Hessen und Niedersachsen als <name>.wert (BRM 2.x)
SPALTEN["HE"] = {
    "stichtag": "(a->>'stichtag')::date",
    "zonen_nr": "a->>'bodenrichtwertNummer'",
    "zonen_name": "a->>'bodenrichtwertzoneName'",
    "brw": "boris.zahl(a->'bodenrichtwert')",
    "entwicklungszustand": "a->>'entwicklungszustand'",
    "nutzung": """concat_ws(' – ', CASE a->>'nutzung.art' WHEN 'LW' THEN 'landwirtschaftliche Fläche (LW)'
                       ELSE coalesce((SELECT min(bezeichnung) FROM boris.code_art_nutzung
                                      WHERE bezeichnung LIKE '%(' || (a->>'nutzung.art') || ')'), a->>'nutzung.art') END,
                       a->>'nutzung.ergaenzung')""",
    "nutzung_code": "a->>'nutzung.art'",
    "beitragszustand": "a->>'beitragsAbgabenrechtlicherZustand'",
    "gfz": "boris.zahl(a->'wertrelevanteGeschossflaechenzahl.wert')",
    "grz": "boris.zahl(a->'grundflaechenzahl.wert')",
    "flaeche_ref": "boris.zahl(a->'flaeche.wert')",
    "tiefe_ref": "boris.zahl(a->'tiefe.wert')",
    "vollgeschosse": "CASE jsonb_typeof(a->'geschosszahl.wert') WHEN 'array' THEN (SELECT string_agg(e, '–') FROM jsonb_array_elements_text(a->'geschosszahl.wert') e) ELSE a->>'geschosszahl.wert' END",
    "gemeinde": """CASE jsonb_typeof(a->'gemeinde.kennzeichen.gemeinde')
                       WHEN 'array' THEN (SELECT string_agg(concat(a->'gemeinde.kennzeichen.land'->>i,
                                                                   a->'gemeinde.kennzeichen.regierungsbezirk'->>i,
                                                                   a->'gemeinde.kennzeichen.kreis'->>i,
                                                                   a->'gemeinde.kennzeichen.gemeinde'->>i), ',')
                                          FROM generate_series(0, jsonb_array_length(a->'gemeinde.kennzeichen.gemeinde') - 1) i)
                       ELSE concat(a->>'gemeinde.kennzeichen.land', a->>'gemeinde.kennzeichen.regierungsbezirk',
                                   a->>'gemeinde.kennzeichen.kreis', a->>'gemeinde.kennzeichen.gemeinde') END""",
}
SPALTEN["NI"] = SPALTEN["HE"]


def abgleichen(conn: psycopg.Connection, land: str, abrufdatum: date, meta: dict, ordner: Path,
               erzwingen: bool = False) -> Ergebnis:
    spalten = SPALTEN[land]
    ausdruecke = ",\n                       ".join(f"{e} AS {n}" for n, e in spalten.items())
    geom_expr = (
        "ST_SetSRID(ST_GeomFromGeoJSON(s.geojson), 25833)" if land == "BE"
        else f"(SELECT ST_Transform(ST_SetSRID(ST_GeomFromGML(f.gml), {QUELL_SRID.get(land, 25833)}), 25833) "
             "FROM staging.boris_flaeche f WHERE f.flaeche_id = s.flaeche_id)"
    )

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """INSERT INTO meta.import_lauf
                   (quelle, land, stichtag, quelle_url, rohdaten, anzahl_quelle, quellenangabe)
               VALUES (%s, %s, %s, %s, %s, (SELECT count(*) FROM staging.boris_brw), %s) RETURNING id""",
            (QUELLE, land, abrufdatum, meta["url"], str(ordner), QUELLENANGABE[land]),
        )
        lauf = cur.fetchone()[0]

        cur.execute("CREATE INDEX ON staging.boris_flaeche (flaeche_id)")
        cur.execute(
            f"""
            CREATE TEMP TABLE neu ON COMMIT DROP AS
            WITH t AS (
                SELECT s.zone_id, s.attribute,
                       {ausdruecke},
                       ST_Multi(ST_Force2D(ST_CollectionExtract(ST_MakeValid({geom_expr}), 3)))
                           ::geometry(MultiPolygon, 25833) AS geom
                FROM staging.boris_brw s, LATERAL (SELECT s.attribute AS a) x
            )
            SELECT t.*, boris.zone_hash(t.attribute, t.geom) AS hash FROM t
            """
        )
        cur.execute("DROP INDEX staging.boris_flaeche_flaeche_id_idx")
        cur.execute("SELECT count(*) FILTER (WHERE geom IS NULL OR ST_IsEmpty(geom)) FROM neu")
        ohne_geom = cur.fetchone()[0]
        if ohne_geom and not erzwingen:
            raise RuntimeError(f"{ohne_geom} Zonen ohne Geometrie. Mit --erzwingen werden sie übersprungen.")
        cur.execute("DELETE FROM neu WHERE geom IS NULL OR ST_IsEmpty(geom)")
        cur.execute("CREATE UNIQUE INDEX ON neu (stichtag, zone_id)")
        cur.execute("ANALYZE neu")
        cur.execute("SELECT count(*), count(DISTINCT stichtag) FROM neu")
        anzahl, stichtage = cur.fetchone()

        cur.execute("SELECT max(gueltig_von) FROM boris.brw_zone WHERE land = %s", (land,))
        letzter = cur.fetchone()[0]
        if letzter and abrufdatum < letzter:
            raise RuntimeError(f"Abruf vom {abrufdatum} ist älter als der letzte Import ({letzter})")

        # 1. Versionen schließen (nur Stichtage, die in diesem Lauf vorkommen)
        cur.execute(
            """
            WITH geschlossen AS (
                UPDATE boris.brw_zone z SET gueltig_bis = %(tag)s, import_lauf_bis = %(lauf)s
                WHERE z.land = %(land)s AND z.gueltig_bis IS NULL
                  AND z.stichtag IN (SELECT DISTINCT stichtag FROM neu)
                  AND NOT EXISTS (SELECT 1 FROM neu n WHERE n.stichtag = z.stichtag
                                  AND n.zone_id = z.zone_id AND n.hash = z.hash)
                RETURNING z.stichtag, z.zone_id
            )
            SELECT count(*) FILTER (WHERE n.zone_id IS NULL), count(*) FILTER (WHERE n.zone_id IS NOT NULL)
            FROM geschlossen g LEFT JOIN neu n USING (stichtag, zone_id)
            """,
            {"tag": abrufdatum, "lauf": lauf, "land": land},
        )
        entfallen, geaendert = cur.fetchone()

        ziel = ", ".join(spalten)
        cur.execute(
            f"""
            INSERT INTO boris.brw_zone (land, zone_id, {ziel}, attribute, geom, hash, gueltig_von, import_lauf_von)
            SELECT %(land)s, n.zone_id, {", ".join("n." + c for c in spalten)}, n.attribute, n.geom, n.hash,
                   %(tag)s, %(lauf)s
            FROM neu n
            WHERE NOT EXISTS (SELECT 1 FROM boris.brw_zone z WHERE z.land = %(land)s AND z.gueltig_bis IS NULL
                              AND z.stichtag = n.stichtag AND z.zone_id = n.zone_id)
            """,
            {"tag": abrufdatum, "lauf": lauf, "land": land},
        )
        eingefuegt = cur.rowcount
        neu = eingefuegt - geaendert
        cur.execute(
            """UPDATE meta.import_lauf SET beendet = clock_timestamp(), status = 'ok', anzahl_neu = %s,
                   anzahl_geaendert = %s, anzahl_entfallen = %s, anzahl_unveraendert = %s, bemerkung = %s
               WHERE id = %s""",
            (neu, geaendert, entfallen, anzahl - eingefuegt,
             f"{stichtage} Stichtage" + (f"; {ohne_geom} Zonen ohne Geometrie übersprungen" if ohne_geom else ""),
             lauf),
        )

    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.boris_brw, staging.boris_flaeche")
    conn.commit()
    conn.autocommit = True
    conn.execute("ANALYZE boris.brw_zone")
    conn.autocommit = False
    return Ergebnis(lauf, stichtage, anzahl, neu, geaendert, entfallen, anzahl - eingefuegt, ohne_geom)


def importieren(conn: psycopg.Connection, data_dir: Path, land: str, abrufdatum: date,
                rohdaten: Path | None = None, jahre: list[int] | None = None,
                nur_download: bool = False, erzwingen: bool = False, nur_import: bool = False) -> Ergebnis | None:
    if nur_import:
        rohdaten = data_dir / "raw" / land / QUELLE / abrufdatum.isoformat()
    if rohdaten:
        ordner = rohdaten
        meta = json.loads((ordner / "meta.json").read_text(encoding="utf-8"))
    else:
        ordner, meta = herunterladen(data_dir / "raw" / land / QUELLE, land, abrufdatum, jahre)
    if nur_download:
        return None
    tag = date.fromisoformat(meta["abgerufen"][:10])
    print(f"Lade {ordner} (Abruf {tag})")
    staging_laden(conn, land, ordner)
    return abgleichen(conn, land, tag, meta, ordner, erzwingen)

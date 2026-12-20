"""Bebauungspläne (Geltungsbereiche) je Land, mit Historie (Berlin, Brandenburg, Hamburg, Mecklenburg-Vorpommern über WFS; Hessen siehe bplan_he).

Beide Dienste liefern GeoJSON in EPSG:25833. Die Festsetzungen selbst (GRZ, GFZ, Baugebiet) stehen
nur in den Planurkunden; maschinenlesbare XPlanung-Daten gibt es für BE und BB nicht flächendeckend.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg

from . import bplan_bw, bplan_by, bplan_he, bplan_ni, bplan_nw, bplan_rp, bplan_sh, bplan_sl, bplan_sn, bplan_th, wfs, xplan
from .wfs import WfsQuelle

QUELLE = "bplan"
BE_URL = "https://gdi.berlin.de/services/wfs/bplan"
HH_URL = "https://geodienste.hamburg.de/HH_WFS_Bebauungsplaene"
MV_URL = "https://www.geodaten-mv.de/dienste/bauleitplan_wfs"
BB_URL = "https://plis-bb.de/plisproject/inspire/index.php/geoserver/bebauungsplaene_rechtswirksam_wfs/wfs"
# Dienste mit XPlanung-Objekten (siehe xplan.py)
XPLAN = {"HB": "https://hb.xplanungsplattform.de/xplansyn-wfs/services/xplansynwfs",
         "SH": "https://service.gdi-sh.de/WFS_SH_PLANUNG"}
EBENEN = {
    "BE": {"festgesetzt": "bplan:b_bp_fs", "im_verfahren": "bplan:a_bp_iv", "ausser_kraft": "bplan:c_bp_ak"},
    "BB": {"festgesetzt": "bebauungsplaene_rechtswirksam_wfs:bp_rechtswirksam_flaechen"},
    "HH": {"festgesetzt": "app:hh_hh_festgestellt", "im_verfahren": "app:prosin_imverfahren"},
    # Mecklenburg-Vorpommern: landesweiter Dienst des Bauportals MV, alle Verfahrensstände in einer Ebene
    "MV": {"festgesetzt": "sm:B_Plan_wfs"},
}
URL = {"BW": bplan_bw.URL, "BY": bplan_by.UEBERSICHT, "BE": BE_URL, "BB": BB_URL, "HE": bplan_he.SUCHE, "HH": HH_URL, "MV": MV_URL, "NI": bplan_ni.UEBERSICHT, "NW": bplan_nw.URL, "RP": bplan_rp.URL, "SL": bplan_sl.UEBERSICHT, "SN": bplan_sn.UEBERSICHT, "TH": bplan_th.URL, **XPLAN}
QUELLENANGABE = {
    "BW": bplan_bw.QUELLENANGABE,
    "BY": bplan_by.QUELLENANGABE,
    "BE": "Geoportal Berlin / Bebauungspläne, dl-de/zero-2.0",
    "BB": "Gemeinsame Landesplanungsabteilung Berlin-Brandenburg / PLIS, rechtswirksame Bebauungspläne, dl-de/by-2.0",
    "HE": bplan_he.QUELLENANGABE,
    "HH": "Freie und Hansestadt Hamburg, Landesbetrieb Geoinformation und Vermessung (LGV), Bebauungspläne, dl-de/by-2.0",
    "HB": "Freie Hansestadt Bremen, Die Senatorin für Bau, Mobilität und Stadtentwicklung, Bebauungspläne Stadt Bremen, CC BY",
    "SH": f"© GDI-SH, Bebauungspläne (XPlanung), dl-de/by-2.0; {bplan_sh.QUELLENANGABE}; Daten bearbeitet",
    "RP": bplan_rp.QUELLENANGABE,
    "SL": bplan_sl.QUELLENANGABE,
    "SN": bplan_sn.QUELLENANGABE,
    "NI": bplan_ni.QUELLENANGABE,
    "NW": bplan_nw.QUELLENANGABE,
    "TH": bplan_th.QUELLENANGABE,
    "MV": "Land Mecklenburg-Vorpommern, Bauleitpläne in MV (Bauportal MV), dl-de/by-2.0",
}

# Felder je Land -> (name, art, festgesetzt_am, gemeinde, inhalt, dokument_url) als SQL über a = attribute
# Eigene Leser, die Geometrien als GeoJSON mit Koordinatensystem liefern
GEOJSON = {"BW": bplan_bw, "BY": bplan_by, "NI": bplan_ni, "NW": bplan_nw, "RP": bplan_rp, "SN": bplan_sn, "TH": bplan_th}
SPALTEN = {
    "BW": "a->>'_name', a->>'_art', (a->>'_datum')::date, a->>'_gemeinde', a->>'_inhalt', a->>'_dokument'",
    "BY": "a->>'_name', a->>'_art', (a->>'_datum')::date, a->>'_gemeinde', a->>'_inhalt', a->>'_dokument'",
    # Gemeinde wie in den Flurstücken geschrieben, sonst aus dem Pfad der Planurkunde
    "RP": """a->>'_name', a->>'_art', (a->>'_datum')::date,
             coalesce((SELECT f.gemeinde FROM alkis.flurstueck_aktuell f WHERE f.land = 'RP'
                       AND ST_Intersects(f.geom, ST_PointOnSurface(t.geom)) LIMIT 1), a->>'_gemeinde'),
             NULL, a->>'_dokument'""",
    "BE": """coalesce(a->>'planname', a->>'planid'), a->>'planartname',
             nullif(a->>'festsg_am', '')::date, a->>'bezirk', a->>'inhalt', nullif(a->>'scan_www', '')""",
    "BB": """coalesce(a->>'bp_bez', a->>'bp_id'), a->>'bp_t_part',
             to_date(nullif(coalesce(a->>'bp_dat_bek', a->>'bp_dat_aag'), ''), 'DD.MM.YYYY'), a->>'gemname',
             concat_ws(', ', a->>'bp_t_haupt', nullif(a->>'bp_t_vart', a->>'bp_t_haupt')), NULL""",
    "HH": """coalesce(a->>'geltendes_planrecht', a->>'plan'),
             CASE WHEN a->>'_stand' = 'im_verfahren' THEN 'im Verfahren' ELSE 'Bebauungsplan' END,
             nullif(a->>'feststellungsdatum', '')::date, 'Hamburg', NULL,
             coalesce(a->>'planrecht', a->>'hotlink_iv')""",
    "MV": """coalesce(a->>'anzeigename', a->>'nummer'), a->>'planart_text',
             nullif(a->>'inkrafttretensdatum', '')::date, a->'gemeinde'->0->>'gemeindename',
             a->>'rechtsstand_text', a->>'link'""",
    "HB": """coalesce(a->>'name', a->>'nummer'), CASE a->>'planArtWert' WHEN 'OertlicheBauvorschrift' THEN 'Örtliche Bauvorschrift'
                  WHEN 'EntwicklungsSatzung' THEN 'Entwicklungssatzung' WHEN 'AussenbereichsSatzung' THEN 'Außenbereichssatzung'
                  WHEN 'VorhabenUndErschliessungsplan' THEN 'Vorhaben- und Erschließungsplan'
                  ELSE ltrim(regexp_replace(CASE WHEN a->>'planArtWert' LIKE '[%' THEN 'BPlan' ELSE a->>'planArtWert' END, '\\s*BPlan$', ' Bebauungsplan')) END,
             nullif(a->>'inkrafttretensDatum', '')::date,
             'Bremen', a->>'beschreibung', a->>'_dokument'""",
    "SL": """a->>'_name', CASE a->>'art' WHEN '6_1_QualifizierterBPlan' THEN 'Qualifizierter Bebauungsplan'
                  WHEN '6_2_VorhabenbezogenerBPlan' THEN 'Vorhabenbezogener Bebauungsplan'
                  WHEN '6_3_EinfacherBPlan' THEN 'Einfacher Bebauungsplan' WHEN '6_Bebauungsplan' THEN 'Bebauungsplan'
                  WHEN '7_InnenbereichsSatzung' THEN 'Innenbereichssatzung' WHEN '8_AussenbereichsSatzung' THEN 'Außenbereichssatzung'
                  WHEN '9_2_SonstigesPlanwerkStaedtebaurecht' THEN 'Sonstiges Planwerk' WHEN '7_3_ErgaenzungsSatzung' THEN 'Ergänzungssatzung'
                  ELSE replace(regexp_replace(a->>'art', '^[0-9_]+', ''), 'sSatzung', 'ssatzung') END,
             NULL::date, a->>'_gemeinde', a->>'nummer', a->>'_dokument'""",
    # Gemeinde: aus dem Dienst, sonst aus dem Flurstück unter dem Planmittelpunkt
    "HE": """a->>'_name', a->>'_typ', (a->>'_datum')::date,
             coalesce(a->>'_gemeinde', (SELECT f.gemeinde FROM alkis.flurstueck_aktuell f WHERE f.land = 'HE'
                                        AND ST_Intersects(f.geom, ST_PointOnSurface(t.geom)) LIMIT 1)),
             a->>'_nutzungsrecht', a->>'_url'""",
}


# Schleswig-Holstein wie Bremen, die Gemeinde steht als „[Gemeindeschlüssel: 01058081|Gemeinde: Holzbunge]“ am Plan
# und die Plannummer fehlt meist im Namen
SPALTEN["SN"] = SPALTEN["BY"]
for _land in ("NI", "NW", "TH"):
    SPALTEN[_land] = SPALTEN["RP"].replace("'RP'", f"'{_land}'").replace("NULL, a->>'_dokument'", "a->>'_inhalt', a->>'_dokument'")
SPALTEN["SH"] = (
    SPALTEN["HB"]
    .replace("'Bremen'", "regexp_replace(substring(a->>'gemeinde' FROM 'Gemeinde: *([^]|]+)'), '^(Stadt|Gemeinde) ', '')")
    .replace("coalesce(a->>'name', a->>'nummer')",
             "CASE WHEN strpos(a->>'name', a->>'nummer') > 0 THEN a->>'name' "
             "ELSE concat_ws(' ', 'Nr. ' || (a->>'nummer'), a->>'name') END")
)


@dataclass
class Ergebnis:
    import_lauf: int
    anzahl: int
    neu: int
    geaendert: int
    entfallen: int
    unveraendert: int


def _schluessel(land: str, stand: str, f: dict) -> str:
    a = f["properties"]
    if land == "BE":
        return a.get("gisid") or f"{stand}:{a.get('planid')}"
    if land == "MV":
        return a.get("gmlid") or f.get("id")
    if land == "HH":
        # Pläne im Verfahren haben nur eine laufende Nummer als ID, der Planname ist stabiler
        return f.get("id") if stand == "festgesetzt" else f"im_verfahren:{a.get('plan')}"
    return f"{a.get('bp_id')}:{a.get('bp_id_vs') or ''}:{f.get('id', '')}"


def _xplan_stand(a: dict) -> str:
    """XPlanung-Rechtsstand: bis Satzungsbeschluss im Verfahren, 4000/4500 in Kraft, ab 5000 außer Kraft."""
    try:
        r = int(a.get("rechtsstand") or 4000)
    except ValueError:
        return "festgesetzt"
    if r == 3000 and (a.get("inkrafttretensDatum") or "9999") <= date.today().isoformat():
        return "festgesetzt"  # Schleswig-Holstein: oft „Satzung“, obwohl ein Datum des Inkrafttretens eingetragen ist
    return "im_verfahren" if r < 4000 else "festgesetzt" if r < 5000 else "ausser_kraft"


def _staging(conn: psycopg.Connection, land: str, zeilen: Iterable[tuple[str, dict, str]], format: str = "gml") -> None:
    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.bplan")
        with cur.copy(f"COPY staging.bplan (land, plan_id, attribute, {format}) FROM STDIN") as cp:
            for plan_id, attr, geometrie in zeilen:
                cp.write_row((land, plan_id, json.dumps(attr, ensure_ascii=False, sort_keys=True), geometrie))
    conn.commit()


def herunterladen(basis: Path, land: str) -> None:
    if land == "HE":
        bplan_he.herunterladen(basis)
        return
    if land == "SL":
        bplan_sl.herunterladen(basis)
        return
    if land in GEOJSON:
        GEOJSON[land].herunterladen(basis)
        return
    if land in XPLAN:
        xplan.herunterladen(XPLAN[land], basis)
        if land == "SH":
            bplan_sh.herunterladen(basis)
        return
    for stand, typ in EBENEN[land].items():
        # MV: ohne Sortierung liefert der Dienst seitenweise Dubletten (und lässt dafür andere Pläne aus)
        q = WfsQuelle(url=URL[land], typename=typ, sort_by="gmlid" if land == "MV" else None, seitengroesse=5000,
                      json_typ={"HH": "application/geo+json", "MV": "application/json; subtype=geojson"}.get(land, "application/json"))
        print(f"{land} {stand}: {typ}", flush=True)
        wfs.herunterladen(q, basis / stand)


def importieren(conn: psycopg.Connection, data_dir: Path, land: str, abrufdatum: date,
                nur_download: bool = False, nur_import: bool = False) -> Ergebnis | None:
    basis = data_dir / "raw" / land / QUELLE / abrufdatum.isoformat()
    if not nur_import:
        herunterladen(basis, land)
    if nur_download:
        return None
    if land == "HE":
        meta = json.loads((basis / "meta.json").read_text(encoding="utf-8"))
        _staging(conn, land, bplan_he.features_lesen(basis, meta))
        return _abgleichen(conn, land, abrufdatum, basis)
    if land == "SL":
        _staging(conn, land, bplan_sl.features_lesen(basis))
        return _abgleichen(conn, land, abrufdatum, basis)
    if land in GEOJSON:
        _staging(conn, land, GEOJSON[land].features_lesen(basis), "geojson")
        return _abgleichen(conn, land, abrufdatum, basis)
    if land in XPLAN:
        xplan.staging_laden(conn, land, basis, _xplan_stand, bplan_sh.features_lesen(basis) if land == "SH" else ())
        return _abgleichen(conn, land, abrufdatum, basis)
    ordner = {stand: basis / stand for stand in EBENEN[land]}
    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.bplan")
        with cur.copy("COPY staging.bplan (land, plan_id, attribute, geojson) FROM STDIN") as cp:
            for stand, o in ordner.items():
                for f in wfs.features_lesen(o):
                    if not f.get("geometry"):
                        continue
                    attr = {k: v for k, v in f["properties"].items() if v not in (None, "")}
                    attr["_stand"] = _xplan_stand(attr) if land == "MV" else stand
                    cp.write_row((land, _schluessel(land, stand, f), json.dumps(attr, ensure_ascii=False, sort_keys=True),
                                  json.dumps(f["geometry"])))
    conn.commit()
    return _abgleichen(conn, land, abrufdatum, basis)


def _abgleichen(conn: psycopg.Connection, land: str, abrufdatum: date, basis: Path) -> Ergebnis:

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """INSERT INTO meta.import_lauf (quelle, land, stichtag, quelle_url, rohdaten, anzahl_quelle, quellenangabe)
               VALUES (%s, %s, %s, %s, %s, (SELECT count(*) FROM staging.bplan), %s) RETURNING id""",
            (QUELLE, land, abrufdatum, URL[land], str(basis), QUELLENANGABE[land]),
        )
        lauf = cur.fetchone()[0]
        cur.execute(
            f"""
            CREATE TEMP TABLE neu ON COMMIT DROP AS
            WITH q AS (SELECT DISTINCT ON (plan_id) * FROM staging.bplan ORDER BY plan_id), t0 AS (
                SELECT plan_id, attribute AS a,
                       ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_Force2D(
                           CASE WHEN gml IS NOT NULL THEN bplan.aus_gml(gml)
                                -- Koordinatensystem im GeoJSON, ein Plan kann aus mehreren Flächen bestehen
                                WHEN geojson::jsonb ? 'crs' THEN ST_UnaryUnion(ST_MakeValid(ST_Transform(ST_GeomFromGeoJSON(geojson), 25833)))
                                ELSE ST_SetSRID(ST_GeomFromGeoJSON(geojson), 25833) END)), 3))
                           ::geometry(MultiPolygon, 25833) AS geom
                FROM q
            ), t AS (
                -- derselbe Plan kann über mehrere Dienste kommen (Kreis und Gemeinde): gleicher Name + Geometrie = einmal
                SELECT DISTINCT ON (coalesce(a->>'_name', plan_id), md5(ST_AsBinary(ST_SnapToGrid(geom, 0.5)))) *
                FROM t0 ORDER BY coalesce(a->>'_name', plan_id), md5(ST_AsBinary(ST_SnapToGrid(geom, 0.5))), plan_id
            )
            SELECT plan_id, a, geom, a->>'_stand' AS stand,
                   CASE WHEN a->>'_grz' IS NOT NULL THEN (a->>'_grz')::numeric(4,2) END AS grz,
                   sha256(convert_to(a::text, 'UTF8') || ST_AsBinary(ST_Normalize(ST_SnapToGrid(geom, 0.001)))) AS hash,
                   x.*
            FROM t, LATERAL (SELECT {SPALTEN[land]}) AS x(name, art, festgesetzt_am, gemeinde, inhalt, dokument_url)
            WHERE NOT ST_IsEmpty(geom)
            """
        )
        cur.execute("CREATE UNIQUE INDEX ON neu (plan_id)")
        cur.execute(
            """
            WITH geschlossen AS (
                UPDATE bplan.plan p SET gueltig_bis = %(tag)s, import_lauf_bis = %(lauf)s
                WHERE p.land = %(land)s AND p.gueltig_bis IS NULL
                  AND NOT EXISTS (SELECT 1 FROM neu n WHERE n.plan_id = p.plan_id AND n.hash = p.hash)
                RETURNING p.plan_id
            )
            SELECT count(*) FILTER (WHERE n.plan_id IS NULL), count(*) FILTER (WHERE n.plan_id IS NOT NULL)
            FROM geschlossen g LEFT JOIN neu n USING (plan_id)
            """,
            {"tag": abrufdatum, "lauf": lauf, "land": land},
        )
        entfallen, geaendert = cur.fetchone()
        cur.execute(
            """
            INSERT INTO bplan.plan (land, plan_id, name, art, stand, festgesetzt_am, gemeinde, inhalt, dokument_url,
                                    grz, grz_quelle, attribute, geom, hash, gueltig_von, import_lauf_von)
            SELECT %(land)s, plan_id, name, art, stand, festgesetzt_am, gemeinde, inhalt, dokument_url,
                   grz, CASE WHEN grz IS NOT NULL THEN 'Dienst der Kommune' END,
                   a, geom, hash, %(tag)s, %(lauf)s
            FROM neu n
            WHERE NOT EXISTS (SELECT 1 FROM bplan.plan p WHERE p.land = %(land)s AND p.gueltig_bis IS NULL
                              AND p.plan_id = n.plan_id)
            """,
            {"tag": abrufdatum, "lauf": lauf, "land": land},
        )
        eingefuegt = cur.rowcount
        if land in XPLAN:
            cur.execute("DELETE FROM bplan.baugebiet WHERE land = %s", (land,))
            cur.execute(
                """INSERT INTO bplan.baugebiet (land, plan_id, objekt_id, nutzung, grz, gfz, geom)
                   SELECT %s, b.plan_id, b.objekt_id, b.nutzung, b.grz, b.gfz, b.geom
                   FROM (SELECT *, ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_Force2D(bplan.aus_gml(gml))), 3)) AS geom
                         FROM staging.baugebiet) b
                   JOIN neu USING (plan_id) WHERE NOT ST_IsEmpty(b.geom)""", (land,))
            print(f"  {cur.rowcount} Baugebiete", flush=True)
            cur.execute("TRUNCATE staging.baugebiet")
        cur.execute("SELECT count(*) FROM neu")
        anzahl = cur.fetchone()[0]
        cur.execute(
            """UPDATE meta.import_lauf SET beendet = clock_timestamp(), status = 'ok', anzahl_neu = %s,
                   anzahl_geaendert = %s, anzahl_entfallen = %s, anzahl_unveraendert = %s WHERE id = %s""",
            (eingefuegt - geaendert, geaendert, entfallen, anzahl - eingefuegt, lauf),
        )
        cur.execute("TRUNCATE staging.bplan")
    return Ergebnis(lauf, anzahl, eingefuegt - geaendert, geaendert, entfallen, anzahl - eingefuegt)

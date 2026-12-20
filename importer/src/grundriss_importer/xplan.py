"""Bebauungspläne aus XPlanung-Diensten (deegree, „XPlanSyn“): Bremen, Schleswig-Holstein.

Solche Dienste liefern die Pläne (BP_Plan) und, wo ein Plan vollständig digital vorliegt, die Baugebiete
(BP_BaugebietsTeilFlaeche) mit GRZ, GFZ und Art der Nutzung. Die Werte gelten je Baugebiet, nicht für den
ganzen Plan; sie stehen deshalb in bplan.baugebiet.
"""

from __future__ import annotations

import gzip
import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator
from pathlib import Path

import psycopg

from . import wfs
from .wfs import WfsQuelle

GML = "{http://www.opengis.net/gml/3.2}"
MEMBER = "{http://www.opengis.net/wfs/2.0}member"
EBENEN = {"plaene": "xplan:BP_Plan", "baugebiete": "xplan:BP_BaugebietsTeilFlaeche"}


def herunterladen(url: str, basis: Path) -> None:
    for name, typ in EBENEN.items():
        wfs.herunterladen(WfsQuelle(url=url, typename=typ, sort_by=None, srs="EPSG:25832", seitengroesse=250, format="gml"),
                          basis / name)


def objekte_lesen(ordner: Path, geometriefeld: str) -> Iterator[tuple[dict, str | None]]:
    """(Attribute, GML der Fläche) je Objekt. Mehrfach vorkommende Felder behalten den ersten Wert."""
    for datei in sorted(ordner.glob("seite_*.gml.gz")):
        with gzip.open(datei, "rb") as f:
            for _, el in ET.iterparse(f):
                if el.tag != MEMBER:
                    continue
                attr, gml = {}, None
                for feld in el[0]:
                    name = feld.tag.rsplit("}", 1)[-1]
                    if len(feld):
                        if name == geometriefeld:
                            gml = ET.tostring(feld[0], encoding="unicode").strip()
                    elif feld.text and feld.text.strip():
                        attr.setdefault(name, feld.text.strip())
                yield attr, gml
                el.clear()


def _vollstaendig(ordner: Path, schluessel: list[str]) -> None:
    erwartet = json.loads((ordner / "meta.json").read_text(encoding="utf-8"))["anzahl_quelle"]
    if len(schluessel) != erwartet or len(set(schluessel)) != erwartet:
        raise RuntimeError(f"{ordner.name} unvollständig: {len(schluessel)} gelesen, {len(set(schluessel))} eindeutig, "
                           f"{erwartet} erwartet (Paging des Dienstes nicht stabil?). Bitte erneut herunterladen.")


def dokument(verweise: str | None) -> str | None:
    """Adresse der Planzeichnung aus „[URL | Typ][URL | Typ]“, sonst die erste Adresse."""
    paare = re.findall(r"\[(https?://[^|\]\s]+)\s*\|\s*([^\]]*)\]", verweise or "")
    return next((u for u, typ in paare if typ.strip() == "Rechtsplan"), paare[0][0] if paare else None)


def verhaeltniszahl(text: str | None, hoechstens: float) -> float | None:
    """GRZ bzw. GFZ; offensichtliche Erfassungsfehler (GRZ 4 statt 0,4) werden verworfen, nicht geraten."""
    try:
        wert = float(text or "")
    except ValueError:
        return None
    return wert if 0 < wert <= hoechstens else None


def staging_laden(conn: psycopg.Connection, land: str, basis: Path, stand_aus, weitere: Iterable[tuple[str, dict, str]] = ()) -> None:
    """`weitere` sind Pläne anderer Quellen desselben Landes mit gleich benannten Attributen und der Fläche als GeoJSON."""
    plan_ids, schluessel = {}, []
    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.bplan, staging.baugebiet")
        with cur.copy("COPY staging.bplan (land, plan_id, attribute, gml) FROM STDIN") as cp:
            for a, gml in objekte_lesen(basis / "plaene", "raeumlicherGeltungsbereich"):
                schluessel.append(a["gmlId"])
                plan_ids[a["xplanMgrPlanId"]] = a["gmlId"]
                if not gml:
                    continue
                a["_stand"] = stand_aus(a)
                if url := dokument(a.get("externeReferenz")):
                    a["_dokument"] = url
                cp.write_row((land, a["gmlId"], json.dumps(a, ensure_ascii=False, sort_keys=True), gml))
        _vollstaendig(basis / "plaene", schluessel)
        with cur.copy("COPY staging.bplan (land, plan_id, attribute, geojson) FROM STDIN") as cp:
            for plan_id, a, geojson in weitere:
                cp.write_row((land, plan_id, json.dumps(a, ensure_ascii=False, sort_keys=True), geojson))
        schluessel = []
        with cur.copy("COPY staging.baugebiet (plan_id, objekt_id, nutzung, grz, gfz, gml) FROM STDIN") as cp:
            for a, gml in objekte_lesen(basis / "baugebiete", "position"):
                schluessel.append(a["gmlId"])
                plan = plan_ids.get(a.get("xplanMgrPlanId"))
                if plan and gml:
                    cp.write_row((plan, a["gmlId"], a.get("besondereArtDerBaulNutzungWert") or a.get("allgArtDerBaulNutzungWert"),
                                  verhaeltniszahl(a.get("GRZ"), 1), verhaeltniszahl(a.get("GFZ"), 10), gml))
        _vollstaendig(basis / "baugebiete", schluessel)
    conn.commit()

"""Bebauungspläne Nordrhein-Westfalen: landesweiter Dienst mit den Plänen der meldenden Kommunen (OGC API Features),
dl-de/by-2.0. Enthalten sind auch Satzungen; Flächennutzungs- und Regionalpläne bleiben weg. Die GRZ steht nur in den Planurkunden.
"""

from __future__ import annotations

import gzip
import json
import re
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

import httpx

from .wfs import USER_AGENT

URL = "https://ogc-api.nrw.de/inspire-lu-bplan/v1/collections/spatialplan/items"
QUELLENANGABE = "Land NRW und die Kommunen in Nordrhein-Westfalen, Bebauungspläne (INSPIRE), dl-de/by-2.0, Daten bearbeitet"
CRS = "http://www.opengis.net/def/crs/EPSG/0/25832"
SEITE = 2000
GLEICHZEITIG = 4
VERSUCHE = 5


def _abruf(client: httpx.Client, url: str, params: dict) -> dict:
    for versuch in range(1, VERSUCHE + 1):
        try:
            r = client.get(url, params=params)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as fehler:
            if versuch == VERSUCHE:
                raise
            print(f"  Fehler ({fehler}), neuer Versuch in {2 ** versuch} s …", flush=True)
            time.sleep(2 ** versuch)
    raise AssertionError("unerreichbar")


def anzahl_online(client: httpx.Client) -> int:
    return _abruf(client, URL, {"f": "json", "limit": 1})["numberMatched"]


def herunterladen(basis: Path) -> dict:
    basis.mkdir(parents=True, exist_ok=True)
    for alt in basis.glob("seite_*.json.gz"):
        alt.unlink()

    with httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        def seite(ab: int) -> list[str]:
            features = _abruf(client, URL, {"f": "json", "limit": SEITE, "offset": ab, "crs": CRS})["features"]
            (basis / f"seite_{ab // SEITE:04d}.json.gz").write_bytes(gzip.compress(json.dumps(features, ensure_ascii=False).encode(), 5))
            return [str(f["id"]) for f in features]

        gesamt, kennungen = anzahl_online(client), []
        with ThreadPoolExecutor(GLEICHZEITIG) as pool:
            for teil in pool.map(seite, range(0, gesamt, SEITE)):
                kennungen += teil
                print(f"  {len(kennungen)}/{gesamt} Pläne geladen", flush=True)
    if len(kennungen) != gesamt or len(set(kennungen)) != gesamt:
        raise RuntimeError(f"B-Pläne NW: {len(kennungen)} gelesen, {len(set(kennungen))} eindeutig, {gesamt} erwartet. Bitte erneut laden.")
    meta = {"url": URL, "anzahl_quelle": gesamt, "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (basis / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return meta


# --------------------------------------------------------------------------- Lesen

def _datum(wert: object) -> str | None:
    """1900-01-01 und Jahre wie 0200 oder 9999 stehen für „unbekannt“. Ältere Fluchtlinienpläne gibt es dagegen wirklich."""
    t = str(wert or "")[:10]
    return t if "1800-01-01" < t <= date.today().isoformat() and t != "1900-01-01" else None


def plan(p: dict) -> dict | None:
    if p.get("planTypeName.code") == 2000 or str(p.get("planart.code")) == "8500":
        return None  # Flächennutzungsplan
    # Codes wie XPlanung: bis 3000 im Verfahren, 4000 in Kraft, 4500 teilweise und 5000 ganz aufgehoben, dahinter ggf. Unterstufen (50001)
    stufe, schritt = int(str(p.get("processStepGeneral.code") or 4000)[:2]), str(p.get("processStepGeneral.title") or "")
    art = re.sub(r"\s*\(§.*", "", str(p.get("planart.title") or "")).replace("BPlan", "Bebauungsplan")
    if not art or art.startswith(("Plan ohne Angabe", "Sonstiges")):
        art = str(p.get("planTypeName.title") or "Bebauungsplan").replace("–", "-")
    nr, titel = str(p.get("nr") or "").strip("' "), " ".join(str(p.get("officialTitle") or "").split())
    # Nummern mit führendem Unterstrich sind interne Kennungen der meldenden Software
    name = titel if not nr or nr.startswith("_") or nr in titel else f"Nr. {nr} {titel}".strip()
    dokument = str(p.get("officialDocument") or "").strip()
    attr = {k: v for k, v in p.items() if v not in (None, "") and not k.endswith(".href") and not k.startswith("levelOfSpatialPlan")}
    if str(attr.get("besch") or "").startswith("erzeugt am"):
        del attr["besch"]  # Tag der Ausgabe, ändert sich ohne Änderung am Plan
    return attr | {
        "_name": name or "ohne Namen", "_art": art, "_datum": _datum(p.get("validFrom")),
        "_gemeinde": re.sub(r"^(Stadt|Gemeinde) ", "", p.get("kommune") or "") or None,
        "_stand": "im_verfahren" if stufe < 40 else "festgesetzt" if stufe < 50 else "ausser_kraft",
        # „wird erarbeitet (Öffentliche Auslegung)“ -> „Öffentliche Auslegung“
        "_inhalt": re.sub(r"^[^(]*\((.*)\)$", r"\1", schritt) if stufe not in (40, 50) and "(" in schritt else None,
        "_dokument": dokument if dokument.startswith("http") else None}


def features_lesen(basis: Path) -> Iterator[tuple[str, dict, str]]:
    for seite in sorted(basis.glob("seite_*.json.gz")):
        for f in json.loads(gzip.decompress(seite.read_bytes())):
            if f.get("geometry") and (p := plan(f["properties"])):
                yield str(f["id"]).strip(), p, json.dumps(
                    {**f["geometry"], "crs": {"type": "name", "properties": {"name": "EPSG:25832"}}})

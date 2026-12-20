"""Bebauungspläne Baden-Württemberg aus dem Automatisierten Raumordnungskataster (AROK), landesweiter Download als ZIP mit
einer GML-Datei je Regierungsbezirk, dl-de/by-2.0. Enthalten sind Freiburg, Karlsruhe und Tübingen; der Regierungsbezirk
Stuttgart liefert keine Bebauungspläne. GRZ und Planurkunden fehlen, die Nutzung steht als Kürzel dabei (z. B. WA, GE).
Dazu kommen die Pläne der Stadt Stuttgart (XPlanung-Dienst, CC BY 4.0), mit Planurkunden, ohne GRZ und Nutzung.
"""

from __future__ import annotations

import json
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pyogrio

from . import bplan_by
from .bplan_by import Plan, Stelle, _flaeche, _wfs
from .bplan_sn import GML, _ring
from .wfs import USER_AGENT

URL = "https://www.geoportal-raumordnung-bw.de/store/data/buckets/org/1/89ce64b3-5e63-440c-ae65-cbbe2f7a08c0/zip"
QUELLENANGABE = (f"© Daten aus dem Geoportal Raumordnung Baden-Württemberg, Stand {date.today():%d.%m.%Y}, Raumordnungskataster (AROK), "
                 "dl-de/by-2.0; Landeshauptstadt Stuttgart, Stadtmessungsamt, Bebauungspläne, CC BY 4.0; Daten bearbeitet")
STUTTGART = "https://geodienste.komm.one/ows/services/org.152.b5d3e01f-2ed2-4ee4-b33f-7b80993045a0_wfs"
BEZIRKE = 3  # so viele Regierungsbezirke enthält die Datei; fehlt einer, gälten seine Pläne sonst als entfallen

ARTEN = {"qualifiziert": "Qualifizierter Bebauungsplan", "einfach": "Einfacher Bebauungsplan", "VEP": "Vorhabenbezogener Bebauungsplan"}
# Bearbeitungsvermerke der Behörden: ändern sich ohne Änderung am Plan, bearbeiter nennt Personen
WEG = {"gml_id", "bearbeiter", "dat_erst", "erst_ID", "erst_ID_t", "oa_nr", "oa_nr_t", "UUID"}


# --------------------------------------------------------------------------- Stadt Stuttgart

XPLAN = "{http://www.xplanung.de/xplangml/5/0}"
ARTEN_STUTTGART = {"3000": "Vorhabenbezogener Bebauungsplan", "4000": "Innenbereichssatzung"}


def stuttgart_lesen(inhalt: bytes) -> list[dict]:
    features = []
    for p in ET.fromstring(inhalt).iter(f"{XPLAN}BP_Plan"):
        flaechen = [[_ring(r) for art in ("exterior", "interior") for r in f.findall(f"{GML}{art}")] for f in p.iter(f"{GML}Polygon")]
        verweise = [(r.findtext(f"{XPLAN}referenzName"), r.findtext(f"{XPLAN}referenzURL")) for r in p.iter(f"{XPLAN}XP_SpezExterneReferenz")]
        eigenschaften = {k: p.findtext(f".//{XPLAN}{k}") for k in ("name", "nummer", "ortsteilName", "planArt", "rechtsstand", "inkrafttretensDatum")}
        features.append({"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": flaechen} if flaechen else None,
                         "properties": eigenschaften | {"verweise": {n: u for n, u in verweise if n and u}}})
    return features


def _stuttgart(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = f["properties"]
        verweise = p["verweise"]
        yield p["nummer"], {
            **p, "_name": " ".join(f"Nr. {p['nummer'].replace('_', '/', 1).replace('_', ' ')} {p.get('name') or ''}".split()),
            "_gemeinde": "Stuttgart", "_art": ARTEN_STUTTGART.get(p.get("planArt") or "", "Bebauungsplan"), "_datum": _datum(p.get("inkrafttretensDatum"), "1800"),
            "_stand": "festgesetzt", "_inhalt": p.get("ortsteilName"),
            # Rasterplan = Bild der Planzeichnung; die „Ausfertigung“ enthält nur den Beurkundungsvermerk
            "_dokument": next((verweise[n] for n in ("Rasterplan", "Plan", "Beiblatt") if re.search(r"\.(png|pdf)$", verweise.get(n) or "")), None)}, f["geometry"]


STELLEN = {"stuttgart": Stelle(STUTTGART, _wfs("xplan:BP_Plan", srsName="http://www.opengis.net/def/crs/EPSG/0/25832"), 25832, _stuttgart,
                               format=stuttgart_lesen, seiten=("count", "startIndex", 1000))}


# --------------------------------------------------------------------------- Raumordnungskataster

def herunterladen(basis: Path) -> dict:
    stuttgart = bplan_by.herunterladen(basis, STELLEN)
    ziel = basis / "arok_bpl.zip"
    tmp = ziel.with_suffix(".tmp")
    with httpx.stream("GET", URL, timeout=300, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as r, tmp.open("wb") as f:
        r.raise_for_status()
        for block in r.iter_bytes(1 << 20):
            f.write(block)
    with zipfile.ZipFile(tmp) as z:
        dateien = [n for n in z.namelist() if n.endswith(".gml")]
        if z.testzip() or len(dateien) < BEZIRKE:
            raise RuntimeError(f"B-Pläne BW: nur {len(dateien)} von {BEZIRKE} Regierungsbezirken in der Datei")
        anzahl = sum(block.count(b"<wfs:member>") for n in dateien for block in z.open(n))
    tmp.rename(ziel)
    meta = {"url": URL, "anzahl_quelle": anzahl + stuttgart["anzahl_quelle"], "quellen": stuttgart["quellen"], "groesse": ziel.stat().st_size, "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (basis / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"  1/1 Datei geladen ({anzahl} Pläne)", flush=True)
    return meta


def _datum(wert: object, ab: str = "1900-01-01") -> str | None:
    """Platzhalter wie 1899-12-30 und 9999-01-01 stehen für „unbekannt“."""
    t = str(wert)[:10]
    return t if ab < t <= date.today().isoformat() else None


def plan(p: dict) -> tuple[str, dict]:
    # inkraft_2 ist das Datum der jüngsten Änderung
    daten = [d for d in (_datum(p.get("inkraft")), _datum(p.get("inkraft_2"))) if d]
    name = " ".join((p.get("bezeich") or p.get("aktennr") or "ohne Namen").split())
    zusatz = " ".join((p.get("ergaenz") or "").split())
    if zusatz and zusatz != "0" and "erstfassung" not in zusatz.lower():
        name += f", {zusatz}"
    nutzung = (p.get("nutzung") or "").strip()
    attr = {k: str(v) for k, v in p.items() if k not in WEG and v is not None and str(v).strip() not in ("", "NaT", "nan")}
    return p["UUID"].strip("{}"), attr | {
        "_name": name, "_gemeinde": p.get("ars_t") or None, "_art": ARTEN.get(p.get("art_t") or ""), "_datum": max(daten, default=None),
        "_inhalt": nutzung or None, "_stand": "festgesetzt" if str(p.get("arokstatus")) == "0" else "im_verfahren"}


def features_lesen(basis: Path) -> Iterator[tuple[str, dict, str]]:
    yield from bplan_by.features_lesen(basis, STELLEN)
    with tempfile.TemporaryDirectory() as ordner, zipfile.ZipFile(basis / "arok_bpl.zip") as z:
        for i, name in enumerate(n for n in z.namelist() if n.endswith(".gml")):
            datei = Path(ordner) / f"{i}.gml"
            datei.write_bytes(z.read(name))
            meta, _, geometrien, spalten = pyogrio.raw.read(datei)
            for g, *werte in zip(geometrien, *spalten):
                if g is None:
                    continue
                kennung, attr = plan(dict(zip(meta["fields"], werte)))
                yield kennung, attr, json.dumps({**_flaeche(g), "crs": {"type": "name", "properties": {"name": "EPSG:25832"}}})


def groesse_online(client: httpx.Client) -> int:
    """Größe der Datei; die Zahl der Pläne oder ein Datum je Stand nennt der Server nicht. Stuttgart bleibt dabei außen vor."""
    r = client.head(URL, follow_redirects=True)
    r.raise_for_status()
    return int(r.headers["content-length"])

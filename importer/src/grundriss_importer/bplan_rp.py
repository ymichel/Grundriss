"""Bebauungspläne Rheinland-Pfalz: Planumringe der Kommunen aus dem Geoportal Rheinland-Pfalz, dl-de/by-2.0.

Das Geoportal sammelt die Umringe aller Pläne, die Kommunen und Verbandsgemeinden dort gemeldet haben, in einem WFS.
Datum, Planart, Link zur Planurkunde und die Lizenz der Kommune stehen nicht im WFS, sondern je Plan im Metadatenkatalog
des Landes (CSW); beide hängen über die UUID zusammen. Die GRZ fehlt. Mehrere große Städte (z. B. Mainz, Trier,
Ludwigshafen, Kaiserslautern) melden ihre Pläne nicht.
"""

from __future__ import annotations

import gzip
import json
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

import httpx

from .wfs import USER_AGENT

URL = "https://www.geoportal.rlp.de/cgi-bin/mapserv"
KARTE = "/data/mapbender/tools/wms_extent/metadata_bplan.map"
KATALOG = "https://vocabulary.geoportal.rlp.de/geonetwork/srv/eng/csw"
QUELLENANGABE = ("Kommunen in Rheinland-Pfalz über Geoportal Rheinland-Pfalz (Zentrale Stelle GDI-RP), Planumringe, dl-de/by-2.0, "
                 "Daten bearbeitet; Lizenz der Planurkunden je Kommune")
JE_ABRUF = 50

RP = "{https://www.geoportal.rlp.de}"
GML = "{http://www.opengis.net/gml/3.2}"
GMD = "{http://www.isotc211.org/2005/gmd}"
GCO = "{http://www.isotc211.org/2005/gco}"
FNP = re.compile(r"fl(ä|ae)chennutzungspl|\bFNP\b", re.I)  # stehen vereinzelt zwischen den Bebauungsplänen
EMAIL = re.compile(rb"<gdi-rp:responsible_party_email>[^<]*</gdi-rp:responsible_party_email>")
ARTEN = {
    "Qualifizierter Bebauungsplan": None, "Einfacher Bebauungsplan": None, "Vorhabenbezogener Bebauungsplan": None,
    "Bebauungsplan nach Paragraph 13": "Bebauungsplan nach § 13 BauGB",
    "Bebauungsplan Innenentwicklung": "Bebauungsplan der Innenentwicklung",
    "Ergänzungssatzung": None, "Klarstellungssatzung": None, "Innenbereichssatzung": None, "Entwicklungssatzung": None,
    "Aussenbereichssatzung": "Außenbereichssatzung", "Örtliche Bauvorschrift": None,
}


def _parameter(**mehr: str) -> dict:
    return {"map": KARTE, "SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": "gdi-rp:bplan_polygon", **mehr}


def anzahl_online(client: httpx.Client) -> int:
    r = client.get(URL, params=_parameter(RESULTTYPE="hits"))
    r.raise_for_status()
    return int(re.search(r'numberMatched="(\d+)"', r.text).group(1))


def _datum(wert: str | None) -> str | None:
    """JJJJ-MM-TT oder TT.MM.JJJJ; 1900-01-01 steht für „unbekannt“."""
    t = (wert or "").strip()
    if m := re.fullmatch(r"(\d\d)\.(\d\d)\.(\d{4})", t):
        t = f"{m[3]}-{m[2]}-{m[1]}"
    try:
        d = date.fromisoformat(t)
    except ValueError:
        return None
    return t if date(1900, 1, 1) < d <= date.today() else None


def metadaten(xml: bytes) -> dict[str, dict]:
    """UUID -> Datum, Art, Stand, Lizenz und Dokument aus ISO-19139-Datensätzen."""
    erg = {}
    for m in ET.fromstring(xml).iter(f"{GMD}MD_Metadata"):
        texte = lambda name: [" ".join("".join(e.itertext()).split()) for e in m.iter(f"{GMD}{name}")]  # noqa: B023, E731
        worte = texte("keyword")
        zitat = m.find(f"{GMD}identificationInfo/*/{GMD}citation/{GMD}CI_Citation")
        daten = {} if zitat is None else {
            e.find(f".//{GMD}CI_DateTypeCode").get("codeListValue"): e.findtext(f".//{GCO}Date")
            for e in zitat.iter(f"{GMD}CI_Date") if e.find(f".//{GMD}CI_DateTypeCode") is not None}
        erg[m.findtext(f"{GMD}fileIdentifier/{GCO}CharacterString")] = {
            "datum": _datum(daten.get("publication")),
            "art": next((ARTEN[w] or w for w in worte if w in ARTEN), None),
            "stand": "ausser_kraft" if "Untergegangen" in worte else "festgesetzt",
            "lizenz": next((t.split(" - ")[0].removeprefix("Lizenz: ") for t in texte("otherConstraints") if t.startswith("Lizenz: ")), None),
            "dokument": next((u for u in texte("URL") if u.startswith("http") and "epsg-registry" not in u), None),
        }
    return erg


def _katalog(client: httpx.Client, uuids: list[str]) -> dict[str, dict]:
    for versuch in range(4):
        try:
            r = client.get(KATALOG, params={"service": "CSW", "version": "2.0.2", "request": "GetRecordById", "elementSetName": "full",
                                            "outputSchema": "http://www.isotc211.org/2005/gmd", "id": ",".join(uuids)})
            r.raise_for_status()
            return metadaten(r.content)
        except (httpx.HTTPError, ET.ParseError):
            if versuch == 3:
                raise
            time.sleep(5 * (versuch + 1))
    raise AssertionError


def herunterladen(basis: Path) -> dict:
    basis.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=300, headers={"User-Agent": USER_AGENT}) as client:
        gemeldet = anzahl_online(client)
        r = client.get(URL, params=_parameter(SRSNAME="urn:ogc:def:crs:EPSG::25832"))
        r.raise_for_status()
        inhalt = EMAIL.sub(b"", r.content)  # Adressen der Sachbearbeitung brauchen wir nicht
        uuids = list(dict.fromkeys(e.text for e in ET.fromstring(inhalt).iter(f"{RP}uuid") if e.text))
        if len(uuids) < 0.9 * gemeldet:
            raise RuntimeError(f"B-Pläne RP: nur {len(uuids)} von {gemeldet} Plänen erhalten")
        pakete = [uuids[i:i + JE_ABRUF] for i in range(0, len(uuids), JE_ABRUF)]
        zusatz: dict[str, dict] = {}
        with ThreadPoolExecutor(4) as pool:
            for i, teil in enumerate(pool.map(lambda p: _katalog(client, p), pakete), 1):
                zusatz |= teil
                if i % 20 == 0 or i == len(pakete):
                    print(f"  {i}/{len(pakete)} Pakete mit Metadaten geladen", flush=True)
    (basis / "umringe.gml.gz").write_bytes(gzip.compress(inhalt))
    (basis / "metadaten.json").write_text(json.dumps(zusatz, ensure_ascii=False), encoding="utf-8")
    meta = {"url": URL, "anzahl_quelle": gemeldet, "plaene": len(uuids), "mit_metadaten": len(zusatz),
            "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (basis / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return meta


def _ring(e: ET.Element) -> list[list[float]]:
    z = [float(x) for x in e.findtext(f".//{GML}posList").split()]
    return [list(p) for p in zip(z[::2], z[1::2])]


def plan(titel: str, kurz: str, link: str, m: dict) -> dict:
    nummer = re.search(r"BPlan\.(\d{8}\.[\w.]*\w)", link + " " + kurz)
    dokument = m.get("dokument")
    ordner = re.search(r"/BPlan2/\d{8}_([^/]+)/", dokument or "")
    name = " ".join(titel.split())
    if nummer:  # der Sammeldienst hängt die Gemeinde an: „Auf den Püschen 1. Änderung - Ortsgemeinde Oberahr“
        name = re.sub(r"^(.+\S) - \S.*?$", r"\1", name) if name.count(" - ") == 1 else name.rsplit(" - ", 1)[0]
    lizenz = m.get("lizenz")
    attr = {"_name": name or "ohne Namen", "_art": m.get("art"), "_datum": m.get("datum"), "_stand": m.get("stand", "festgesetzt"),
            "_dokument": dokument, "_gemeinde": ordner and ordner[1].replace("_", " "), "nummer": nummer and nummer[1],
            "beschreibung": " ".join(kurz.split()) or None, "lizenz_kommune": lizenz}
    if lizenz and "-nc-" in lizenz:
        attr["_lizenz"] = "nur nicht kommerziell"
    return {k: v for k, v in attr.items() if v is not None}


def features_lesen(basis: Path) -> Iterator[tuple[str, dict, str]]:
    zusatz = json.loads((basis / "metadaten.json").read_text(encoding="utf-8"))
    plaene: dict[str, tuple[dict, list]] = {}
    for f in ET.fromstring(gzip.decompress((basis / "umringe.gml.gz").read_bytes())).iter(f"{RP}bplan_polygon"):
        feld = lambda n: f.findtext(f"{RP}{n}") or ""  # noqa: B023, E731
        flaechen = [[_ring(r) for art in ("exterior", "interior") for r in p.findall(f"{GML}{art}")] for p in f.iter(f"{GML}Polygon")]
        uuid = feld("uuid")
        if not uuid or not flaechen or FNP.search(feld("title")):
            continue
        # ein Plan kann aus mehreren Flächen mit derselben UUID bestehen
        plaene.setdefault(uuid, (plan(feld("title"), feld("abstract"), feld("link"), zusatz.get(uuid, {})), []))[1].extend(flaechen)
    for uuid, (attr, flaechen) in plaene.items():
        yield uuid, attr, json.dumps({"type": "MultiPolygon", "coordinates": flaechen,
                                      "crs": {"type": "name", "properties": {"name": "EPSG:25832"}}})

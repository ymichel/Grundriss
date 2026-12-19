"""Bebauungspläne Saarland: je Gemeinde ein INSPIRE-Dienst (plu:SpatialPlan) im Geoportal Saarland.

Die Liste der Dienste kommt aus der Übersicht der OGC-API des Geoportals. Jeder Dienst liefert die
Geltungsbereiche und dazu ein Verzeichnis der Planurkunden (plu:OfficialDocumentation). Festsetzungen
wie die GRZ und das Datum des Inkrafttretens enthalten die Dienste nicht.
"""

from __future__ import annotations

import gzip
import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .wfs import USER_AGENT, WfsQuelle, _get, _params, anzahl_treffer

UEBERSICHT = "https://geoportal.saarland.de/spatial-objects/"
TITEL = "INSPIRE-WFS SL Geplante Bodennutzung Bebauungspläne "
DIENST = "https://geoportal.saarland.de/gdi-sl/inspirewfs_Geplante_Bodennutzung_XPlan_"
QUELLENANGABE = ("Gemeinden im Saarland über Geoportal Saarland, Bebauungspläne (INSPIRE), "
                 "alle Nutzungsarten frei laut Dienst, Daten bearbeitet")
TYPEN = {"plaene": "plu:SpatialPlan", "dokumente": "plu:OfficialDocumentation"}

GML = "{http://www.opengis.net/gml/3.2}"
PLU = "{http://inspire.ec.europa.eu/schemas/plu/4.0}"
BASE2 = "{http://inspire.ec.europa.eu/schemas/base2/2.0}"
XLINK = "{http://www.w3.org/1999/xlink}"


def _client() -> httpx.Client:
    return httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


def dienste(client: httpx.Client) -> dict[str, str]:
    """Gemeinde -> URL des Dienstes."""
    seite = _get(client, UEBERSICHT, {}).text
    nummern = {}
    for nr, titel in re.findall(r'spatial-objects/(\d+)"[^>]*>\s*(?:<[^>]+>\s*)*([^<]+)', seite):
        titel = html.unescape(titel).strip()
        if titel.startswith(TITEL):
            nummern[titel[len(TITEL):].split(" (")[0].split(", Saar")[0].strip()] = nr
    if not nummern:
        raise RuntimeError(f"Keine B-Plan-Dienste unter {UEBERSICHT} gefunden (Aufbau geändert?)")

    def url(nr: str) -> str:
        u = _get(client, UEBERSICHT + nr, {"f": "json"}).json()["accessUrl"].rstrip("?")
        if not u.startswith(DIENST):
            raise RuntimeError(f"Unerwartete Dienstadresse: {u}")
        return u

    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(zip(nummern, pool.map(url, nummern.values())))


def quelle(url: str, typ: str) -> WfsQuelle:
    return WfsQuelle(url=url, typename=typ, sort_by=None, srs="urn:ogc:def:crs:EPSG::25832", seitengroesse=15_000, format="gml")


def anzahl_online(client: httpx.Client) -> int:
    with ThreadPoolExecutor(max_workers=6) as pool:
        return sum(pool.map(lambda u: anzahl_treffer(client, quelle(u, TYPEN["plaene"])), dienste(client).values()))


def herunterladen(basis: Path) -> dict:
    basis.mkdir(parents=True, exist_ok=True)
    with _client() as client:
        liste = dienste(client)
        print(f"B-Pläne SL: {len(liste)} Gemeinden mit Dienst", flush=True)

        def eine(paar: tuple[str, str]) -> dict:
            gemeinde, url = paar
            name = url[len(DIENST):]
            eintrag = {"gemeinde": gemeinde, "url": url, "name": name}
            for teil, typ in TYPEN.items():
                q = quelle(url, typ)
                soll = anzahl_treffer(client, q)
                inhalt = _get(client, url, _params(q, COUNT=q.seitengroesse)).content
                ist = len(re.findall(rb"<wfs:member[\s>]", inhalt))
                if ist != soll:
                    raise RuntimeError(f"{gemeinde}: {ist} statt {soll} Objekte ({typ})")
                (basis / f"{name}_{teil}.gml.gz").write_bytes(gzip.compress(inhalt))
                eintrag[teil] = soll
            return eintrag

        with ThreadPoolExecutor(max_workers=4) as pool:
            eintraege = list(pool.map(eine, liste.items()))
    meta = {"dienste": eintraege, "anzahl_quelle": sum(e["plaene"] for e in eintraege),
            "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (basis / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  {meta['anzahl_quelle']} Pläne geladen", flush=True)
    return meta


# --------------------------------------------------------------------------- Lesen

def planname(titel: str) -> str:
    """'BP_Plan_In_der_Schank__2__Aenderung' -> 'In der Schank 2 Aenderung'"""
    ohne = re.sub(r"^BP_Plan_", "", titel.strip())
    return re.sub(r"[_\s]+", " ", ohne).strip() or titel.strip()


def dokumente_lesen(gml: bytes) -> dict[str, str]:
    """Kennung des Dokuments -> Adresse der Planurkunde."""
    links = {}
    for d in ET.fromstring(gml).iter(PLU + "OfficialDocumentation"):
        for e in d.iter(BASE2 + "link"):
            if e.text and e.text.strip().startswith("http"):
                adresse = re.sub(r"^http://geoportal\.saarland\.de/", "https://geoportal.saarland.de/", e.text.strip())
                links[d.get(GML + "id")] = urllib.parse.quote(adresse, safe=":/?&=%#+,;()")
                break
    return links


def plaene_lesen(gml: bytes, gemeinde: str, dokumente: dict[str, str]) -> Iterator[tuple[str, dict, str]]:
    """(Kennung, Attribute, Geometrie als GML) je Plan."""
    for p in ET.fromstring(gml).iter(PLU + "SpatialPlan"):
        extent = p.find(PLU + "extent")
        if extent is None or not len(extent):
            continue

        def wert(feld: str) -> str | None:
            e = p.find(PLU + feld)
            return e.get(XLINK + "href", "").rsplit("/", 1)[-1] or None if e is not None else None

        titel = (p.findtext(PLU + "officialTitle") or "").strip()
        attr = {"titel": titel, "nummer": (p.findtext(PLU + "alternativeTitle") or "").strip() or None,
                "art": wert("planTypeName"), "verfahrensstand": wert("processStepGeneral"),
                "_name": planname(titel or p.get(GML + "id")), "_gemeinde": gemeinde}
        for e in p.findall(PLU + "officialDocument"):
            url = dokumente.get(e.get(XLINK + "href", "").rsplit("#", 1)[-1])
            if url:
                attr["_dokument"] = url
                break
        attr["_stand"] = {"legalForce": "festgesetzt", "obsolete": "ausser_kraft"}.get(attr["verfahrensstand"], "im_verfahren")
        yield p.get(GML + "id"), {k: v for k, v in attr.items() if v}, ET.tostring(extent[0], encoding="unicode")


def features_lesen(basis: Path) -> Iterator[tuple[str, dict, str]]:
    meta = json.loads((basis / "meta.json").read_text(encoding="utf-8"))
    for d in meta["dienste"]:
        dokumente = dokumente_lesen(gzip.decompress((basis / f"{d['name']}_dokumente.gml.gz").read_bytes()))
        for kennung, attr, gml in plaene_lesen(gzip.decompress((basis / f"{d['name']}_plaene.gml.gz").read_bytes()),
                                               d["gemeinde"], dokumente):
            yield f"{d['name']}:{kennung}", attr, gml

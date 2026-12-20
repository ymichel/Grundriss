"""Bodenrichtwerte (BORIS), alle Stichtage, die die Länder als Dienst anbieten.

Berlin:      je Jahrgang ein WFS https://gdi.berlin.de/services/wfs/brw<JAHR> (GeoJSON), dl-de/zero-2.0
Brandenburg: ein WFS https://isk.geobasis-bb.de/ows/boris_wfs mit allen Stichtagen (nur GML),
             Attribute (BR_Bodenrichtwert) und Flächen (BR_BodenrichtwertFlaeche) getrennt, dl-de/by-2.0
Hessen:      je Stichtag ein WFS https://www.gds.hessen.de/wfs2/boris/cgi-bin/brw/<JAHR>/wfs (GML, BRM 2.1,
             Geometrie am Objekt, UTM32), frei nach § 17 Abs. 4 BauGB-AV. Stichtage alle zwei Jahre.
Bremen:      ein WFS mit dem aktuellen Stichtag (GML, BRM 2.x, UTM32), CC BY 4.0
Hamburg:     ein WFS mit allen Jahrgängen (GML, UTM32), dl-de/by-2.0. Je Zone mehrere Werte (je Nutzung einer).
Mecklenburg-Vorpommern: ein WFS mit dem aktuellen Stichtag, je Nutzungsart eine Ebene (GML, UTM33), CC BY 4.0
Nordrhein-Westfalen: je Jahrgang ein ZIP mit Shapefile (UTM32), dl-de/zero-2.0
Sachsen-Anhalt: je Stichtag ein ZIP mit CSV und WKT-Flächen (UTM32), dl-de/by-2.0. Stichtage alle zwei Jahre.
Sachsen:     keine landesweiten Daten; offene Dienste der Städte Leipzig und Chemnitz je Jahrgang (GeoJSON), dl-de/by-2.0
Thüringen:   ein WFS mit allen Stichtagen (GML, UTM32), CC BY 4.0. Stichtage alle zwei Jahre.

HH, NW, SN, ST und TH laden ohne weitere Angabe nur den neuesten Stichtag, frühere mit --jahre.

Abgleich je (Land, Stichtag): eine Zone bekommt nur dann eine neue Version, wenn sich ihr Hash
aus Originalattributen und Geometrie ändert. Zonen eines im Lauf enthaltenen Stichtags, die in der
Quelle fehlen, bekommen gueltig_bis. Stichtage, die im Lauf nicht vorkommen, bleiben unberührt.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import html
import io
import json
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import psycopg

from . import wfs
from .bplan_by import Stelle, _holen, _wfs
from .wfs import USER_AGENT, WfsQuelle

QUELLE = "boris"
BE_URL = "https://gdi.berlin.de/services/wfs/brw{jahr}"
BB_URL = "https://isk.geobasis-bb.de/ows/boris_wfs"
HE_URL = "https://www.gds.hessen.de/wfs2/boris/cgi-bin/brw/{jahr}/wfs"
# Niedersachsen: gleiches AdV-Modell wie Hessen, ein Dienst mit dem aktuellen Stichtag
NI_URL = "https://opendata.lgln.niedersachsen.de/doorman/noauth/boris_wfs"
# Bremen: eigener Dienst beim LGLN, der auch die niedersächsischen Zonen enthält
HB_URL = "https://opendata.lgln.niedersachsen.de/doorman/noauth/borishb_wfs"
HH_URL = "https://geodienste.hamburg.de/HH_WFS_Bodenrichtwerte"
MV_URL = "https://www.geodaten-mv.de/dienste/bodenrichtwerte_wfs"
MV_EBENEN = ("wohnbauflaeche", "gemischte_bauflaeche", "gewerbliche_bauflaeche", "sonderbauflaeche", "sanierungsgebiet",
             "ewzkuerzelicklungsbereich", "soziale_stadt", "stadtumbau", "bebaute_flaeche_im_aussenbereich",
             "ackerland", "gruenland", "forst")
TH_URL = "https://www.geoproxy.geoportal-th.de/geoproxy/services/boris/boris_wfs"
NW_BASIS = "https://www.opengeodata.nrw.de/produkte/infrastruktur_bauen_wohnen/boris/BRW/"
# Die Download-Adressen enthalten eine laufende Nummer und stehen nur auf der Open-Data-Seite
ST_SEITE = "https://www.lvermgeo.sachsen-anhalt.de/de/gdp-open-data.html"
SN_LEIPZIG = "https://geodienste.leipzig.de/l3/OpenData/wfs"
SN_CHEMNITZ = "https://services6.arcgis.com/jiszdsDupTUO3fSM/arcgis/rest/services"
QUELLENANGABE = {
    "SN": "Gutachterausschüsse für Grundstückswerte in den Städten Leipzig und Chemnitz, Bodenrichtwerte, dl-de/by-2.0, Daten bearbeitet",
    "HH": "Freie und Hansestadt Hamburg, Landesbetrieb Geoinformation und Vermessung, Bodenrichtwerte, dl-de/by-2.0",
    "MV": "© GeoBasis-DE/M-V, Gutachterausschüsse für Grundstückswerte in Mecklenburg-Vorpommern, Bodenrichtwerte, CC BY 4.0",
    "NW": "Gutachterausschüsse für Grundstückswerte in Nordrhein-Westfalen, BORIS-NRW, dl-de/zero-2.0",
    "ST": "© GeoBasis-DE / LVermGeo ST, Gutachterausschuss für Grundstückswerte in Sachsen-Anhalt, Bodenrichtwerte, dl-de/by-2.0",
    "TH": "© GDI-Th, Gutachterausschüsse für Grundstückswerte in Thüringen, Bodenrichtwerte, CC BY 4.0",
    "BE": "Geoportal Berlin / Bodenrichtwerte (Gutachterausschuss für Grundstückswerte in Berlin), dl-de/zero-2.0",
    "BB": "GeoBasis-DE/LGB, Gutachterausschüsse für Grundstückswerte im Land Brandenburg, dl-de/by-2.0",
    "HE": "Gutachterausschüsse für Immobilienwerte in Hessen / HVBG, BORIS Hessen, frei nach § 17 Abs. 4 BauGB-AV",
    "HB": "Gutachterausschuss für Grundstückswerte in Bremen / LGLN, BORIS Bremen, CC BY 4.0",
    "NI": "Gutachterausschüsse für Grundstückswerte in Niedersachsen / LGLN, BORIS.NI, dl-de/by-2.0",
}
QUELL_SRID = {"HB": 25832, "HE": 25832, "NI": 25832, "HH": 25832, "NW": 25832, "ST": 25832, "TH": 25832}
# Länder, deren Flächen als WKT bzw. WKB statt als GML in staging.boris_flaeche stehen
OHNE_GML = ("MV", "NW", "ST")
MIT_JAHREN = ("BE", "HE", "HH", "NW", "SN", "ST", "TH")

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


def _gleich(feld: str, wert: str) -> str:
    return ('<fes:Filter xmlns:fes="http://www.opengis.net/fes/2.0"><fes:PropertyIsEqualTo>'
            f"<fes:ValueReference>{feld}</fes:ValueReference><fes:Literal>{wert}</fes:Literal>"
            "</fes:PropertyIsEqualTo></fes:Filter>")


def hh_quelle(jahr: int) -> WfsQuelle:
    return WfsQuelle(url=HH_URL, typename="app:lgv_brw_zoniert_alle", sort_by=None, srs="EPSG:25832",
                     seitengroesse=10_000, format="gml", filter=_gleich("jahrgang", str(jahr)))


def hb_quelle() -> WfsQuelle:
    land = "/".join(f"boris:{t}" for t in ("gemeinde", "BR_Gemeinde", "kennzeichen", "BR_Gemeindekennzeichen", "land"))
    f = _gleich(land, "04").replace("<fes:Filter ", '<fes:Filter xmlns:boris="http://www.adv-online.de/namespaces/adv/boris/2.0" ')
    return WfsQuelle(url=HB_URL, typename="boris:BR_BodenrichtwertZonal", sort_by=None,
                     srs="urn:ogc:def:crs:EPSG::25832", seitengroesse=5000, format="gml", filter=f)


def th_quelle(stichtag: str) -> WfsQuelle:
    return WfsQuelle(url=TH_URL, typename="boris:bodenrichtwertzone", sort_by=None,
                     srs="urn:ogc:def:crs:EPSG::25832", seitengroesse=2000, format="gml",
                     filter=_gleich("boris:STICHTAG", stichtag))


def th_stichtag(jahr: int) -> str:
    """Bis 2020 gilt der 31.12., seit 2022 der 1.1. (jeweils gerade Jahre)."""
    return f"{jahr}-12-31" if jahr <= 2020 else f"{jahr}-01-01"


def nw_dateien(client: httpx.Client) -> dict[int, dict]:
    """Jahrgang -> {url, stand, groesse}. Das aktuelle Paket trägt kein Jahr im Namen."""
    r = client.get(NW_BASIS + "index.json")
    r.raise_for_status()
    gefunden, aktuell = {}, None
    for ds in r.json()["datasets"]:
        for f in ds["files"]:
            m = re.fullmatch(r"BRW_(?:(\d{4})_)?EPSG25832_Shape\.zip", f["name"])
            if m:
                eintrag = {"url": NW_BASIS + f["name"], "stand": f["timestamp"][:10], "groesse": int(f["size"])}
                if m.group(1):
                    gefunden[int(m.group(1))] = eintrag
                else:
                    aktuell = eintrag
    if not aktuell or not gefunden:
        raise RuntimeError(f"Bodenrichtwert-Pakete unter {NW_BASIS} nicht gefunden (Aufbau geändert?)")
    gefunden[max(gefunden) + 1] = aktuell
    return gefunden


def st_dateien(client: httpx.Client) -> dict[int, dict]:
    """Jahr des Stichtags -> {url, stand} der vollständigen Pakete mit CSV (ab 31.12.2016)."""
    r = client.get(ST_SEITE)
    r.raise_for_status()
    gefunden = {}
    for pfad, zahl in re.findall(r'href="([^"]*/brw_(\d{8})(?:_v\d+)?\.zip)"', html.unescape(r.text)):
        # mal JJJJMMTT, mal TTMMJJJJ
        tag = f"{zahl[:4]}-{zahl[4:6]}-{zahl[6:]}" if zahl[:2] == "20" and zahl[4:6] in ("01", "12") else f"{zahl[4:]}-{zahl[2:4]}-{zahl[:2]}"
        stichtag = date.fromisoformat(tag)
        if stichtag >= date(2016, 12, 31):
            gefunden[stichtag.year] = {"url": str(httpx.URL(ST_SEITE).join(pfad)), "stand": tag, "groesse": None}
    if not gefunden:
        raise RuntimeError(f"Keine Bodenrichtwert-Pakete auf {ST_SEITE} gefunden (Seitenaufbau geändert?)")
    return gefunden


def _paket_laden(client: httpx.Client, paket: dict, ordner: Path) -> dict:
    """Lädt ein ZIP nach ordner/paket.zip, setzt einen abgebrochenen Download fort."""
    ordner.mkdir(parents=True, exist_ok=True)
    ziel, tmp = ordner / "paket.zip", ordner / "paket.tmp"
    merker = ordner / "paket.json"
    alt = json.loads(merker.read_text()) if merker.exists() else None
    if alt and {k: alt[k] for k in paket} != paket:
        for d in (ziel, tmp):
            d.unlink(missing_ok=True)
        alt = None
    if alt and ziel.exists():
        return alt
    meta = alt or {**paket, "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    merker.write_text(json.dumps(meta, indent=2))
    for versuch in range(1, 7):
        start = tmp.stat().st_size if tmp.exists() else 0
        try:
            with client.stream("GET", paket["url"], headers={"Range": f"bytes={start}-"} if start else {}) as r:
                if r.status_code != 416:  # 416: schon vollständig
                    r.raise_for_status()
                    gesamt = start + int(r.headers.get("content-length", 0)) if r.status_code == 206 else int(r.headers.get("content-length", 0))
                    gemeldet = time.monotonic()
                    with tmp.open("ab" if r.status_code == 206 else "wb") as f:
                        for block in r.iter_bytes(1 << 20):
                            f.write(block)
                            if time.monotonic() - gemeldet > 20:
                                gemeldet = time.monotonic()
                                print(f"  {f.tell() / 1e6:.0f} von {gesamt / 1e6:.0f} MB", flush=True)
            with zipfile.ZipFile(tmp) as z:
                if z.testzip():
                    raise zipfile.BadZipFile("beschädigt")
            tmp.rename(ziel)
            return meta
        except (httpx.HTTPError, zipfile.BadZipFile) as fehler:
            if isinstance(fehler, zipfile.BadZipFile):
                tmp.unlink(missing_ok=True)
            if versuch == 6:
                raise
            print(f"  Fehler ({fehler}), neuer Versuch in {2 ** versuch} s …", flush=True)
            time.sleep(2 ** versuch)
    raise AssertionError("unerreichbar")


def sn_jahre(client: httpx.Client) -> list[int]:
    """Nur Jahrgänge beider Städte: als aktuell gilt je Land der jüngste Stichtag, eine Stadt allein würde die andere verdrängen."""
    r = client.get(SN_LEIPZIG, params={"service": "WFS", "request": "GetCapabilities"})
    r.raise_for_status()
    d = client.get(SN_CHEMNITZ, params={"f": "json"})
    d.raise_for_status()
    chemnitz = {s["name"] for s in d.json()["services"]}
    return sorted(j for j in map(int, set(re.findall(r"OpenData:BRW_Zonen_(\d{4})", r.text))) if j >= 2020 and f"Bodenrichtwerte_{j}" in chemnitz)


def sn_stellen(jahr: int) -> dict[str, Stelle]:
    return {
        "leipzig": Stelle(SN_LEIPZIG, _wfs(f"OpenData:BRW_Zonen_{jahr}", outputFormat="application/json", srsName="EPSG:25833"), 25833, sn_leipzig),
        "chemnitz": Stelle(f"{SN_CHEMNITZ}/Bodenrichtwerte_{jahr}/FeatureServer/0/query",
                           {"where": "1=1", "outFields": "*", "outSR": "25833", "orderByFields": "OBJECTID", "f": "geojson"}, 25833, sn_chemnitz,
                           seiten=("resultRecordCount", "resultOffset", 2000)),
    }


def _auswahl(land: str, vorhanden: list[int], jahre: list[int] | None) -> list[int]:
    if not jahre:
        return [max(vorhanden)]
    fehlend = sorted(set(jahre) - set(vorhanden))
    if fehlend:
        raise SystemExit(f"{land}: nicht vorhanden: {fehlend}. Angeboten werden {sorted(vorhanden)}.")
    return sorted(jahre)


def angebotene_jahre(client: httpx.Client, land: str, bis: int) -> list[int]:
    """Jahrgänge, die HH, NW, SN, ST und TH derzeit anbieten."""
    if land == "SN":
        return sn_jahre(client)
    if land == "NW":
        return sorted(nw_dateien(client))
    if land == "ST":
        return sorted(st_dateien(client))
    if land == "HH":
        # ab 2022 gilt der 1.1. des Jahrgangs als Stichtag; frühere Jahrgänge zählen anders und fehlen hier
        kandidaten = [(j, hh_quelle(j)) for j in range(2022, bis + 1)]
    else:
        kandidaten = [(j, th_quelle(th_stichtag(j))) for j in range(2008, bis + 1, 2)]
    return [j for j, q in kandidaten if wfs.anzahl_treffer(client, q)]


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
            raise SystemExit(f"--jahre gibt es nur für {', '.join(MIT_JAHREN)}")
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
    elif land == "HB":
        teile["aktuell"] = wfs.herunterladen(hb_quelle(), ordner / "aktuell")
    elif land == "MV":
        if jahre:
            raise SystemExit(f"--jahre gibt es nur für {', '.join(MIT_JAHREN)}")
        print(f"BORIS Mecklenburg-Vorpommern -> {ordner}")
        for ebene in MV_EBENEN:
            q = WfsQuelle(url=MV_URL, typename=f"boris:{ebene}", sort_by=None, seitengroesse=5000, format="gml")
            teile[ebene] = wfs.herunterladen(q, ordner / ebene)
    elif land in ("HH", "NW", "SN", "ST", "TH"):
        with httpx.Client(timeout=300, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
            auswahl = _auswahl(land, angebotene_jahre(client, land, abrufdatum.year + 1), jahre)
            print(f"BORIS {land}: {', '.join(map(str, auswahl))} -> {ordner}", flush=True)
            for jahr in auswahl:
                if land in ("NW", "ST"):
                    pakete = nw_dateien(client) if land == "NW" else st_dateien(client)
                    teile[str(jahr)] = _paket_laden(client, pakete[jahr], ordner / str(jahr))
                elif land == "SN":
                    (ordner / str(jahr)).mkdir(parents=True, exist_ok=True)
                    for stadt, stelle in sn_stellen(jahr).items():
                        features = _holen(client, stelle)
                        (ordner / str(jahr) / f"{stadt}.json.gz").write_bytes(gzip.compress(json.dumps(features, ensure_ascii=False).encode()))
                        teile[f"{jahr} {stadt}"] = {"anzahl_quelle": len(features), "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                        print(f"  {stadt} {jahr}: {len(features)} Zonen", flush=True)
                else:
                    q = hh_quelle(jahr) if land == "HH" else th_quelle(th_stichtag(jahr))
                    teile[str(jahr)] = wfs.herunterladen(q, ordner / str(jahr))
    else:
        raise SystemExit(f"Für {land} gibt es keinen BORIS-Importer")

    meta = {
        "land": land,
        "url": {"BB": BB_URL, "BE": BE_URL, "HE": HE_URL, "NI": NI_URL, "HB": HB_URL, "HH": HH_URL, "MV": MV_URL, "NW": NW_BASIS,
                "SN": "https://geomis.sachsen.de", "ST": ST_SEITE, "TH": TH_URL}[land],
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


# Kontaktdaten und Darstellung: gehören nicht zum Wert und würden bei jeder neuen Telefonnummer neue Fassungen erzeugen
_WEGLASSEN = re.compile(r"GUTACHTERAUSSCHUSS_|LEBENSZEITBEGINNT$|.*_GFI$|GML_ID$")


_MV_MERKMALE = ("anukuerzel", "enukuerzel", "bawkuerzel", "gezkon", "wgfkon", "grzkon", "bmzkon", "flaekon", "tiekon")


def _wkt(el: ET.Element) -> str | None:
    """Flächen eines GML-Elements als WKT, ohne entartete Ringe (unter vier Punkten), an denen PostGIS scheitert."""
    polygone = []
    for polygon in el.iter(GML + "Polygon"):
        ringe = []
        for rand in polygon:
            werte = (rand.findtext(f".//{GML}posList") or "").split()
            punkte = [f"{x} {y}" for x, y in zip(werte[::2], werte[1::2])]
            if punkte and punkte[0] != punkte[-1]:
                punkte.append(punkte[0])
            if len(punkte) >= 4:
                ringe.append("(" + ",".join(punkte) + ")")
            elif _lokal(rand.tag) == "exterior":
                break
        if ringe:
            polygone.append("(" + ",".join(ringe) + ")")
    return "MULTIPOLYGON(" + ",".join(polygone) + ")" if polygone else None


def flache_zonen_lesen(ordner: Path, land: str) -> Iterator[tuple[str, str, dict, str | None]]:
    """(zone_id, flaeche_id, Attribute, GML) aus Diensten mit flachen Objekten (HH, MV, TH)."""
    gesehen: Counter = Counter()
    for teil in sorted(p for p in ordner.iterdir() if p.is_dir()):
        for obj in _members(teil, "gml.gz"):
            attr, gml = {}, None
            for kind in obj:
                name = _lokal(kind.tag)
                if len(kind):
                    if name.lower() in ("geom", "geom_zone") or (land == "MV" and name != "boundedBy"):
                        gml = _wkt(kind) if land == "MV" else ET.tostring(list(kind)[0], encoding="unicode")
                elif kind.text and kind.text.strip() and not _WEGLASSEN.match(name):
                    attr[name] = kind.text.strip()
            if land == "MV":
                # Der Dienst liefert keine Kennung: Ebene und Fläche bestimmen die Zone. Liegen mehrere Werte auf
                # derselben Fläche, unterscheiden sie Nutzung und Maß der Bebauung, zuletzt eine laufende Nummer.
                attr["ebene"] = teil.name
                kennung = hashlib.sha256("|".join([teil.name, *(attr.get(k, "") for k in _MV_MERKMALE), gml or ""]).encode()).hexdigest()[:16]
                gesehen[kennung] += 1
                zone_id = kennung if gesehen[kennung] == 1 else f"{kennung}-{gesehen[kennung]}"
            else:
                zone_id = attr["richtwertnummer"] if land == "HH" else obj.attrib[GML + "id"].rsplit(".", 1)[-1]
            yield zone_id, f"{teil.name}:{zone_id}", attr, gml


def st_zonen_lesen(ordner: Path) -> Iterator[tuple[str, str, dict, str | None]]:
    csv.field_size_limit(1 << 30)
    for teil in sorted(p for p in ordner.iterdir() if p.is_dir()):
        with zipfile.ZipFile(teil / "paket.zip") as z:
            namen = [n for n in z.namelist() if re.search(r"(^|/)br_15_[^/]*\.csv$", n)]
            if len(namen) != 1:
                raise RuntimeError(f"{teil / 'paket.zip'}: CSV mit den Zonen nicht gefunden ({namen})")
            with z.open(namen[0]) as f:
                for zeile in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""), delimiter="|"):
                    flaeche = zeile.pop("KOORWERT")
                    attr = {k: v for k, v in zeile.items() if k and v}
                    # Gutachterausschuss und Nummer: der Gemeindeschlüssel fehlt bei einzelnen Zonen
                    zone_id = f"{attr['GASL']}-{attr['WNUM']}"
                    yield zone_id, f"{teil.name}:{zone_id}", attr, flaeche or None


def nw_zonen_lesen(ordner: Path) -> Iterator[tuple[str, str, dict, str | None]]:
    import pyogrio

    for teil in sorted(p for p in ordner.iterdir() if p.is_dir()):
        with zipfile.ZipFile(teil / "paket.zip") as z:
            namen = [n for n in z.namelist() if n.endswith("_Polygon.shp")]
        if len(namen) != 1:
            raise RuntimeError(f"{teil / 'paket.zip'}: Shapefile mit den Zonen nicht gefunden ({namen})")
        meta, _, geometrien, felder = pyogrio.raw.read(f"/vsizip/{teil / 'paket.zip'}/{namen[0]}")
        spalten = list(zip(meta["fields"], felder))
        for i, wkb in enumerate(geometrien):
            attr = {str(name): str(werte[i]) for name, werte in spalten if werte[i] not in (None, "")}
            zone_id = f"{attr['GESL']}-{attr['WNUM']}"
            yield zone_id, f"{teil.name}:{zone_id}", attr, wkb.hex() if wkb is not None else None


_SN_EZ = {"Baureifes Land": "B", "Rohbauland": "R", "Bauerwartungsland": "E", "Sonstige Flächen": "SF", "Flächen der Land- oder Forstwirtschaft": "LF"}
# Leipzig nennt die Nutzung nur als Text; hier die Kürzel nach der Bodenrichtwertrichtlinie
_SN_NUTZUNG = {
    "Wohnbaufläche": "W", "reines Wohngebiet": "WR", "allgemeines Wohngebiet": "WA", "gemischte Baufläche": "M", "Dorfgebiet": "MD",
    "Mischgebiet": "MI", "Kerngebiet": "MK", "Urbanes Gebiet": "MU", "gewerbliche Baufläche": "G", "Gewerbegebiet": "GE", "Industriegebiet": "GI",
    "Sonderbaufläche": "S", "Sondergebiet für Erholung": "SE", "sonstige Sondergebiete": "SO", "Baufläche für Gemeinbedarf": "GB", "Acker": "A",
    "Grünland": "GR", "Erwerbsgartenanbaufläche": "EGA", "Unland, Geringstland, Bergweide, Moor": "UN", "forstwirtschaftliche Fläche": "F",
    "Kleingartenfläche": "KGA", "Freizeitgartenfläche": "FGA", "Campingplatz": "CA", "Sportfläche": "SPO", "sonstige private Fläche": "SG",
    "Friedhof": "FH", "Wasserfläche": "WF", "Abbauland": "AB", "Gemeinbedarfsfläche": "GF", "Sondernutzungsfläche": "SN"}
_SN_TEXT = {v: k for k, v in _SN_NUTZUNG.items()}


def _sauber(p: dict, *weg: str) -> dict:
    """Leipzig füllt Texte mit Leerzeichen auf mehrere tausend Zeichen auf, „---“ steht für „keine Angabe“."""
    werte = {k: " ".join(v.split()) if isinstance(v, str) else v for k, v in p.items() if k not in weg}
    return {k: v for k, v in werte.items() if v not in (None, "", "---")}


def sn_leipzig(features: list[dict]) -> Iterator[tuple[str, dict, dict]]:
    for f in features:
        p = _sauber(f["properties"], "objectid", "basbe", "basma", "bezug", "brzname", "umart", "lumnum", "frei")
        art, zusatz = p.get("nuta") or "", p.get("ergnuta")
        yield f"L-{p['wnum']}", p | {
            "_stichtag": p["stag"][:10], "_nr": p["wnum"], "_brw": p.get("brw"), "_ez": _SN_EZ.get(p.get("entw")),
            # „Gemeinbedarfsfläche (kein Bauland)“
            "_code": _SN_NUTZUNG.get(re.sub(r"\s*\(.*", "", art)), "_nutzung": " – ".join(x for x in (art, zusatz) if x), "_beitrag": p.get("beit"),
            "_gfz": p.get("wgfz"), "_flaeche": p.get("flae"), "_tiefe": p.get("gtie"), "_geschosse": p.get("gez"), "_gemeinde": "Leipzig",
            "nutzung.ergaenzung": "ASB" if zusatz == "Bebaute Flächen im Außenbereich" else None}, f["geometry"]


def sn_chemnitz(features: list[dict]) -> Iterator[tuple[str, dict, dict]]:
    for f in features:
        p = _sauber(f["properties"], "OBJECTID", "SHAPE__Area", "SHAPE__Length")
        if "BRW" not in p:
            continue  # Umrisse der Sanierungsgebiete ohne Wert
        # SU = sanierungsunbeeinflusst: Wert ohne die Verbesserungen durch die Sanierung
        art, sanierung = p["NUTZUNGSART"].removeprefix("SU-"), p["NUTZUNGSART"].startswith("SU-")
        text = {"ASB": "bebaute Fläche im Außenbereich", "GAR": "Garagen, Stellplatzanlagen, Parkhäuser"}.get(art) or _SN_TEXT.get(art)
        yield f"C-{p['ID']}", p | {
            "_stichtag": "-".join(reversed(p["STICHTAG"].split("."))), "_nr": str(p["ID"]), "_brw": p["BRW"],
            "_name": "Sanierungsgebiet, Wert ohne Einfluss der Sanierung" if sanierung else None,
            "_ez": "LF" if art in ("A", "F", "GR") else "SF" if art in ("FGA", "KGA") else "B",
            "_code": {"ASB": "W-ASB", "GAR": "S-GAR"}.get(art, art), "_nutzung": f"{text} ({art})" if text else art,
            "_gfz": p.get("WGFZ"), "_flaeche": p.get("FLAECHE"), "_tiefe": p.get("GRUNDSTUECKSTIEFE"), "_geschosse": p.get("GESCHOSSIGKEIT"),
            "_gemeinde": "Chemnitz", "nutzung.ergaenzung": "ASB" if art == "ASB" else None}, f["geometry"]


def sn_zonen_lesen(ordner: Path) -> Iterator[tuple[str, dict, dict]]:
    for teil in sorted(p for p in ordner.iterdir() if p.is_dir()):
        for stadt, stelle in sn_stellen(int(teil.name)).items():
            for zone_id, attr, geometrie in stelle.lesen(json.loads(gzip.decompress((teil / f"{stadt}.json.gz").read_bytes()))):
                yield zone_id, {k: v for k, v in attr.items() if v is not None}, geometrie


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
            elif land == "SN":
                for zone_id, attr, geometrie in sn_zonen_lesen(ordner):
                    cp.write_row((land, zone_id, None, json.dumps(attr, ensure_ascii=False), json.dumps(geometrie)))
                    n += 1
            elif land in ("HE", "NI", "HB"):
                flaechen = []
                for zone_id, flaeche_id, attr, gml in he_zonen_lesen(ordner):
                    cp.write_row((land, zone_id, flaeche_id, json.dumps(attr, ensure_ascii=False), None))
                    if gml:
                        flaechen.append((flaeche_id, gml))
                    n += 1
            elif land in ("HH", "MV", "TH", "ST", "NW"):
                flaechen = []
                leser = {"ST": st_zonen_lesen, "NW": nw_zonen_lesen}.get(land) or (lambda o: flache_zonen_lesen(o, land))
                for zone_id, flaeche_id, attr, flaeche in leser(ordner):
                    cp.write_row((land, zone_id, flaeche_id, json.dumps(attr, ensure_ascii=False), None))
                    if flaeche:
                        flaechen.append((flaeche_id, flaeche))
                    n += 1
            else:
                for zone_id, flaeche_id, attr in bb_zonen_lesen(ordner):
                    cp.write_row(("BB", zone_id, flaeche_id, json.dumps(attr, ensure_ascii=False), None))
                    n += 1
        if land not in ("BE", "BB", "SN"):
            with cur.copy("COPY staging.boris_flaeche (flaeche_id, gml) FROM STDIN") as cp:
                for row in flaechen:
                    cp.write_row(row)
            teile = json.loads((ordner / "meta.json").read_text())["teile"]
            # Pakete (NW, ST) nennen keine Anzahl; dort sichert die Prüfsumme des ZIP die Vollständigkeit
            erwartet = sum(t["anzahl_quelle"] for t in teile.values()) if land not in ("NW", "ST") else n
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
SPALTEN["NI"] = SPALTEN["HB"] = SPALTEN["HE"]


def _nutzung(code: str, zusatz: str) -> str:
    return f"""concat_ws(' – ', coalesce((SELECT min(bezeichnung) FROM boris.code_art_nutzung
                                   WHERE bezeichnung LIKE '%(' || ({code}) || ')'), {code}), nullif({zusatz}, ''))"""


SPALTEN["HH"] = {
    "stichtag": "make_date((a->>'jahrgang')::int, 1, 1)",
    "zonen_nr": "a->>'richtwertnummer'",
    "zonen_name": "a->>'stadtteil'",
    "brw": "(a->>'richtwert_euro')::numeric",
    "entwicklungszustand": "split_part(a->>'entwicklungszustand', ' ', 1)",
    "nutzung": "a->>'nutzung_kombiniert'",
    # Hamburg führt alles Bauland als „M“, je Zone mit einem Wert je Gebäudeart. Wohnen geht vor; Läden und
    # Geschäftshäuser sind teils nur Wertanteile des Erdgeschosses und dürfen den Bodenwert nicht bestimmen.
    "nutzung_code": """CASE WHEN a->>'nutzung' <> 'M' THEN a->>'nutzung'
                            WHEN a->>'nutzung_ergaenzung' IN ('EFH', 'MFH') THEN 'W-' || (a->>'nutzung_ergaenzung')
                            WHEN a->>'nutzung_ergaenzung' = 'PL' THEN 'G-PL'
                            ELSE concat_ws('-', 'M', a->>'nutzung_ergaenzung') END""",
    "beitragszustand": "a->>'beitragszustand'",
    "gfz": "boris.zahl_text(a->>'geschossfl_zahl')",
    "grz": "NULL::numeric",
    "flaeche_ref": "boris.zahl_text(a->>'grdstk_flaeche')",
    "tiefe_ref": "NULL::numeric",
    "vollgeschosse": "NULL::text",
    "gemeinde": "a->>'bezirk'",
}
SPALTEN["MV"] = {
    "stichtag": "to_date(a->>'stag', 'DD.MM.YYYY')",
    "zonen_nr": "'ohne Nummer (' || left(s.zone_id, 6) || substr(s.zone_id, 17) || ')'",
    "zonen_name": "concat_ws(', ', nullif(a->>'otn', ''), a->>'class')",
    "brw": "boris.zahl_text(a->>'brwkon')",
    "entwicklungszustand": "a->>'ewzkuerzel'",
    "nutzung": _nutzung("a->>'anukuerzel'", "a->>'enukuerzel'"),
    "nutzung_code": "a->>'anukuerzel'",
    "beitragszustand": "a->>'bazkuerzel'",
    "gfz": "boris.zahl_text(a->>'wgfkon')",
    "grz": "boris.zahl_text(a->>'grzkon')",
    "flaeche_ref": "boris.zahl_text(a->>'flaekon')",
    "tiefe_ref": "boris.zahl_text(a->>'tiekon')",
    "vollgeschosse": "a->>'gezkon'",
    "gemeinde": "a->>'otn'",
}
SPALTEN["TH"] = {
    "stichtag": "(a->>'STICHTAG')::date",
    "zonen_nr": "a->>'BODENRICHTWERTNUMMER'",
    "zonen_name": "a->>'BODENRICHTWERTZONENAME'",
    "brw": "boris.zahl_text(a->>'BODENRICHTWERT')",
    "entwicklungszustand": "boris.kuerzel_klammer(a->>'ENTWICKLUNGSZUSTAND')",
    "nutzung": "concat_ws(' – ', a->>'NUTZUNG_ART', a->>'NUTZUNG_ERGAENZUNG')",
    "nutzung_code": "a->>'NUTZUNGSART'",
    "beitragszustand": "boris.kuerzel_klammer(a->>'BEITRAGSRECHTLICHERZUSTAND')",
    "gfz": "boris.zahl_text(coalesce(a->>'WERTRELEVANTEGESCHOSSFLAECHENZAHL', a->>'GESCHOSSFLAECHENZAHL'))",
    "grz": "boris.zahl_text(a->>'GRUNDFLAECHENZAHL')",
    "flaeche_ref": "boris.zahl_text(a->>'FLAECHE')",
    "tiefe_ref": "boris.zahl_text(a->>'TIEFE')",
    "vollgeschosse": "a->>'VOLLGESCHOSSZAHL'",
    "gemeinde": "a->>'GEMEINDE'",
}
# CSV nach der bundesweiten Vereinbarung zum Datenaustausch (BEIT: 1 frei, 2 ebf, 3 ebp)
SPALTEN["ST"] = {
    "stichtag": "to_date(a->>'STAG', 'DD.MM.YYYY')",
    "zonen_nr": "concat_ws('-', a->>'GENU', a->>'WNUM')",
    "zonen_name": "coalesce(a->>'BRZNAME', a->>'ORTST')",
    "brw": "boris.zahl_text(a->>'BRW')",
    "entwicklungszustand": "a->>'ENTW'",
    "nutzung": _nutzung("a->>'NUTA'", "a->>'ERGNUTA'"),
    "nutzung_code": "a->>'NUTA'",
    "beitragszustand": "a->>'BEIT'",
    "gfz": "boris.zahl_text(coalesce(a->>'WGFZ', a->>'GFZ'))",
    "grz": "boris.zahl_text(a->>'GRZ')",
    "flaeche_ref": "boris.zahl_text(a->>'FLAE')",
    "tiefe_ref": "boris.zahl_text(a->>'GTIE')",
    "vollgeschosse": "a->>'GEZ'",
    "gemeinde": "a->>'GESL'",
}
SPALTEN["NW"] = {
    **SPALTEN["ST"],
    "stichtag": "(a->>'STAG')::date",
    "zonen_nr": "a->>'WNUM'",
    "zonen_name": "coalesce(a->>'BZN', a->>'ORTST')",
    # 0 steht in einigen Gemeinden für „keine Angabe“
    "gfz": "nullif(boris.zahl_text(a->>'GFZ'), 0)",
    "grz": "nullif(boris.zahl_text(a->>'GRZ'), 0)",
    "flaeche_ref": "nullif(boris.zahl_text(a->>'FLAE'), 0)",
    "tiefe_ref": "nullif(boris.zahl_text(a->>'GTIE'), 0)",
}


SPALTEN["SN"] = {
    "stichtag": "(a->>'_stichtag')::date",
    "zonen_nr": "a->>'_nr'",
    "zonen_name": "a->>'_name'",
    "brw": "boris.zahl_text(a->>'_brw')",
    "entwicklungszustand": "a->>'_ez'",
    "nutzung": "a->>'_nutzung'",
    "nutzung_code": "a->>'_code'",
    "beitragszustand": "a->>'_beitrag'",
    "gfz": "boris.zahl_text(a->>'_gfz')",
    "grz": "NULL::numeric",
    "flaeche_ref": "boris.zahl_text(a->>'_flaeche')",
    "tiefe_ref": "boris.zahl_text(a->>'_tiefe')",
    "vollgeschosse": "a->>'_geschosse'",
    "gemeinde": "a->>'_gemeinde'",
}


def abgleichen(conn: psycopg.Connection, land: str, abrufdatum: date, meta: dict, ordner: Path,
               erzwingen: bool = False) -> Ergebnis:
    spalten = SPALTEN[land]
    ausdruecke = ",\n                       ".join(f"{e} AS {n}" for n, e in spalten.items())
    lesen = "f.gml::geometry" if land in OHNE_GML else "ST_GeomFromGML(f.gml)"
    geom_expr = (
        "ST_SetSRID(ST_GeomFromGeoJSON(s.geojson), 25833)" if land in ("BE", "SN")
        else f"(SELECT ST_Transform(ST_SetSRID({lesen}, {QUELL_SRID.get(land, 25833)}), 25833) "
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
        cur.execute("SELECT count(*) FROM neu")
        # Einzelne Zonen ohne Fläche kommen vor (Hamburg 2026: 6 von 267.191, nur ein Punkt) und werden übersprungen
        if ohne_geom > cur.fetchone()[0] / 1000 and not erzwingen:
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

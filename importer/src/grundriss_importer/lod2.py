"""3D-Gebäudemodelle LoD2 (CityGML, AdV-Profil) je Land, mit Historie.

Berlin:      925 Kacheln 1 × 1 km aus dem Atom-Feed https://gdi.berlin.de/data/a_lod2/atom/, dl-de/zero-2.0
Brandenburg: rund 19.300 Kacheln aus https://data.geobasis-bb.de/geobasis/daten/3d_gebaeude/lod2_gml/,
             dl-de/by-2.0, Quellenvermerk GeoBasis-DE/LGB

Rohdaten: ein Spiegel je Land unter raw/<Land>/lod2/kacheln/ mit index.json (Stand und Größe je Kachel).
Geänderte Kacheln werden neu geladen, die alte Fassung wandert nach raw/<Land>/lod2/alt/<Stand>/.
So bleibt jede gelesene Fassung erhalten, ohne bei jeder Aktualisierung alles neu zu laden.

Je Gebäude (bldg:Building samt BuildingParts) eine Zeile: Grundriss aus den GroundSurfaces (2D),
Funktion, Dachform, Höhen. Abgleich über den Hash wie bei den Flurstücken.
"""

from __future__ import annotations

import gzip
import hashlib
import html
import json
import os
import re
import shutil
import time
import xml.etree.ElementTree as ET
import urllib.parse
import zipfile
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
import psycopg

from . import bw_opendata
from .db import partition
from .wfs import USER_AGENT, WfsQuelle, anzahl_treffer

QUELLE = "lod2"
BE_ATOM = "https://gdi.berlin.de/data/a_lod2/atom/0.atom"
BB_LISTE = "https://data.geobasis-bb.de/geobasis/daten/3d_gebaeude/lod2_gml/"
# Hessen: Downloadcenter „Geodaten online“ der HVBG, je Kreis ein Paket (ZIP in ZIP, darin eine große GML, UTM32)
HE_REST = "https://gds.hessen.de/INTERSHOP/rest/WFS/HLBG-Geodaten-Site/-/downloadcenter?path="
HE_PFAD = "3D-Daten/3D-Gebäudemodelle/3D-Gebäudemodelle LoD2"
# Hamburg: ein Gesamtpaket (ZIP mit rund 800 GML-Kacheln 1 × 1 km, UTM32) im Transparenzportal, neueste Fassung per CKAN-API
# Bremen: je Stadt ein Paket mit allen Kacheln
HB_BASIS = "https://gdi2.geo.bremen.de/inspire/download/LoD/data/"
HB_PAKETE = ("LOD2_CITYGML_HB.zip", "LOD2_CITYGML_BHV.zip")
# Schleswig-Holstein: GeoJSON-Liste „Massendownload“ des LVermGeo, rund 13.800 GML-Kacheln 1 × 1 km (CityGML 1.0, UTM32),
# CC BY 4.0. Gespeichert gzip-komprimiert wie NW.
SH_LISTE = "https://geodaten.schleswig-holstein.de/gaialight-sh/_apps/dladownload/single.php?file=LOD2_SH_Massendownload.geojson&id=4"
# Baden-Württemberg: rund 9.400 ZIPs je Kachel 2 × 2 km (UTM32, zusammen etwa 18 GB) im Open GeoData Portal
BW_LOD2 = re.compile(r'"(/data/lod2/(LoD2_32_\d+_\d+_2_bw)\.zip)"')
# Saarland: INSPIRE-WFS mit allen Gebäuden (bu-core3d wie Sachsen-Anhalt, ohne Dachform), dl-de/by-2.0. Geladen wird
# seitenweise, jede Seite gilt als Kachel. Der Dienst braucht rund 50 ms je Gebäude, größere Seiten sind nicht schneller.
# Nur in EPSG:5555 (UTM32 mit Höhe) kommen Rechtswert, Hochwert und Höhe in Metern.
SL_WFS = "https://geoportal.saarland.de/gdi-sl/inspirewfs_Gebaeude_3D_LoD2"
SL_SEITE = 500
SL_NEU_NACH_TAGEN = 30  # der Dienst nennt keinen Datenstand: so lange gilt ein Abruf mit gleicher Gesamtzahl als aktuell
HH_CKAN = "https://suche.transparenz.hamburg.de/api/3/action/package_search"
# Nordrhein-Westfalen: rund 35.000 GML-Kacheln (zusammen etwa 220 GB unkomprimiert) bei OpenGeodata.NRW,
# dl-de/zero-2.0. Gespeichert wird jede Kachel gzip-komprimiert (etwa ein Zehntel).
NW_BASIS = "https://www.opengeodata.nrw.de/produkte/geobasis/3dg/lod2_gml/lod2_gml/"
# Niedersachsen: GML-Kacheln 1 × 1 km im Objektspeicher des LGLN (STAC-Katalog lod.stac.lgln.niedersachsen.de),
# CC BY 4.0. Die Liste mit Datum und Größe kommt direkt aus dem Bucket-Listing. Ablage wie NW gzip-komprimiert.
NI_BUCKET = "https://lod2.s3.eu-de.cloud-object-storage.appdomain.cloud/"
# Sachsen: öffentliche Nextcloud-Freigabe des GeoSN (Batch-Download auf geodaten.sachsen.de), rund 4.900 ZIPs
# je Kachel 2 × 2 km, CityGML 1.0, UTM33. Die Liste mit Datum und Größe liefert ein WebDAV-PROPFIND.
SN_DAV = "https://geocloud.landesvermessung.sachsen.de/public.php/dav/files/AyJqXpJAZJXomCb/"
# Sachsen-Anhalt: ATOM-Feed des LVermGeo, je Gemeinde ein ZIP (UTM32), dl-de/by-2.0. Achtung: nicht im
# AdV-CityGML, sondern im INSPIRE-Schema (bu-core3d) mit nur einem Volumenkörper je Gebäude bzw. Gebäudeteil,
# ohne Dachform, Funktion und Höhenangaben: Grundriss, Boden- und Firsthöhe werden aus dem Körper abgeleitet.
ST_BASIS = "https://geodatenportal.sachsen-anhalt.de/arcgisinspire/rest/directories/web/INSPIRE_ALKIS/ALKIS_LOD2_BU/"
GML32 = "{http://www.opengis.net/gml/3.2}"
WFS_MEMBER = "{http://www.opengis.net/wfs/2.0}member"
XLINK = "{http://www.w3.org/1999/xlink}"
BU3D = "{http://inspire.ec.europa.eu/schemas/bu-core3d/4.0}"
BUBASE = "{http://inspire.ec.europa.eu/schemas/bu-base/4.0}"
# Rheinland-Pfalz: Massen-Download des LVermGeo, Metalink-Datei mit allen GML-Kacheln (2 × 2 km, UTM32),
# dl-de/by-2.0. Gespeichert gzip-komprimiert wie NW.
RP_META4 = "https://geobasis-rlp.de/data/geb3dlo/current/meta4/geb3dlo_gml_07.meta4"
# Bayern: Metalink-Datei des LDBV mit rund 18.300 GML-Kacheln (2 × 2 km, CityGML 1.0, UTM32, zusammen 153 GB), CC BY 4.0.
# Sie nennt je Kachel Größe und Prüfsumme, aber kein Datum: eine Kachel mit gleicher Prüfsumme behält ihren Stand.
BY_META4 = "https://geodaten.bayern.de/odd/a/lod2/citygml/meta/metalink/09.meta4"
METALINK = "{urn:ietf:params:xml:ns:metalink}"
# Mecklenburg-Vorpommern: ATOM-Feed des LAIV, rund 6.300 ZIPs (je Kachel 2 × 2 km, CityGML 1.0, UTM33), CC BY 4.0
MV_ATOM = "https://www.geodaten-mv.de/dienste/gebaeude_atom?type=dataset&id=8397b554-5cb9-4274-8be8-c20490d9a6e8"
# Thüringen: rund 4.300 ZIPs je Kachel 2 × 2 km (CityGML 1.0, UTM32) bei opengeodata.thueringen.de, CC BY 4.0.
# Die Übersicht der Downloadseite nennt die Kacheln (höchstens 200 je Anfrage), ihr Datum ist aber veraltet:
# Stand und Größe kommen deshalb aus den Kopfzeilen der Dateien selbst.
TH_UEBERSICHT = "https://opengeodata.thueringen.de/gaialight-th/_apps/dladownload/_ajax/overview.php"
TH_BASIS = "https://opengeodata.thueringen.de/3dgebaeude/LoD2/"
SRID = {"BY": 25832, "HB": 25832, "BW": 25832, "SH": 25832, "SL": 25832, "TH": 25832, "BE": 25833, "BB": 25833, "HE": 25832, "HH": 25832, "NW": 25832, "NI": 25832, "MV": 25833, "SN": 25833, "RP": 25832, "ST": 25832}
QUELLENANGABE = {
    "BY": "Datenquelle: Bayerische Vermessungsverwaltung – www.geodaten.bayern.de, CC BY 4.0, 3D-Gebäudemodell LoD2, Daten bearbeitet",
    "BW": "Datenquelle: LGL, www.lgl-bw.de, dl-de/by-2-0, 3D-Gebäudemodell LoD2",
    "SH": "© GeoBasis-DE/LVermGeo SH/CC BY 4.0, 3D-Gebäudemodell LoD2",
    "SL": f"© GeoBasis DE/LVGL-SL ({date.today().year}), dl-de/by-2-0, www.lvgl.saarland.de, 3D-Gebäudemodell LoD2 (INSPIRE, ohne Gebäudefunktion und Dachform: GRZ zählt alle Gebäude als Hauptanlagen)",
    "TH": "© GDI-Th, Landesamt für Bodenmanagement und Geoinformation Thüringen, 3D-Gebäudemodell LoD2, CC BY 4.0",
    "BE": "Geoportal Berlin / 3D-Gebäudemodelle LoD2, dl-de/zero-2.0",
    "BB": "GeoBasis-DE/LGB, dl-de/by-2.0 (www.govdata.de/dl-de/by-2-0)",
    "HB": "Landesamt GeoInformation Bremen, 3D-Gebäudemodell LoD2, CC BY 4.0",
    "HH": "Freie und Hansestadt Hamburg, Landesbetrieb Geoinformation und Vermessung (LGV), 3D-Gebäudemodell LoD2-DE, dl-de/by-2.0",
    "ST": "© GeoBasis-DE / LVermGeo ST, 3D-Gebäudemodell LoD2 (INSPIRE, ohne Gebäudefunktion und Dachform: GRZ zählt alle Gebäude als Hauptanlagen), dl-de/by-2.0",
    "RP": "©GeoBasis-DE / LVermGeoRP (2026), 3D-Gebäudemodell LoD2, dl-de/by-2.0",
    "SN": "GeoSN (Landesamt für Geobasisinformation Sachsen), 3D-Stadtmodell LoD2, dl-de/by-2.0",
    "MV": "© GeoBasis-DE/M-V (2026), 3D-Gebäudedaten LoD2, CC BY 4.0",
    "NI": "Landesamt für Geoinformation und Landesvermessung Niedersachsen (LGLN), 3D-Gebäudemodell LoD2, CC BY 4.0",
    "NW": "Land NRW (2026), Datenlizenz Deutschland - Zero - Version 2.0 (www.govdata.de/dl-de/zero-2-0), 3D-Gebäudemodell LoD2",
    "HE": "Hessische Verwaltung für Bodenmanagement und Geoinformation (HVBG), 3D-Gebäudemodelle LoD2, frei nach § 18 HVGG, Daten bearbeitet",
}

GML = "{http://www.opengis.net/gml}"
BLDG = "{http://www.opengis.net/citygml/building/1.0}"
GEN = "{http://www.opengis.net/citygml/generics/1.0}"
CORE = "{http://www.opengis.net/citygml/1.0}"


@dataclass
class Ergebnis:
    import_lauf: int
    kacheln: int
    anzahl: int
    neu: int
    geaendert: int
    entfallen: int
    unveraendert: int
    ohne_grundriss: int


# --------------------------------------------------------------------------- Download

def kachelliste(client: httpx.Client, land: str) -> dict[str, dict]:
    """Dateiname -> {url, stand, groesse} aller Kacheln des Landes."""
    if land == "BE":
        r = client.get(BE_ATOM)
        r.raise_for_status()
        stand = re.search(r"<updated>(\d{4}-\d\d-\d\d)", r.text).group(1)
        urls = sorted(set(re.findall(r'href="(https://gdi\.berlin\.de/data/a_lod2/atom/LoD2_[\d_]+\.zip)"', r.text)))
        return {u.rsplit("/", 1)[1]: {"url": u, "stand": stand, "groesse": None} for u in urls}
    if land == "SN":
        return _sn_kacheln(client)
    if land == "TH":
        return _th_kacheln(client)
    if land == "ST":
        r = client.get(ST_BASIS + "datasetlod2.xml")
        r.raise_for_status()
        stand = re.search(r"<updated>(\d{4}-\d\d-\d\d)", r.text).group(1)
        namen = sorted(set(html.unescape(n) for n in re.findall(r'href="(Buildings3D_[^"]+\.zip)"', r.text)))
        if not namen:
            raise RuntimeError(f"Keine LoD2-Pakete im Feed {ST_BASIS}datasetlod2.xml (Aufbau geändert?)")
        return {n: {"url": ST_BASIS + urllib.parse.quote(n), "stand": stand, "groesse": None} for n in namen}
    if land == "RP":
        r = client.get(RP_META4)
        r.raise_for_status()
        ns = "{urn:ietf:params:xml:ns:metalink}"
        wurzel = ET.fromstring(r.content)
        stand = (wurzel.findtext(ns + "published") or date.today().isoformat())[:10]
        return {f.get("name") + ".gz": {"url": f.findtext(ns + "url"), "stand": stand, "groesse": int(f.findtext(ns + "size"))}
                for f in wurzel.iter(ns + "file") if f.get("name", "").endswith(".gml")}
    if land == "BY":
        r = client.get(BY_META4)
        r.raise_for_status()
        return by_kacheln(r.content)
    if land == "MV":
        r = client.get(MV_ATOM)
        r.raise_for_status()
        stand = re.search(r"<updated>(\d{4}-\d\d-\d\d)", r.text).group(1)
        urls = sorted(set(u.replace("&amp;", "&") for u in re.findall(r'href="(https://www\.geodaten-mv\.de/dienste/gebaeude_download\?[^"]+\.zip)"', r.text)))
        if not urls:
            raise RuntimeError(f"Keine LoD2-Kacheln im Feed {MV_ATOM} (Aufbau geändert?)")
        return {u.rsplit("file=", 1)[1]: {"url": u, "stand": stand, "groesse": None} for u in urls}
    if land == "HE":
        return _he_pakete(client)
    if land == "HH":
        return _hh_paket(client)
    if land == "HB":
        return _hb_pakete(client)
    if land == "BW":
        return {k + ".zip": {**p, "groesse": None} for k, p in bw_opendata.paketliste(client, "2x2Gitter", BW_LOD2).items()}
    if land == "SH":
        r = client.get(SH_LISTE)
        r.raise_for_status()
        links = [f["properties"] for f in r.json()["features"]]
        if not links:
            raise RuntimeError("Keine LoD2-Kacheln in der Liste des Massendownloads (Aufbau geändert?)")
        return {re.search(r"file=(\w+)\.xml", p["data_link"]).group(1) + ".gml.gz":
                {"url": p["data_link"], "stand": p["datum"], "groesse": None} for p in links}
    if land == "SL":
        return _sl_seiten(client)
    if land == "NW":
        r = client.get(NW_BASIS + "index.json")
        r.raise_for_status()
        return {f["name"] + ".gz": {"url": NW_BASIS + f["name"], "stand": f["timestamp"][:10], "groesse": int(f["size"])}
                for ds in r.json()["datasets"] for f in ds["files"] if f["name"].endswith(".gml")}
    if land == "NI":
        return _ni_kacheln(client)
    r = client.get(BB_LISTE)
    r.raise_for_status()
    kacheln = {}
    for name, datum, groesse in re.findall(
        r'href="(lod2_[\d-]+\.zip)".*?(\d{4}-\d\d-\d\d) [\d:]+\s*</td>\s*<td[^>]*>\s*([\d.]+[KMG]?)', r.text, re.S
    ):
        kacheln[name] = {"url": BB_LISTE + name, "stand": datum, "groesse": groesse}
    if not kacheln:
        raise RuntimeError(f"Keine Kacheln unter {BB_LISTE} gefunden (Seitenaufbau geändert?)")
    return kacheln


def _sl_seiten(client: httpx.Client) -> dict[str, dict]:
    """Seiten mit Gebäuden (seite_…) und mit Gebäudeteilen (teile_…). Gebäude aus mehreren Teilen haben im Dienst
    keine eigene Geometrie, sie verweisen nur auf ihre Teile."""
    heute = date.today().isoformat()
    seiten = {}
    for praefix, typ in (("seite", "bu-core3d:Building"), ("teile", "bu-core3d:BuildingPart")):
        gesamt = anzahl_treffer(client, WfsQuelle(url=SL_WFS, typename=typ, sort_by=None))
        for nr in range(-(-gesamt // SL_SEITE)):
            seiten[f"{praefix}_{nr:05d}.gml.gz"] = {
                "url": f"{SL_WFS}?SERVICE=WFS&VERSION=2.0.0&REQUEST=GetFeature&TYPENAMES={typ}"
                       f"&SRSNAME=urn:ogc:def:crs:EPSG::5555&COUNT={SL_SEITE}&STARTINDEX={nr * SL_SEITE}",
                "stand": heute, "groesse": gesamt, "objekte": min(SL_SEITE, gesamt - nr * SL_SEITE)}
    return seiten


def sl_stand_uebernehmen(alle: dict[str, dict], index: dict[str, dict]) -> None:
    """Seiten eines jungen Abrufs mit gleicher Gesamtzahl behalten ihren Stand, gelten also als aktuell."""
    grenze = (date.today() - timedelta(days=SL_NEU_NACH_TAGEN)).isoformat()
    for name, k in alle.items():
        alt = index.get(name)
        if alt and alt["groesse"] == k["groesse"] and alt["stand"] > grenze:
            k["stand"] = alt["stand"]


def by_kacheln(metalink: bytes) -> dict[str, dict]:
    wurzel = ET.fromstring(metalink)
    stand = wurzel.findtext(METALINK + "published")[:10]
    # je Kachel sind zwei Server genannt: abwechselnd nutzen
    kacheln = {f.get("name") + ".gz": {"url": [u.text for u in f.iter(METALINK + "url")][i % 2], "stand": stand, "groesse": int(f.findtext(METALINK + "size")),
                                       "sha256": f.findtext(METALINK + "hash")}
               for i, f in enumerate(wurzel.iter(METALINK + "file")) if f.get("name", "").endswith(".gml")}
    if not kacheln:
        raise RuntimeError(f"Keine LoD2-Kacheln in {BY_META4} (Aufbau geändert?)")
    return kacheln


def by_stand_uebernehmen(alle: dict[str, dict], index: dict[str, dict]) -> None:
    """Das Datum gilt für die ganze Liste; unveränderte Kacheln (gleiche Prüfsumme) behalten ihren bisherigen Stand."""
    for name, k in alle.items():
        alt = index.get(name)
        if alt and alt.get("sha256") == k["sha256"]:
            k["stand"] = alt["stand"]


STAND_UEBERNEHMEN = {"SL": sl_stand_uebernehmen, "BY": by_stand_uebernehmen}


def _sn_kacheln(client: httpx.Client) -> dict[str, dict]:
    r = client.request("PROPFIND", SN_DAV, headers={"Depth": "1", "X-Requested-With": "XMLHttpRequest"})
    r.raise_for_status()
    d = "{DAV:}"
    kacheln = {}
    for x in ET.fromstring(r.content).iter(d + "response"):
        name = x.findtext(d + "href").rsplit("/", 1)[1]
        if name.startswith("lod2_") and name.endswith("_citygml.zip"):
            stand = datetime.strptime(x.findtext(f".//{d}getlastmodified"), "%a, %d %b %Y %H:%M:%S %Z").date().isoformat()
            kacheln[name] = {"url": SN_DAV + name, "stand": stand, "groesse": int(x.findtext(f".//{d}getcontentlength"))}
    if not kacheln:
        raise RuntimeError(f"Keine LoD2-Kacheln unter {SN_DAV} gefunden (Freigabe geändert?)")
    return kacheln


def _th_kacheln(client: httpx.Client) -> dict[str, dict]:
    """Kachelnamen aus der Übersicht (Fenster 20 × 20 km), Stand und Größe je Datei per HEAD."""
    def holen(methode: str, url: str, **kw) -> httpx.Response:
        for versuch in range(1, 5):
            try:
                r = client.request(methode, url, **kw)
                if r.status_code == 404:
                    return r
                r.raise_for_status()
                return r
            except httpx.HTTPError:
                if versuch == 4:
                    raise
                time.sleep(2 ** versuch)
        raise AssertionError("unerreichbar")

    def fenster(ecke: tuple[int, int]) -> set[str]:
        x, y = ecke
        params = [("crs", "EPSG:25832"), ("type[]", "geb3d")] + [("bbox[]", v) for v in (x, y, x + 20000, y + 20000)]
        d = holen("GET", TH_UEBERSICHT, params=params).json()
        if not d.get("success"):
            raise RuntimeError(f"Kachelübersicht Thüringen: {d.get('message')}")
        return {f["properties"]["title"] for f in (d["result"] or {}).get("features") or []}

    def kopf(titel: str) -> tuple[str, dict] | None:
        m = re.fullmatch(r"(\d\d)(\d{3})_(\d{4})_2x2km", titel)
        if not m:
            raise RuntimeError(f"Unbekannter Kachelname {titel!r} (Aufbau geändert?)")
        name = "LoD2_{}_{}_{}_2_TH.zip".format(*m.groups())
        r = holen("HEAD", TH_BASIS + name)
        if r.status_code == 404:
            return None  # Kachel ohne Gebäude
        stand = datetime.strptime(r.headers["last-modified"], "%a, %d %b %Y %H:%M:%S %Z").date().isoformat()
        return name, {"url": TH_BASIS + name, "stand": stand, "groesse": int(r.headers["content-length"])}

    ecken = [(x, y) for x in range(550000, 780000, 20000) for y in range(5540000, 5740000, 20000)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        titel = sorted(set().union(*pool.map(fenster, ecken)))
        kacheln = dict(k for k in pool.map(kopf, titel) if k)
    if not kacheln:
        raise RuntimeError(f"Keine LoD2-Kacheln unter {TH_UEBERSICHT} gefunden (Aufbau geändert?)")
    return kacheln


def _ni_kacheln(client: httpx.Client) -> dict[str, dict]:
    """Alle GML-Kacheln aus dem S3-Listing (je Seite bis 1000 Einträge)."""
    kacheln, token = {}, None
    ns = "{http://s3.amazonaws.com/doc/2006-03-01/}"
    while True:
        params = {"list-type": "2", "prefix": "LoD2_", "max-keys": "1000"}
        if token:
            params["continuation-token"] = token
        r = client.get(NI_BUCKET, params=params)
        r.raise_for_status()
        wurzel = ET.fromstring(r.content)
        for c in wurzel.iter(ns + "Contents"):
            name = c.findtext(ns + "Key")
            if name.endswith(".gml"):
                kacheln[name + ".gz"] = {"url": NI_BUCKET + name, "stand": c.findtext(ns + "LastModified")[:10],
                                        "groesse": int(c.findtext(ns + "Size"))}
        token = wurzel.findtext(ns + "NextContinuationToken")
        if wurzel.findtext(ns + "IsTruncated") != "true" or not token:
            break
    if not kacheln:
        raise RuntimeError(f"Keine LoD2-Kacheln unter {NI_BUCKET} gefunden (Aufbau geändert?)")
    return kacheln


def _hb_pakete(client: httpx.Client) -> dict[str, dict]:
    pakete = {}
    for name in HB_PAKETE:
        r = client.head(HB_BASIS + name)
        r.raise_for_status()
        pakete[name] = {"url": HB_BASIS + name, "groesse": int(r.headers["content-length"]),
                        "stand": parsedate_to_datetime(r.headers["last-modified"]).date().isoformat()}
    return pakete


def _hh_paket(client: httpx.Client) -> dict[str, dict]:
    """Neueste Fassung des Hamburger Gesamtpakets (Stand steht im Dateinamen)."""
    r = client.get(HH_CKAN, params={"q": "3D-Gebäudemodell LoD2-DE Hamburg", "rows": 10})
    r.raise_for_status()
    kandidaten = []
    for p in r.json()["result"]["results"]:
        for res in p["resources"]:
            m = re.search(r"/(LoD2-DE_HH_(\d{4}-\d\d-\d\d)\.zip)$", res.get("url") or "")
            if m:
                url = res["url"].replace("://daten-hamburg.de/", "://www.daten-hamburg.de/")
                kandidaten.append((m.group(2), m.group(1), url, res.get("size")))
    if not kandidaten:
        raise RuntimeError("Kein LoD2-Paket im Transparenzportal Hamburg gefunden (Aufbau geändert?)")
    stand, name, url, groesse = max(kandidaten)
    return {name: {"url": url, "stand": stand, "groesse": groesse}}


def _he_pakete(client: httpx.Client) -> dict[str, dict]:
    """Je Kreis ein Paket; die REST-Schnittstelle des Downloadcenters liefert Navigation und Pakete als JSON."""
    pakete = {}

    def gehe(pfad: str) -> None:
        r = client.get(HE_REST + urllib.parse.quote_plus(pfad))
        r.raise_for_status()
        d = r.json()
        for p in d["searchresult"]["packages"]:
            name = re.sub(r"[^\w-]+", "_", pfad.rsplit("/", 1)[1]).strip("_") + ".zip"
            tag, monat, jahr = p["creationDate"].split(".")
            pakete[name] = {"url": "https://gds.hessen.de" + urllib.parse.quote(p["downloadLink"]["uri"]),
                            "stand": f"{jahr}-{monat}-{tag}", "groesse": p["fileSize"]}
        for n in d.get("navigation", []):
            gehe(pfad + "/" + n["name"])

    gehe(HE_PFAD)
    if not pakete:
        raise RuntimeError("Keine LoD2-Pakete im Downloadcenter Hessen gefunden (Aufbau geändert?)")
    return pakete


def _laden(client: httpx.Client, url: str, ziel: Path, objekte: int | None = None, sha256: str | None = None) -> None:
    for versuch in range(1, 6):
        try:
            tmp = ziel.with_suffix(".tmp")
            # einzelne GML-Kacheln (NW) komprimiert ablegen, ZIP-Pakete so wie geliefert
            gml = ziel.name.endswith(".gml.gz")
            with client.stream("GET", url) as r, (gzip.open(tmp, "wb", compresslevel=6) if gml else tmp.open("wb")) as f:
                r.raise_for_status()
                anfang, summe = True, hashlib.sha256()
                for block in r.iter_bytes(1 << 20):
                    if anfang and gml and b"CityModel" not in block[:5000] and b"FeatureCollection" not in block[:5000]:
                        raise httpx.HTTPError(f"keine Gebäudedaten: {block[:100]!r}")  # Fehlerseite mit Status 200
                    anfang = False
                    summe.update(block)
                    f.write(block)
            if sha256 and summe.hexdigest() != sha256:
                raise httpx.HTTPError("Prüfsumme stimmt nicht")
            if not gml:
                zipfile.ZipFile(tmp).testzip()
            if objekte is not None:  # WFS-Seite: ein Fehlerbericht kommt auch mit Status 200
                n = len(re.findall(rb"<wfs:member[\s>]", gzip.decompress(tmp.read_bytes())))
                if n != objekte:
                    raise httpx.HTTPError(f"{n} statt {objekte} Gebäude erhalten")
            tmp.rename(ziel)
            return
        except (httpx.HTTPError, zipfile.BadZipFile) as fehler:
            if versuch == 5:
                raise
            time.sleep(2 ** versuch)
            print(f"  {ziel.name}: {fehler}, neuer Versuch", flush=True)


def _index_schreiben(datei: Path, index: dict) -> None:
    tmp = datei.with_suffix(".tmp")
    tmp.write_text(json.dumps(index, indent=1))
    tmp.replace(datei)


def herunterladen(basis: Path, land: str, limit: int | None = None) -> tuple[Path, dict]:
    spiegel = basis / "kacheln"
    spiegel.mkdir(parents=True, exist_ok=True)
    index_datei = basis / "index.json"
    index = json.loads(index_datei.read_text()) if index_datei.exists() else {}
    with httpx.Client(timeout=300, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        alle = kachelliste(client, land)
        if land in STAND_UEBERNEHMEN:
            STAND_UEBERNEHMEN[land](alle, index)
        auswahl = dict(sorted(alle.items())[:limit]) if limit else alle
        zu_laden = []
        for name, k in auswahl.items():
            datei = spiegel / name
            alt = index.get(name)
            if datei.exists() and alt and (alt["stand"], alt["groesse"]) == (k["stand"], k["groesse"]):
                continue
            if datei.exists() and alt:
                archiv = basis / "alt" / alt["stand"]
                archiv.mkdir(parents=True, exist_ok=True)
                shutil.move(datei, archiv / name)
            zu_laden.append((name, k))
        print(f"LoD2 {land}: {len(auswahl)} Kacheln, {len(zu_laden)} neu oder geändert -> {spiegel}", flush=True)

        def eine(paar: tuple[str, dict]) -> str:
            name, k = paar
            _laden(client, k["url"], spiegel / name, k.get("objekte"), k.get("sha256"))
            return name

        # viele kleine Kacheln (NW, NI): mehr parallele Abrufe, sonst bremst die Latenz je Datei
        with ThreadPoolExecutor(max_workers=2 if land == "HE" else 16 if land in ("NW", "NI", "RP") else 8 if land == "SH" else 12 if land == "BY" else bw_opendata.GLEICHZEITIG if land == "BW" else 4 if land == "SL" else 6) as pool:
            try:
                for i, name in enumerate(pool.map(eine, zu_laden), 1):
                    index[name] = auswahl[name]
                    if i % 200 == 0 or i == len(zu_laden) or land == "HE":
                        _index_schreiben(index_datei, index)
                        print(f"  {i}/{len(zu_laden)} Kacheln geladen", flush=True)
            except BaseException:
                # angehalten oder Fehler: wartende Abrufe verwerfen, Erreichtes merken
                pool.shutdown(wait=False, cancel_futures=True)
                _index_schreiben(index_datei, index)
                raise
    _index_schreiben(index_datei, index)
    meta = {
        "url": {"BE": BE_ATOM, "BB": BB_LISTE, "HE": HE_REST + HE_PFAD, "HB": HB_BASIS, "HH": HH_CKAN, "NW": NW_BASIS, "NI": NI_BUCKET, "MV": MV_ATOM, "SN": SN_DAV, "RP": RP_META4, "BY": BY_META4, "BW": bw_opendata.BASIS_URL + "/data/lod2/", "SH": SH_LISTE, "SL": SL_WFS, "ST": ST_BASIS, "TH": TH_BASIS}[land],
        "kacheln": sorted(auswahl),
        "stand": max(k["stand"] for k in auswahl.values()),
        "vollstaendig": not limit,
        "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (basis / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return spiegel, meta


# --------------------------------------------------------------------------- Lesen

def _ringe(polygon: ET.Element) -> tuple[list[list[tuple[float, float, float]]], float]:
    """Ringe eines gml:Polygon (erster = außen) als Punktlisten mit z, dazu die 2D-Fläche."""
    ringe = []
    for ring in polygon.iter(GML + "LinearRing"):
        pl = ring.find(GML + "posList")
        if pl is not None and pl.text:
            dim = int(pl.get("srsDimension", "3"))
            w = [float(x) for x in pl.text.split()]
            pts = [tuple(w[i:i + 3]) if dim == 3 else (w[i], w[i + 1], 0.0) for i in range(0, len(w), dim)]
        else:
            pts = []
            for pos in ring.findall(GML + "pos"):
                w = [float(x) for x in pos.text.split()]
                pts.append((w[0], w[1], w[2] if len(w) > 2 else 0.0))
        if len(pts) >= 4:
            ringe.append(pts)
    flaeche = 0.0
    for i, r in enumerate(ringe):
        a = abs(sum(r[j][0] * r[j + 1][1] - r[j + 1][0] * r[j][1] for j in range(len(r) - 1))) / 2
        flaeche += a if i == 0 else -a
    return ringe, flaeche


def _flaechen(el: ET.Element, art: str) -> list[ET.Element]:
    """Alle Polygone der Begrenzungsflächen einer Art (GroundSurface, RoofSurface), nur direkt am Element."""
    polys = []
    for b in el.findall(BLDG + "boundedBy"):
        for s in b.findall(BLDG + art):
            polys.extend(s.iter(GML + "Polygon"))
    return polys


def _huelle(punkte: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """Konvexe Hülle (2D) als geschlossener Ring, für Gebäude, die nur Wände haben."""
    p = sorted({(round(x, 3), round(y, 3)) for x, y, _ in punkte})
    if len(p) < 3:
        return []

    def kreuz(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    unten, oben = [], []
    for q in p:
        while len(unten) >= 2 and kreuz(unten[-2], unten[-1], q) <= 0:
            unten.pop()
        unten.append(q)
    for q in reversed(p):
        while len(oben) >= 2 and kreuz(oben[-2], oben[-1], q) <= 0:
            oben.pop()
        oben.append(q)
    ring = unten[:-1] + oben[:-1]
    return [(x, y, 0.0) for x, y in ring + ring[:1]] if len(ring) >= 3 else []


def _teil_lesen(el: ET.Element) -> dict:
    def text(tag):
        e = el.find(BLDG + tag)
        return e.text.strip() if e is not None and e.text else None

    boden = _flaechen(el, "GroundSurface")
    dach = _flaechen(el, "RoofSurface")
    grund = boden or dach
    polygone, flaeche, z_boden = [], 0.0, []
    for p in grund:
        ringe, a = _ringe(p)
        if ringe:
            polygone.append(ringe)
            flaeche += a
            if boden:
                z_boden.extend(pt[2] for r in ringe for pt in r)
    aus_waenden = aus_lod1 = False
    if not polygone:
        # Gebäude nur als LoD1-Klötzchen (in Brandenburg rund 2 %): Grundriss = Bodenfläche des Körpers
        solid = [p for s in el.findall(BLDG + "lod1Solid") for p in s.iter(GML + "Polygon")]
        if solid:
            flaechen_z = [(_ringe(p), p) for p in solid]
            z_min = min((pt[2] for (ringe, _), _ in flaechen_z for r in ringe for pt in r), default=None)
            for (ringe, a), _ in flaechen_z:
                if ringe and all(abs(pt[2] - z_min) < 0.01 for r in ringe for pt in r):
                    polygone.append(ringe)
                    flaeche += a
            if polygone:
                z_boden = [z_min]
                aus_lod1 = True
    if not polygone:
        # Einige Gebäude haben nur Wandflächen: Grundriss als konvexe Hülle der Wände (Näherung)
        wandpunkte = [pt for p in _flaechen(el, "WallSurface") for r in _ringe(p)[0] for pt in r]
        ring = _huelle(wandpunkte)
        if ring:
            polygone = [[ring]]
            flaeche = abs(sum(ring[j][0] * ring[j + 1][1] - ring[j + 1][0] * ring[j][1] for j in range(len(ring) - 1))) / 2
            z_boden = [pt[2] for pt in wandpunkte]
            aus_waenden = True
    z_dach = [pt[2] for p in dach for r in _ringe(p)[0] for pt in r]
    hoehe = text("measuredHeight")
    return {
        "id": el.get(GML + "id"),
        "funktion": text("function"),
        "dachform": text("roofType"),
        "hoehe": float(hoehe) if hoehe else None,
        "flaeche": round(flaeche, 2),
        "boden_nhn": round(min(z_boden), 2) if z_boden else None,
        "first_nhn": round(max(z_dach), 2) if z_dach else None,
        "grundriss_aus_dach": bool(polygone) and not boden and not aus_waenden,
        "grundriss_aus_waenden": aus_waenden,
        "_lod1": aus_lod1,
        "_polygone": polygone,
    }


def _wkt(polygone: list) -> str:
    teile = []
    for ringe in polygone:
        teile.append("(" + ",".join("(" + ",".join(f"{x:.3f} {y:.3f}" for x, y, _ in r) + ")" for r in ringe) + ")")
    return "MULTIPOLYGON(" + ",".join(teile) + ")"


def _aufgaben(datei: str) -> list[str]:
    """Ein Paket mit vielen GML-Kacheln (Hamburg) wird je Kachel verteilt: „pfad::name“."""
    if not datei.endswith(".zip"):
        return [datei]
    with zipfile.ZipFile(datei) as z:
        gml = [n for n in z.namelist() if n.endswith((".gml", ".xml"))]
        if len(gml) > 1 and not any(n.lower().endswith(".zip") for n in z.namelist()):
            return [f"{datei}::{n}" for n in gml]
    return [datei]


def gebaeude_lesen(zip_pfad: str) -> list[tuple[str, str, str, str | None]]:
    """(gebaeude_id, kachel, attribute-JSON, WKT) aller Gebäude einer Kachel.

    Hessen liefert je Kreis ein Paket mit einem ZIP je Gemeinde bzw. Stadtteil darin: dann ist jedes innere
    ZIP eine eigene Kachel."""
    zeilen: list = []

    def lesen(z: zipfile.ZipFile, kachel: str) -> None:
        for n in z.namelist():
            if n.lower().endswith(".zip"):
                with z.open(n) as innen:
                    lesen(zipfile.ZipFile(innen), Path(n).stem)
            elif n.endswith((".gml", ".xml")):
                with z.open(n) as f:
                    for _, el in ET.iterparse(f):
                        if el.tag != CORE + "cityObjectMember":
                            continue
                        b = el.find(BLDG + "Building")
                        if b is not None:
                            zeilen.append(_gebaeude(b, kachel))
                        el.clear()

    if Path(zip_pfad).name.startswith("Buildings3D_"):
        with zipfile.ZipFile(zip_pfad) as z:
            for n in z.namelist():
                if n.endswith(".gml"):
                    with z.open(n) as f:
                        for _, el in ET.iterparse(f):
                            if el.tag == GML32 + "featureMember":
                                b = el.find(BU3D + "Building")
                                if b is not None:
                                    zeilen.append(_inspire_gebaeude(b, Path(zip_pfad).stem))
                                el.clear()
        return zeilen
    if zip_pfad.endswith(".gml.gz"):
        with gzip.open(zip_pfad) as f:
            for _, el in ET.iterparse(f):
                if el.tag == CORE + "cityObjectMember":
                    b = el.find(BLDG + "Building")
                    if b is not None:
                        zeilen.append(_gebaeude(b, Path(zip_pfad).name[:-7]))
                    el.clear()
                elif el.tag == WFS_MEMBER:  # Saarland
                    b = el.find(BU3D + "Building")
                    if b is not None:
                        zeilen.append(_inspire_gebaeude(b, Path(zip_pfad).name[:-7]))
                    teil = el.find(BU3D + "BuildingPart")
                    if teil is not None:
                        t = _inspire_teil(teil)
                        zeilen.append((t["id"], Path(zip_pfad).name[:-7], json.dumps(t), None))
                    el.clear()
        return zeilen
    if "::" in zip_pfad:
        pfad, name = zip_pfad.split("::", 1)
        with zipfile.ZipFile(pfad) as z, z.open(name) as f:
            for _, el in ET.iterparse(f):
                if el.tag == CORE + "cityObjectMember":
                    b = el.find(BLDG + "Building")
                    if b is not None:
                        zeilen.append(_gebaeude(b, Path(name).stem))
                    el.clear()
        return zeilen
    with zipfile.ZipFile(zip_pfad) as z:
        lesen(z, Path(zip_pfad).stem)
    return zeilen


def _inspire_teil(el: ET.Element) -> dict:
    """Ein Gebäude oder Gebäudeteil im INSPIRE-Schema: nur ein Volumenkörper. Grundriss = waagerechte Flächen
    auf der untersten Höhe, sonst konvexe Hülle aller Punkte."""
    ringe_alle = []
    for g in el.findall(BU3D + "geometry3DLoD3") + el.findall(BU3D + "geometry3DLoD2"):
        for ring in g.iter(GML32 + "LinearRing"):
            pl = ring.find(GML32 + "posList")
            if pl is not None and pl.text:
                w = [float(x) for x in pl.text.split()]
                pts = [tuple(w[i:i + 3]) for i in range(0, len(w) - 2, 3)]
                if len(pts) >= 4:
                    ringe_alle.append(pts)
    punkte = [p for r in ringe_alle for p in r]
    if not punkte:
        return {"id": el.get(GML32 + "id"), "funktion": None, "dachform": None, "hoehe": None, "flaeche": 0.0,
                "boden_nhn": None, "first_nhn": None, "grundriss_aus_dach": False, "grundriss_aus_waenden": False,
                "_lod1": False, "_polygone": []}
    z_min, z_max = min(p[2] for p in punkte), max(p[2] for p in punkte)
    polygone, flaeche = [], 0.0
    for r in ringe_alle:
        if all(abs(p[2] - z_min) < 0.05 for p in r):
            a = abs(sum(r[j][0] * r[j + 1][1] - r[j + 1][0] * r[j][1] for j in range(len(r) - 1))) / 2
            if a > 0.01:
                polygone.append([r])
                flaeche += a
    aus_huelle = not polygone
    if aus_huelle:
        ring = _huelle(punkte)
        if ring:
            polygone = [[ring]]
            flaeche = abs(sum(ring[j][0] * ring[j + 1][1] - ring[j + 1][0] * ring[j][1] for j in range(len(ring) - 1))) / 2
    return {
        "id": el.get(GML32 + "id"),
        "funktion": None,
        "dachform": None,
        "hoehe": round(z_max - z_min, 2),
        "flaeche": round(flaeche, 2),
        "boden_nhn": round(z_min, 2),
        "first_nhn": round(z_max, 2),
        "grundriss_aus_dach": False,
        "grundriss_aus_waenden": aus_huelle,
        "_lod1": False,
        "_polygone": polygone,
    }


def _inspire_gebaeude(b: ET.Element, kachel: str) -> tuple[str, str, str, str | None]:
    haupt = _inspire_teil(b)
    teile = [_inspire_teil(p) for c in b.findall(BUBASE + "parts") for p in c.findall(BU3D + "BuildingPart")]
    gid = b.get(GML32 + "id")
    if gid and gid.startswith("DEST_DEST"):
        gid = gid[5:]  # wie in den übrigen Ländern: DEST… statt DEST_DEST…
    if gid and gid.startswith("Building_DESL"):
        gid = gid[9:]
    verweise = [h.rsplit("#", 1)[1] for c in b.findall(BUBASE + "parts") if "#" in (h := c.get(XLINK + "href", ""))]
    if verweise:  # die Teile stehen in anderen Dateien: teile_anfuegen setzt das Gebäude beim Laden zusammen
        return gid, kachel, json.dumps({"_haupt": haupt, "_verweise": verweise}), None
    return gid, kachel, *_inspire_zusammenfassen(haupt, teile)


def teile_anfuegen(zeile: tuple, teile: dict[str, dict]) -> tuple[tuple, int]:
    """Setzt ein Gebäude mit Verweisen aus seinen Teilen zusammen. Zweiter Wert: Zahl der fehlenden Teile."""
    attr = json.loads(zeile[2])
    gefunden = [dict(teile[v]) for v in attr["_verweise"] if v in teile]
    return (*zeile[:2], *_inspire_zusammenfassen(attr["_haupt"], gefunden)), len(attr["_verweise"]) - len(gefunden)


def _inspire_zusammenfassen(haupt: dict, teile: list[dict]) -> tuple[str, str | None]:
    alle = [haupt] + teile
    polygone = [p for t in alle for p in t.pop("_polygone")]
    for t in alle:
        t.pop("_lod1")

    def extrem(feld, fn):
        werte = [t[feld] for t in alle if t[feld] is not None]
        return fn(werte) if werte else None

    boden, first = extrem("boden_nhn", min), extrem("first_nhn", max)
    attr = {
        "funktion": None,
        "dachform": None,
        "hoehe": round(first - boden, 2) if boden is not None and first is not None else None,
        "boden_nhn": boden,
        "first_nhn": first,
        "grundriss_aus_dach": False,
        "grundriss_aus_waenden": any(t["grundriss_aus_waenden"] for t in alle),
        "generisch": {},
        "nur_volumenkoerper": True,
        "teile": [{k: v for k, v in t.items() if not k.startswith("grundriss_aus")} for t in teile],
    }
    return json.dumps(attr, ensure_ascii=False, sort_keys=True), (_wkt(polygone) if polygone else None)


def _gebaeude(b: ET.Element, kachel: str) -> tuple[str, str, str, str | None]:
    haupt = _teil_lesen(b)
    teile = [_teil_lesen(p) for c in b.findall(BLDG + "consistsOfBuildingPart") for p in c.findall(BLDG + "BuildingPart")]
    alle = [haupt] + teile
    polygone = [p for t in alle for p in t.pop("_polygone")]
    lod1 = any(t.pop("_lod1") for t in alle)
    groesster = max(alle, key=lambda t: t["flaeche"])
    generisch = {}
    for a in b.findall(GEN + "stringAttribute"):
        v = a.find(GEN + "value")
        generisch[a.get("name")] = v.text if v is not None else None

    def extrem(feld, fn):
        werte = [t[feld] for t in alle if t[feld] is not None]
        return fn(werte) if werte else None

    attr = {
        "funktion": haupt["funktion"] or next((t["funktion"] for t in teile if t["funktion"]), None),
        "dachform": haupt["dachform"] or groesster["dachform"],
        "hoehe": extrem("hoehe", max),
        "boden_nhn": extrem("boden_nhn", min),
        "first_nhn": extrem("first_nhn", max),
        "grundriss_aus_dach": any(t["grundriss_aus_dach"] for t in alle),
        "grundriss_aus_waenden": any(t["grundriss_aus_waenden"] for t in alle),
        "generisch": generisch,
        "teile": [{k: v for k, v in t.items() if not k.startswith("grundriss_aus")} for t in teile],
    }
    if lod1:
        attr["grundriss_aus_lod1"] = True  # nur wenn zutreffend, damit sich die Hashes der übrigen Gebäude nicht ändern
    return b.get(GML + "id"), kachel, json.dumps(attr, ensure_ascii=False, sort_keys=True), (_wkt(polygone) if polygone else None)


# --------------------------------------------------------------------------- Import

def staging_laden(conn: psycopg.Connection, spiegel: Path, kacheln: list[str], arbeiter: int | None = None) -> int:
    dateien = [a for k in kacheln if not k.startswith("teile_") for a in _aufgaben(str(spiegel / k))]
    teil_dateien = [str(spiegel / k) for k in kacheln if k.startswith("teile_")]  # nur Saarland
    n = fehlend = 0
    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.lod2")
        with cur.copy("COPY staging.lod2 (gebaeude_id, kachel, attribute, wkt) FROM STDIN") as cp:
            with ProcessPoolExecutor(max_workers=arbeiter or max(2, (os.cpu_count() or 4) - 2)) as pool:
                teile = {z[0]: json.loads(z[2]) for zeilen in pool.map(gebaeude_lesen, teil_dateien, chunksize=4) for z in zeilen}
                if teil_dateien:
                    print(f"  {len(teile)} Gebäudeteile gelesen", flush=True)
                for i, zeilen in enumerate(pool.map(gebaeude_lesen, dateien, chunksize=1 if arbeiter else 4), 1):
                    for z in zeilen:
                        if z[3] is None and '"_verweise"' in z[2]:
                            z, ohne = teile_anfuegen(z, teile)
                            fehlend += ohne
                        cp.write_row(z)
                    n += len(zeilen)
                    if i % 500 == 0 or arbeiter:
                        print(f"  {i}/{len(dateien)} Kacheln gelesen, {n} Gebäude", flush=True)
    conn.commit()
    print(f"  {n} Gebäude in staging geladen" + (f", {fehlend} Gebäudeteile nicht gefunden" if fehlend else ""), flush=True)
    return n


def abgleichen(conn: psycopg.Connection, land: str, stichtag: date, meta: dict, spiegel: Path,
               erzwingen: bool = False) -> Ergebnis:
    # Aktuelle Statistik, sonst wählt der Planer nach Löschungen eine Schleife über die ganze Tabelle
    conn.autocommit = True
    conn.execute(f"ANALYZE {partition('gebaeude.gebaeude', land)}")
    conn.autocommit = False
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """INSERT INTO meta.import_lauf (quelle, land, stichtag, quelle_url, rohdaten, anzahl_quelle, quellenangabe)
               VALUES (%s, %s, %s, %s, %s, (SELECT count(*) FROM staging.lod2), %s) RETURNING id""",
            (QUELLE, land, stichtag, meta["url"], str(spiegel), QUELLENANGABE[land]),
        )
        lauf = cur.fetchone()[0]
        cur.execute("SELECT max(gueltig_von), count(*) FILTER (WHERE gueltig_bis IS NULL) FROM gebaeude.gebaeude WHERE land = %s",
                    (land,))
        letzter, aktuell = cur.fetchone()
        if letzter and stichtag < letzter:
            raise RuntimeError(f"Stichtag {stichtag} liegt vor dem letzten Import ({letzter})")

        # Gebäude an Kachelgrenzen können in zwei Kacheln stehen: gleiche Fassung -> eine Zeile
        cur.execute(
            """
            CREATE TEMP TABLE neu ON COMMIT DROP AS
            WITH q AS (
                SELECT DISTINCT ON (gebaeude_id) * FROM staging.lod2 WHERE wkt IS NOT NULL ORDER BY gebaeude_id, kachel
            ), t AS (
                SELECT gebaeude_id, kachel, attribute,
                       ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_UnaryUnion(ST_MakeValid(
                           ST_Transform(ST_GeomFromText(wkt, %(srid)s), 25833)))), 3))::geometry(MultiPolygon, 25833) AS geom
                FROM q
            )
            SELECT t.*, gebaeude.hash(t.attribute, t.geom) AS hash FROM t WHERE NOT ST_IsEmpty(t.geom)
            """,
            {"srid": SRID[land]},
        )
        cur.execute("CREATE UNIQUE INDEX ON neu (gebaeude_id)")
        cur.execute("ANALYZE neu")
        cur.execute("SELECT count(*), (SELECT count(*) FROM staging.lod2 WHERE wkt IS NULL) FROM neu")
        anzahl, ohne_grundriss = cur.fetchone()
        if aktuell and meta["vollstaendig"] and anzahl < 0.9 * aktuell and not erzwingen:
            raise RuntimeError(f"Nur {anzahl} Gebäude statt bisher {aktuell}. Mit --erzwingen trotzdem abgleichen.")

        # Schließen: nur Gebäude aus Kacheln dieses Laufs (Teilläufe mit --limit lassen den Rest stehen)
        cur.execute(
            """
            WITH geschlossen AS (
                UPDATE gebaeude.gebaeude g SET gueltig_bis = %(tag)s, import_lauf_bis = %(lauf)s
                WHERE g.land = %(land)s AND g.gueltig_bis IS NULL
                  AND (%(voll)s OR g.kachel = ANY(%(kacheln)s))
                  AND NOT EXISTS (SELECT 1 FROM neu n WHERE n.gebaeude_id = g.gebaeude_id AND n.hash = g.hash)
                RETURNING g.gebaeude_id
            )
            SELECT count(*) FILTER (WHERE n.gebaeude_id IS NULL), count(*) FILTER (WHERE n.gebaeude_id IS NOT NULL)
            FROM geschlossen x LEFT JOIN neu n USING (gebaeude_id)
            """,
            {"tag": stichtag, "lauf": lauf, "land": land, "voll": meta["vollstaendig"],
             "kacheln": [Path(k).stem for k in meta["kacheln"]]},
        )
        entfallen, geaendert = cur.fetchone()
        # Erst die Kennungen sammeln, dann einfügen: ein NOT EXISTS gegen die Tabelle, in die gerade
        # geschrieben wird, liest bei leerer Statistik die wachsende Tabelle für jede Zeile neu.
        cur.execute(
            """CREATE TEMP TABLE einfuegen ON COMMIT DROP AS
               SELECT n.gebaeude_id FROM neu n
               LEFT JOIN gebaeude.gebaeude g ON g.land = %(land)s AND g.gueltig_bis IS NULL AND g.gebaeude_id = n.gebaeude_id
               WHERE g.gebaeude_id IS NULL""",
            {"land": land},
        )
        cur.execute("ANALYZE einfuegen")
        cur.execute(
            """
            INSERT INTO gebaeude.gebaeude (land, gebaeude_id, kachel, funktion, dachform, hoehe, boden_nhn, first_nhn,
                                           grundflaeche, teile, attribute, geom, hash, gueltig_von, import_lauf_von)
            SELECT %(land)s, n.gebaeude_id, n.kachel, a->>'funktion', a->>'dachform', (a->>'hoehe')::numeric,
                   (a->>'boden_nhn')::numeric, (a->>'first_nhn')::numeric, round(ST_Area(n.geom)::numeric, 2),
                   jsonb_array_length(a->'teile'), n.attribute, n.geom, n.hash, %(tag)s, %(lauf)s
            FROM neu n, LATERAL (SELECT n.attribute AS a) x
            WHERE n.gebaeude_id IN (SELECT gebaeude_id FROM einfuegen)
            """,
            {"tag": stichtag, "lauf": lauf, "land": land},
        )
        eingefuegt = cur.rowcount
        cur.execute(
            """UPDATE meta.import_lauf SET beendet = clock_timestamp(), status = 'ok', anzahl_neu = %s,
                   anzahl_geaendert = %s, anzahl_entfallen = %s, anzahl_unveraendert = %s, bemerkung = %s WHERE id = %s""",
            (eingefuegt - geaendert, geaendert, entfallen, anzahl - eingefuegt,
             f"{len(meta['kacheln'])} Kacheln" + (f"; {ohne_grundriss} Gebäude ohne Grundriss übersprungen" if ohne_grundriss else ""),
             lauf),
        )
    with conn.cursor() as cur:
        cur.execute("TRUNCATE staging.lod2")
    conn.commit()
    conn.autocommit = True
    conn.execute(f"ANALYZE {partition('gebaeude.gebaeude', land)}")
    conn.autocommit = False
    return Ergebnis(lauf, len(meta["kacheln"]), anzahl, eingefuegt - geaendert, geaendert, entfallen,
                    anzahl - eingefuegt, ohne_grundriss)


def importieren(conn: psycopg.Connection, data_dir: Path, land: str, abrufdatum: date,
                limit: int | None = None, nur_download: bool = False, erzwingen: bool = False,
                nur_import: bool = False) -> Ergebnis | None:
    basis = data_dir / "raw" / land / QUELLE
    if nur_import:
        spiegel, meta = basis / "kacheln", json.loads((basis / "meta.json").read_text(encoding="utf-8"))
    else:
        spiegel, meta = herunterladen(basis, land, limit)
    if nur_download:
        return None
    print(f"Lese {len(meta['kacheln'])} Kacheln (Stand bis {meta['stand']})", flush=True)
    # Hessen: wenige, sehr große Pakete (bis ~5 GB GML) -> wenige Prozesse, sonst reicht der Speicher nicht
    staging_laden(conn, spiegel, meta["kacheln"], arbeiter=3 if land == "HE" else None)
    return abgleichen(conn, land, abrufdatum, meta, spiegel, erzwingen)

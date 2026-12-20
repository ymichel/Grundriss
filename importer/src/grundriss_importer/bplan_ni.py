"""Bebauungspläne Niedersachsen: offene Daten einzelner Landkreise, Städte und Gemeinden.

Einen landesweiten Dienst gibt es nicht. Offene Daten geben die Landkreise Nienburg/Weser, Osterholz, Rotenburg (Wümme) und
Stade, die Städte Hildesheim, Langenhagen und Osnabrück sowie rund 40 Städte und Gemeinden über GovConnect ab.
Fällt eine Quelle aus, gilt ihr letzter Abruf weiter (siehe bplan_by). Die GRZ steht nur in den Planurkunden.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import partial
from pathlib import Path

import httpx

from . import bplan_by
from .bplan_by import Plan, Stelle, _datum, _wfs

UEBERSICHT = "https://geoportal.geodaten.niedersachsen.de"
GOVCONNECT = "https://inspire.govconnect.de/ows/services/{}_wfs"
HILDESHEIM = "https://services.gdi.stadt-hildesheim.de/ows/services/org.2.75925358-79cc-4fa7-81de-bc9f0adcda9f_wfs"
NIENBURG = "https://geoportal.lk-ni.de/server/rest/services/opengov/BPlaene_sonstigePlaene/MapServer/{}/query"
OSNABRUECK = "https://geo.osnabrueck.de/arcgis/rest/services/Bebauungsplaene/MapServer/0/query"
OSTERHOLZ = "https://gis.landkreis-osterholz.de/arcgis/rest/services/www/BPlanWWW/MapServer/0/query"
ROTENBURG = "https://gis.lk-row.de/server/services/Geoportal_BPlaene_LKROW_WFS/MapServer/WFSServer"
STADE = "https://services1.arcgis.com/gj4UKoDigJC9AuBF/arcgis/rest/services/Bebauungsplaene/FeatureServer/0/query"
QUELLENANGABE = ("Landkreis Osterholz, Landkreis Stade, Stadt Hildesheim, Stadt Osnabrück, jeweils dl-de/by-2.0; Stadt Langenhagen, CC BY 4.0; "
                 "Landkreis Nienburg/Weser sowie Städte und Gemeinden über GovConnect, dl-de/zero-2.0; Landkreis Rotenburg (Wümme), "
                 "ohne Nutzungsbedingungen; Bebauungspläne, Daten bearbeitet")
GLEICHZEITIG = 6
AUSFAELLE = 5  # so viele Quellen dürfen beim ersten Laden fehlen, ohne dass es scheitert

# XPlanung-Planarten (BP_PlanArt)
XPLAN_ARTEN = {1000: "Bebauungsplan", 10000: "Einfacher Bebauungsplan", 10001: "Qualifizierter Bebauungsplan",
               3000: "Vorhabenbezogener Bebauungsplan", 3100: "Vorhaben- und Erschließungsplan", 4000: "Innenbereichssatzung",
               40000: "Klarstellungssatzung", 40001: "Entwicklungssatzung", 40002: "Ergänzungssatzung", 5000: "Außenbereichssatzung",
               7000: "Örtliche Bauvorschrift"}
# Rotenburg nutzt eine eigene Liste; 1000 ist dort der Regelfall und sagt nichts über die Art
ROTENBURG_ARTEN = {1000: "Bebauungsplan", 2000: "Qualifizierter Bebauungsplan", 3000: "Vorhabenbezogener Bebauungsplan",
                   4000: "Innenbereichssatzung", 6000: "Bebauungsplan der Innenentwicklung", 40002: "Ergänzungssatzung"}
PLU_STAND = {"legalForce": "festgesetzt", "adoption": "im_verfahren", "elaboration": "im_verfahren", "obsolete": "ausser_kraft"}


def _dokument(*werte: object) -> str | None:
    """Erste Adresse einer Datei. Platzhalter wie „Dummy_Ges.pdf“ oder „kein_Dokument.pdf“ zählen nicht."""
    for w in werte:
        t = str(w or "").strip()
        if re.match(r"https?://.+\.(pdf|tiff?|png|jpe?g)$", t, re.I) and not re.search(r"dummy|kein_dokument|nicht_vor|vorlage", t, re.I):
            return t.replace(" ", "%20")
    return None


def _tag(wert: object) -> str | None:
    """Das Datum 30.12.1899 steht für „unbekannt“."""
    t = _datum(wert)
    return t if t and t > "1900-01-01" else None


def _stand(rechtsstand: object, datum: str | None) -> str:
    """XPlanung-Rechtsstand: bis Satzung im Verfahren (mit vergangenem Inkrafttreten in Kraft), 4000/4500 in Kraft, ab 5000 außer Kraft."""
    r = int(rechtsstand or 4000)
    if r >= 5000:
        return "ausser_kraft"
    return "festgesetzt" if r >= 4000 or r == 3000 and datum and datum <= date.today().isoformat() else "im_verfahren"


def _xplan(features: list[dict]) -> Iterator[Plan]:
    # Diepholz liefert fast jeden Plan doppelt, in Stuhr tragen einzelne verschiedene Pläne dieselbe Kennung
    features = list({(f["properties"].get("internalId") or f["id"], f["properties"].get("name"), str(f["geometry"])): f for f in features}.values())
    kennungen = Counter(f["properties"].get("internalId") for f in features)
    for f in features:
        p = f["properties"]
        datum = _tag(p.get("inkrafttretensDatum"))
        belege = p.get("externeReferenz") or []
        belege = [b.get("XP_SpezExterneReferenz") or {} for b in (belege if isinstance(belege, list) else [belege])]
        gemeinde = p.get("gemeinde") or {}
        gemeinde = (gemeinde[0] if isinstance(gemeinde, list) else gemeinde).get("XP_Gemeinde") or {}
        kennung = p.get("internalId") or f["id"]
        yield kennung if kennungen[kennung] < 2 else f"{kennung}:{p.get('name')}", {
            **{k: p.get(k) for k in ("name", "nummer", "beschreibung", "planArt", "verfahren", "rechtsstand", "genehmigungsDatum",
                                     "versionBauNVODatum")},
            "_name": p.get("name") or p.get("nummer") or "ohne Namen", "_gemeinde": _gemeinde(gemeinde.get("gemeindeName")),
            "_art": XPLAN_ARTEN.get(int(p.get("planArt") or 1000), "Sonstiger Plan"), "_datum": datum,
            "_stand": _stand(p.get("rechtsstand"), datum),
            # Im Landkreis Diepholz steht die Planurkunde unter „Beschreibung“
            "_dokument": _dokument(*(b.get("referenzURL") for b in belege if b.get("typ") == "1030"),
                                   *(b.get("referenzURL") for b in belege if b.get("typ") == "1000" and "/BP/Tiff/" in (b.get("referenzURL") or "")))}, f["geometry"]


def _gemeinde(name: object) -> str | None:
    return re.sub(r"^(Stadt|Gemeinde|Flecken) |, Stadt$", "", str(name)) if name else None


def _art(text: str | None) -> str | None:
    """„QualifizierterBPlan“, „vorhabenbezogener Bebauungsplan“ oder „Ergaenzungssatzung“ einheitlich schreiben."""
    t = re.sub(r"BPlan$", " Bebauungsplan", text or "").strip().replace("sSatzung", "ssatzung").replace("gaenz", "gänz").replace("habensb", "habenb")
    return t[:1].upper() + t[1:] or None


def _originaer(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = {k: v for k, v in f["properties"].items() if k not in ("boundedBy", "Sachbearbeiter", "Telefon", "EMail")}
        nummer = p.get("Plannummer") or p.get("Plannnummer")
        name = p.get("name") or " ".join(str(x) for x in (nummer and f"Nr. {nummer}", p.get("Planname"), p.get("Fassung")) if x)
        yield f["id"], {
            **p, "_name": name.strip() or "ohne Namen", "_gemeinde": _gemeinde(p.get("Gemeinde")), "_art": _art(p.get("Planart")) or "Bebauungsplan",
            "_datum": _tag(p.get("Inkraft")), "_stand": "festgesetzt" if re.match("rechts|$", p.get("Stand") or "") else "im_verfahren",
            "_dokument": _dokument(p.get("Urkunde"), p.get("Rasterplan"))}, f["geometry"]


def _plu(features: list[dict], gemeinde: str) -> Iterator[Plan]:
    for f in features:
        p = f["properties"]
        schritt = (p.get("processStepGeneral") or {}).get("href", "").rsplit("/", 1)[-1]
        yield p["inspireId"]["Identifier"]["localId"], {
            "titel": p.get("officialTitle"), "kurztitel": p.get("alternativeTitle"), "rechtsstand": schritt,
            "_name": " ".join((p.get("alternativeTitle") or "").split()) if len(p.get("alternativeTitle") or "") > len(p.get("officialTitle") or "")
            else " ".join((p.get("officialTitle") or "ohne Namen").split()),
            "_art": _art(re.sub(r"^[\d_]+", "", (p.get("planTypeName") or {}).get("href", "").rsplit("/", 1)[-1])),
            "_gemeinde": gemeinde, "_datum": _tag(p.get("validFrom")), "_stand": PLU_STAND.get(schritt, "festgesetzt"), "_dokument": _dokument(*p["_dokumente"])}, f["geometry"]


def _rotenburg(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = {k: v for k, v in f["properties"].items() if "lkrow.lokal" not in str(v)}  # Adressen aus dem Netz des Kreises
        nummer = (p.get("Nummer") or "").replace("_", "/")
        yield p["interne_ID"], {
            **p, "_name": " ".join(x for x in (nummer and f"Nr. {nummer}", p.get("Name")) if x) or "ohne Namen",
            "_gemeinde": p.get("Stadt_Gemeinde"), "_art": ROTENBURG_ARTEN.get(p.get("Planart"), "Bebauungsplan oder Satzung"),
            "_datum": _tag(p.get("Rechts-Datum")), "_stand": "ausser_kraft" if "Aufhebung des B" in (p.get("Kommentar") or "") else "festgesetzt",
            "_dokument": _dokument(p.get("PDF_B-Plan"))}, f["geometry"]


def _stade(features: list[dict]) -> Iterator[Plan]:
    """Ein Plan gilt ab der Veröffentlichung (DAT_ZIEL). Veränderungssperren sind keine Pläne."""
    for f in features:
        p = f["properties"]
        typ = p.get("TYP") or "Bebauungsplan"
        if typ == "Veränderungssperre":
            continue
        art, _, aenderung = typ.partition(" ") if re.match(r"\S+ (\d+\.|Deckblatt)", typ) else (typ, "", "")
        nummer = re.sub(r"^0+(?=\d)", "", p.get("Plannummer") or "").replace("_", "/")
        ausser = typ == "Aufhebungssatzung" or (p.get("BEMERKUNG") or "").strip().lower() == "aufgehoben"
        yield f"{p['NAME2']}:{typ}", {
            **p, "_name": " ".join(x for x in (nummer and f"Nr. {nummer}", p.get("LANGNAME"), aenderung and f"({aenderung.replace('.', '. ')})") if x),
            "_gemeinde": p.get("GEMEINDE_G"), "_art": art.replace("Aussen", "Außen"), "_datum": _tag(p.get("DAT_ZIEL")),
            "_stand": "ausser_kraft" if ausser else "festgesetzt", "_dokument": _dokument(p.get("PDF_PlanZ"))}, f["geometry"]


def _osterholz(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = {k.rsplit(".", 1)[-1]: v for k, v in f["properties"].items()}
        fassung = p.get("FASSUNG") or ""
        yield p["PLANFASSID"], {
            **p, "_name": (p.get("PLANNAME") or p.get("PLAN_NR") or "ohne Namen").strip() + (f" ({fassung})" if fassung not in ("", "Urplan") else ""),
            "_gemeinde": p.get("GEMEINDE"), "_art": "Vorhabenbezogener Bebauungsplan" if p.get("PLANART") == "VB" else "Bebauungsplan",
            "_datum": _tag(p.get("INKRAFT")), "_stand": "im_verfahren" if (p.get("STAND") or "").startswith("In Aufstellung") else
            "ausser_kraft" if fassung == "Aufhebung" else "festgesetzt", "_dokument": _dokument(p.get("URKUNDE"))}, f["geometry"]


def _osnabrueck(features: list[dict]) -> Iterator[Plan]:
    """Nur Plannummern, keine Namen und keine Daten."""
    for f in features:
        p = f["properties"]
        yield p["B_PLAN_NR"], {**{k: v for k, v in p.items() if v != "<Null>"}, "_name": f"Nr. {p['B_PLAN_NR']}", "_gemeinde": "Osnabrück",
                               "_art": "Bebauungsplan", "_stand": "festgesetzt"}, f["geometry"]


def _nienburg(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = f["properties"]
        datum = _tag(p.get("inkrafttretensDatum"))
        yield p.get("ID") or f"{p.get('rs')}:{p.get('nummer')}:{p.get('nummerAenderung')}", {
            **p, "_name": " ".join(x for x in (p.get("nummer") and f"Nr. {p['nummer'].strip()}", (p.get("name") or "").strip()) if x) or "ohne Namen",
            "_art": XPLAN_ARTEN.get(p.get("planArt"), "Sonstiger Plan"), "_datum": datum, "_stand": _stand(p.get("rechtsstand"), datum),
            "_dokument": _dokument(p.get("refRechtsplan"))}, f["geometry"]


# --------------------------------------------------------------------------- Dienste

def _plu_verbinden(features: list[dict]) -> list[dict]:
    """INSPIRE liefert Pläne und Dokumente als getrennte Objekte, die Pläne verweisen auf die Dokumente."""
    links = {f["id"]: ((f["properties"].get("planDocument") or {}).get("DocumentCitation") or {}) for f in features if f["id"].startswith("OfficialDoc")}
    plaene = [f for f in features if f.get("geometry")]
    for f in plaene:
        verweise = f["properties"].get("officialDocument") or []
        belege = [links.get(v.get("href", "").lstrip("#"), {}) for v in (verweise if isinstance(verweise, list) else [verweise])]
        # nur die Planurkunde („Rechtsplan“, „Rechtsverbindlich“), keine Begründungen und Bekanntmachungen
        f["properties"]["_dokumente"] = [b["link"] for b in belege if str(b.get("shortName")).startswith("Rechts") and isinstance(b.get("link"), str)]
    return plaene


GML = "{http://www.opengis.net/gml/3.2}"
OGR = "{http://ogr.maptools.org/}"
XLINK = "{http://www.w3.org/1999/xlink}href"


def _ogr_lesen(inhalt: bytes) -> list[dict]:
    """Celle: Das GeoJSON des Dienstes bricht ab, deshalb GML. Pläne mit gleicher Fläche verweisen auf eine gemeinsame Geometrie."""
    wurzel = ET.fromstring(inhalt)
    nach_id = {e.get(f"{GML}id"): e for e in wurzel.iter() if e.get(f"{GML}id")}

    def ring(e: ET.Element) -> list[list[float]]:
        z = [float(x) for x in e.findtext(f".//{GML}posList").split()]
        return [[lon, lat] for lat, lon in zip(z[::2], z[1::2])]

    features = []
    for f in wurzel.iter(f"{OGR}kdo_planung"):
        geom = f.find(f"{OGR}geometryProperty")
        if geom is None:
            continue
        ziel = nach_id.get((geom.get(XLINK) or "").lstrip("#")) if geom.get(XLINK) else geom
        flaechen = [] if ziel is None else [[ring(r) for art in ("exterior", "interior") for r in p.findall(f"{GML}{art}")] for p in ziel.iter(f"{GML}Polygon")]
        if flaechen:
            features.append({"type": "Feature", "id": f.get(f"{GML}id"), "geometry": {"type": "MultiPolygon", "coordinates": flaechen},
                             "properties": {e.tag.removeprefix(OGR): e.text for e in f if e.tag.startswith(OGR) and e is not geom and e.text}})
    return features


def _govconnect(dienst: str, typ: str, raum: str, lesen, format=None, verbinden=None) -> Stelle:
    """GeoJSON gibt es dort nur in Länge und Breite, je Abruf teils höchstens 1.000 Objekte."""
    params = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": typ, "namespaces": f"xmlns({typ.split(':')[0]},{raum})"}
    if not format:
        params["outputFormat"] = "application/geo+json"
    url = dienst if dienst.startswith("http") else GOVCONNECT.format(dienst)
    return Stelle(url, params, 4326, lesen, format=format, verbinden=verbinden, seiten=None if format else ("count", "startIndex", 1000))


def _arcgis(url: str, lesen, hoechstens: int, seiten: bool = False, felder: str = "*") -> Stelle:
    return Stelle(url, {"where": "1=1", "outFields": felder, "outSR": "25832", "f": "geojson", **({"orderByFields": "OBJECTID"} if seiten else {})},
                  25832, lesen, hoechstens=None if seiten else hoechstens,
                  seiten=("resultRecordCount", "resultOffset", hoechstens) if seiten else None)


def _inspire(dienst: str, gemeinde: str) -> Stelle:
    return _govconnect(dienst, "plu:SpatialPlan,plu:OfficialDocumentation", "http://inspire.ec.europa.eu/schemas/plu/4.0",
                       partial(_plu, gemeinde=gemeinde), verbinden=_plu_verbinden)


# Kommune -> Version von XPlanung, Kennung des Dienstes
XPLAN = {
    "altes_amt_lemfoerde": ("5/1", "org.105.f44f74c7-6811-480e-840e-12e955809987"),
    "apen": ("5/1", "org.78.70c641e2-1e5e-43b6-aaf6-8e34359d8c48"),
    "bad_zwischenahn": ("5/1", "org.80.059a1e4d-85ca-4970-b443-bcbc4f9549ed"),
    "barnstorf": ("5/1", "org.87.3a5533b4-f556-45c2-b30e-048b0596882d"),
    "bassum": ("5/1", "org.75.8f342ded-bea9-4091-b424-fdf2a4e94242"),
    "bruchhausen_vilsen": ("5/1", "org.101.1ad7687c-355b-403b-8679-0fa31c4d4835"),
    "bunde": ("5/4", "org.136.26e499ea-9d8c-463d-8686-1f7803fdc063"),
    "diepholz": ("5/1", "org.102.ff7b8ad8-0f73-4add-a529-e4e997280cc8"),
    "edewecht": ("5/1", "org.81.aced332f-83bc-43fb-b275-f36954f5c4a1"),
    "ganderkesee": ("5/1", "org.88.44511f34-1e71-4f5f-b7df-62e1272744f4"),
    "grasleben": ("5/4", "org.60.5a10f4cc-a01d-4c59-ae31-d9b13dfde3d4"),
    "heeseberg": ("5/4", "org.61.eab16929-d0b8-48bc-83b1-bf8243438d3a"),
    "jemgum": ("5/4", "org.67.ff1c52dc-c183-4d66-b446-27d0ec995b8c"),
    "kirchdorf": ("5/1", "org.104.d66c7d46-3336-41a8-b51d-4e2f9281c488"),
    "koenigslutter_am_elm": ("5/4", "org.59.12f56864-22d1-48da-b65e-13939685f665"),
    "leer": ("5/4", "org.138.990acea1-6ff1-4c5d-83cb-b6eb19b9d21c"),
    "lehre": ("5/4", "org.63.c5e2d009-c3ab-45cf-9809-dd5d087a820f"),
    "moormerland": ("5/4", "org.143.f1799c91-d08b-45f7-b0fa-ed9b829b7fd3"),
    "nord_elm": ("5/4", "org.65.d0edd773-978a-4a98-9199-d7fbc9220767"),
    "rehden": ("5/1", "org.76.020c803d-c3bd-45f9-af98-eec95f5a379f"),
    "schoeningen": ("5/4", "org.64.d36bb6b6-6ae0-4f16-90b0-9b8bab50860b"),
    "schwafoerden": ("5/1", "org.106.bf61e49f-6989-44bf-986c-d8b843c61f1a"),
    "siedenburg": ("5/1", "org.107.7915532d-0c0b-41e2-a3e9-4defa1713915"),
    "stuhr": ("5/1", "org.108.662a515d-9d94-4556-9197-87c778607481"),
    "sulingen": ("5/1", "org.72.1fc32047-cfcb-49ba-a053-6164ffa8d449"),
    "twistringen": ("5/1", "org.73.e4ec3003-c18e-44b2-9271-45a3939e73f8"),
    "uplengen": ("5/4", "org.148.83e19344-d9fa-4562-8143-3d74b04b6e8a"),
    "velpke": ("5/4", "org.62.12109ae9-3145-411c-8455-9dbe16918f4c"),
    "wagenfeld": ("5/1", "org.109.bfa48ffd-0bf5-4505-8d22-e4a24af2888d"),
    "weener": ("5/4", "org.137.0fe3788d-5d45-4c2a-aeaa-38e2f3ac66bf"),
    "weyhe": ("5/1", "org.74.ca8e0b64-293d-48a9-9870-eb89d40b319c"),
}
ORIGINAER = {
    "celle": "org.45.948920b7-73af-44bd-a804-b87d3de265f1",
    "doetlingen": "org.142.70944daa-54f6-4bd9-8e55-f1559660d471",
    "doetlingen_satzungen": "org.142.d49f7476-fb65-44c3-9f47-59c7b0ad23c5",
    "grossenkneten": "org.103.38cabe46-4a30-4519-8e10-dd83b93063d6",
    "harpstedt": "org.110.3bcaba1f-1f7d-4fef-a3dd-69745ae71298",
    "hatten": "org.100.9d168fa1-d60c-4d10-b7a0-0af91212b6d4",
    "hude": "org.113.83984a46-fd04-463e-97e8-d1a2b3289648",
    "hude_satzungen": "org.113.0ca09b34-dc4d-4de5-b62f-5d7e8b156d5c",
    "lemwerder": "org.79.dce66be6-4d09-498d-9f16-ad12a4bea479",
    "varel": "org.77.a3d48010-63be-4395-b8a3-61d3c9ca1f98",
    "wardenburg": "org.68.6cd7dae6-bd83-4869-8450-a70ed9bfb590",
    "wildeshausen": "org.141.632d609b-6725-470c-ac06-5d9f4845377c",
}
OSTERHOLZ_FELDER = ",".join(f"PLANMANAGER_B.{f}" for f in (
    "OBJECTID", "PLANNAME", "GEMEINDE", "STAND", "FASSUNG", "BEMERKUNG", "INKRAFT", "PLAN_NR", "BAUNUTZVO", "URKUNDE", "PLANFASSID", "URL", "PLANART"))
STELLEN = {
    "rotenburg": Stelle(ROTENBURG, _wfs("Geoportal_BPlaene_LKROW_WFS:Bebauungspläne", outputFormat="GEOJSON"), 4326, _rotenburg,
                        seiten=("count", "startIndex", 2000)),
    "stade": _arcgis(STADE, _stade, 2000, seiten=True),
    "osterholz": _arcgis(OSTERHOLZ, _osterholz, 2500, felder=OSTERHOLZ_FELDER),  # ohne Namen und Telefon der Sachbearbeitung
    **{f"nienburg{name}": _arcgis(NIENBURG.format(ebene), _nienburg, 2000)
       for name, ebene in (("", 68), ("_ergaenzung", 120), ("_innenbereich", 121), ("_aussenbereich", 148))},
    "osnabrueck": _arcgis(OSNABRUECK, _osnabrueck, 2000),
    "hildesheim": _inspire(HILDESHEIM, "Hildesheim"),
    "langenhagen": _inspire("org.52.b60f142d-fffa-4f86-9270-9e83e35ee1f5", "Langenhagen"),
    "pattensen": _inspire("org.111.dfd57452-87e2-4943-8c68-fd641a52a28c", "Pattensen"),
    **{name: _govconnect(dienst, "xplan:BP_Plan", f"http://www.xplanung.de/xplangml/{version}", _xplan) for name, (version, dienst) in XPLAN.items()},
    **{name: _govconnect(dienst, "ogr:kdo_planung", "http://ogr.maptools.org/", _originaer, _ogr_lesen if name == "celle" else None)
       for name, dienst in ORIGINAER.items()},
}


def _anzahl(client: httpx.Client, s: Stelle) -> int:
    if "where" in s.params:
        r = client.get(s.url, params={"where": "1=1", "returnCountOnly": "true", "f": "json"})
        r.raise_for_status()
        return r.json()["count"]
    r = client.get(s.url, params={**{k: v for k, v in s.params.items() if k != "outputFormat"},
                                  "typeNames": s.params["typeNames"].split(",")[0], "resultType": "hits"})
    r.raise_for_status()
    return int(re.search(r'numberMatched="(\d+)"', r.text)[1])


def anzahl_online(client: httpx.Client) -> int:
    with ThreadPoolExecutor(GLEICHZEITIG) as pool:
        return sum(pool.map(lambda s: _anzahl(client, s), STELLEN.values()))


def herunterladen(basis: Path) -> dict:
    return bplan_by.herunterladen(basis, STELLEN, gleichzeitig=GLEICHZEITIG, ausfaelle=AUSFAELLE, anzahl=anzahl_online)


def features_lesen(basis: Path) -> Iterator[tuple[str, dict, str]]:
    return bplan_by.features_lesen(basis, STELLEN)

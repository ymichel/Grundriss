"""Bebauungspläne Sachsen: offene Daten der Städte Dresden, Chemnitz und Zwickau, alle dl-de/by-2.0.

Landesweit zeigt die Landesdirektion die Pläne nur als Karte (RAPIS, siehe web/lib/livekarten.ts), die Daten gibt sie auf
Anfrage ab. Download und Ausfallschutz wie in Bayern (bplan_by). Keine der Städte nennt die GRZ.
"""

from __future__ import annotations

import io
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator
from functools import partial
from pathlib import Path

import pyogrio

from . import bplan_by
from .bplan_by import Plan, Stelle, _datum, _flaeche

DRESDEN = "https://kommisdd.dresden.de/net3/public/ogc.ashx"
CHEMNITZ = "https://services6.arcgis.com/jiszdsDupTUO3fSM/arcgis/rest/services/Bebauungsplaene/FeatureServer/0/query"
ZWICKAU = "https://gis.zwickau.de/h/downloaddienst/DD007949-81CD-4A16-8A7A-A808C7CFF155/Bauleituebersicht(GPKG).zip"
UEBERSICHT = "https://geomis.sachsen.de"
QUELLENANGABE = ("Landeshauptstadt Dresden, https://opendata.dresden.de; Stadt Chemnitz; Geodaten Stadt Zwickau; "
                 "Bebauungspläne, dl-de/by-2.0, Daten bearbeitet")
GML = "{http://www.opengis.net/gml/3.2}"


# --------------------------------------------------------------------------- Formate

def _ring(e: ET.Element) -> list[list[float]]:
    z = [float(x) for x in e.findtext(f".//{GML}posList").split()]
    return [list(p) for p in zip(z[::2], z[1::2])]


def gml_lesen(inhalt: bytes) -> list[dict]:
    """Der Dienst in Dresden liefert nur GML. Ein abgebrochener Abruf ist kein gültiges XML und fällt dadurch auf."""
    features = []
    for member in ET.fromstring(inhalt).iter("{http://www.opengis.net/wfs/2.0}member"):
        for f in member:
            flaechen = [[_ring(r) for art in ("exterior", "interior") for r in p.findall(f"{GML}{art}")] for p in f.iter(f"{GML}Polygon")]
            features.append({"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": flaechen} if flaechen else None,
                             "properties": {e.tag.split("}")[1]: (e.text or "").strip() or None for e in f if not len(e)}})
    return features


def zwickau_lesen(zip_inhalt: bytes) -> list[dict]:
    """GeoPackage mit einer Flächenebene je Gebietsart („61-F_…“) und weiteren Ebenen für Beschriftungen."""
    features = []
    with tempfile.TemporaryDirectory() as ordner, zipfile.ZipFile(io.BytesIO(zip_inhalt)) as z:
        datei = Path(ordner) / "plaene.gpkg"
        datei.write_bytes(z.read(next(n for n in z.namelist() if n.lower().endswith(".gpkg"))))
        for ebene, _ in pyogrio.list_layers(datei):
            if "-F_" not in ebene:
                continue
            meta, _, geometrien, spalten = pyogrio.raw.read(datei, layer=ebene)
            for g, *werte in zip(geometrien, *spalten):
                p = {f.removeprefix("d4u61bpln_"): None if w is None or str(w) in ("NaT", "nan") else str(w) for f, w in zip(meta["fields"], werte)}
                features.append({"type": "Feature", "geometry": None if g is None else _flaeche(g), "properties": p | {"ebene": ebene}})
    return features


# --------------------------------------------------------------------------- Pläne

ARTEN_DRESDEN = {"§ 30 Abs. 1 BauGB": "Qualifizierter Bebauungsplan", "§ 30 Abs. 3 BauGB": "Einfacher Bebauungsplan",
                 "VB-Plan": "Vorhabenbezogener Bebauungsplan", "VE-Plan": "Vorhaben- und Erschließungsplan"}


def _dresden(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = f["properties"]
        # ab_dat und bis_dat gehören zum genannten Verfahrensstand, z. B. Beginn und Ende der Auslegung
        in_kraft, ab = p.get("plan_stand") == "In Kraft getreten", _datum(p.get("ab_dat"))
        ortsteil = p.get("name2") if p.get("name2") != "-" else None
        yield p["id"], {
            # ds_modified und kis_transfer_date ändern sich täglich, ohne dass sich der Plan ändert
            **{k: v for k, v in p.items() if k not in ("id", "ds_modified", "kis_transfer_date", "url", "ab_dat") and v != "-"},
            "_name": f"Nr. {p.get('schluessel')} " + ", ".join(x for x in (p.get("name1"), ortsteil) if x), "_gemeinde": "Stadt Dresden",
            "_art": ARTEN_DRESDEN.get(p.get("verfahrensartdetail") or p.get("verf_art"), p.get("verf_art")),
            "_stand": "festgesetzt" if in_kraft else "im_verfahren",
            "_datum": ab if in_kraft else None, "_inhalt": None if in_kraft else (p.get("plan_stand") or "") + (f" ({ab[:4]})" if ab else ""),
        }, f["geometry"]


ARTEN_CHEMNITZ = {"QB": "Qualifizierter Bebauungsplan", "EB": "Einfacher Bebauungsplan", "VB": "Vorhabenbezogener Bebauungsplan"}


def _chemnitz(features: list[dict]) -> Iterator[Plan]:
    """STATUS laut Beschreibung der Stadt: A in Bearbeitung, B zurzeit nicht in Bearbeitung, D Rechtskraft, E aufgehobener
    Beschluss. F ist dort nicht erklärt."""
    for f in features:
        p = f["properties"]
        status, kraft = p.get("STATUS"), p.get("RECHTSKRAFT") or ""
        daten = [d for d in map(_datum, re.findall(r"\d\d\.\d\d\.\d{4}", kraft)) if d]  # nach Änderungen stehen mehrere Daten da
        aus = status == "E" or "unwirksam" in kraft
        hinweis = {"B": "Verfahren zurzeit nicht in Bearbeitung", "E": "Beschluss aufgehoben"}.get(status)
        yield str(p["ID"]), {
            **{k: v for k, v in p.items() if k not in ("ID", "AKTDATUM", "SHAPE__Area", "SHAPE__Length")},
            "_name": " ".join(f"{p.get('VNR') or ''} {p.get('TITEL_VERFAHREN') or ''}".split()), "_gemeinde": "Stadt Chemnitz",
            "_art": ARTEN_CHEMNITZ.get(p.get("BPLANART"), "Vorhabenbezogener Bebauungsplan" if p.get("TYP") == "V" else "Bebauungsplan"),
            "_stand": "ausser_kraft" if aus else "festgesetzt" if status == "D" else "im_verfahren",
            "_datum": max(daten, default=None) if status == "D" and not aus else None, "_inhalt": hinweis, "_dokument": p.get("PLANZEICHNUNG"),
        }, f["geometry"]


def _zwickau(features: list[dict]) -> Iterator[Plan]:
    """Nur Pläne in Kraft."""
    for f in features:
        p = f["properties"]
        datum = _datum(p.get("inkraft"))
        nr, name = (p.get("key01") or "").removeprefix("BPlan"), " ".join((p.get("bezeichnung") or "").split())
        satzung = re.match(r"(Ergänzungs|Klarstellungs|Entwicklungs|Abrundungs)satzung", name)
        yield nr or name, {
            "nummer": nr, "_name": f"Nr. {nr} {name}".strip(), "_gemeinde": "Stadt Zwickau",
            "_art": satzung[0] if satzung else "Satzung nach § 34 BauGB" if "Satzung" in (p.get("ebene") or "")
            else "Vorhaben- und Erschließungsplan" if name.startswith("VE-Plan") else "Bebauungsplan",
            "_inhalt": p.get("gebietsart"), "_datum": datum if datum and datum >= "1950" else None,  # unbekannt ist dort 1777
            "_stand": "festgesetzt"}, f["geometry"]


def _wfs(knoten: int, typ: str) -> dict:
    return {"NodeId": knoten, "Service": "WFS", "Version": "2.0.0", "Request": "GetFeature", "TypeNames": f"cls:{typ}"}


STELLEN = {
    "dresden": Stelle(DRESDEN, _wfs(489, "L354"), 25833, _dresden, format=gml_lesen),
    "dresden_vorhaben": Stelle(DRESDEN, _wfs(759, "L575"), 25833, _dresden, format=gml_lesen),
    "chemnitz": Stelle(CHEMNITZ, {"where": "1=1", "outFields": "*", "outSR": "25833", "f": "geojson"}, 25833, _chemnitz, hoechstens=2000),
    "zwickau": Stelle(ZWICKAU, {}, 25833, _zwickau, format=zwickau_lesen),
}
herunterladen = partial(bplan_by.herunterladen, stellen=STELLEN)
anzahl_online = partial(bplan_by.anzahl_online, stellen=STELLEN)
features_lesen = partial(bplan_by.features_lesen, stellen=STELLEN)

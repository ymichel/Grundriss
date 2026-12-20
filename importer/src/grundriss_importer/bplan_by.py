"""Bebauungspläne Bayern: offene Daten einzelner Städte und Landkreise.

Landesweit gibt es die Pläne nur als Kartendienst (DiPlanPortal, CC BY-ND, siehe web/lib/bayern.ts). Offene Daten geben
die Städte München und Memmingen sowie die Landkreise Regensburg, Amberg-Sulzbach und Cham ab, jede Stelle mit eigenen
Feldern. Fällt eine Quelle aus, gilt ihr letzter Abruf weiter.
"""

from __future__ import annotations

import gzip
import io
import json
import re
import struct
import tempfile
import time
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pyogrio

from .wfs import USER_AGENT

MUENCHEN = "https://geoportal.muenchen.de/geoserver/gsm_wfs/ows"
REGENSBURG = "https://geoportal.landkreis-regensburg.de/arcgis/services/www/bauleitplanung/MapServer/WFSServer"
AMBERG = "https://gis.amberg-sulzbach.de/geoserver/geltungsbereiche/wfs"
CHAM = "https://gis.landkreis-cham.de/arcgis/rest/services/opendata/opendata_bauen_wohnen/FeatureServer/80/query"
MEMMINGEN = "https://www.memmingen.de/fileadmin/opendata/amt51_bp/Memmingen_BP_rechtskraeftig_gpkg.zip"
UEBERSICHT = "https://open.bydata.de"
QUELLENANGABE = ("Landeshauptstadt München, dl-de/by-2.0; Landkreis Regensburg, CC0; Landkreis Amberg-Sulzbach, CC BY 4.0; "
                 "Landkreis Cham, CC BY 4.0; Stadt Memmingen, CC BY 4.0; Bebauungspläne, Daten bearbeitet")

# Codelisten des Dienstes im Landkreis Regensburg; Amberg-Sulzbach liefert die Art als Text
ARTEN = {1000: "Einfacher Bebauungsplan", 2000: "Qualifizierter Bebauungsplan", 3000: "Vorhabenbezogener Bebauungsplan",
         4000: "Entwicklungssatzung", 5000: "Ergänzungssatzung", 6000: "Bebauungsplan der Innenentwicklung",
         7000: "Klarstellungssatzung", 8000: "Außenbereichssatzung", 9000: "Sonstiges Städtebaurecht"}
ARTEN_TEXT = {"EinfacherBPlan": ARTEN[1000], "QualifizierterBPlan": ARTEN[2000], "VorhabenbezogenerBPlan": ARTEN[3000],
              "ErgaenzungsSatzung": ARTEN[5000]}
# Technische Felder, die sich ohne Änderung am Plan ändern können
WEG = re.compile(r"^(objectid|gmlid|fid|w3gis_kzf|hinweis|shape.*|datenbereitstellung)$", re.I)

Plan = tuple[str, dict, dict]  # Kennung, Attribute, Geometrie als GeoJSON


def _datum(wert: object) -> str | None:
    """ISO-Datum aus '18.07.2001', '20231002', '2012-10-19' oder Millisekunden seit 1970."""
    if wert in (None, "", "null"):
        return None
    try:
        if isinstance(wert, (int, float)):
            return datetime.fromtimestamp(wert / 1000, ZoneInfo("Europe/Berlin")).date().isoformat()
        t = str(wert)
        if m := re.match(r"(\d\d)\.(\d\d)\.(\d{4})", t):
            return date(int(m[3]), int(m[2]), int(m[1])).isoformat()
        if m := re.match(r"(\d{4})-?(\d\d)-?(\d\d)", t):
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _in_kraft(code: object, datum: str | None) -> str:
    """Rechtsstand 4000 = Rechtskraft, 3000 = Satzung (mit Datum des Inkrafttretens ebenfalls in Kraft), 5000 = untergegangen."""
    code = int(code or 4000)
    if code == 5000:
        return "ausser_kraft"
    return "festgesetzt" if code in (4000, 9999) or code == 3000 and datum and datum <= date.today().isoformat() else "im_verfahren"


def _muenchen(features: list[dict]) -> Iterator[Plan]:
    """Nur Nummern, keine Namen. Nummern mit A stehen für Pläne in Aufstellung, U für Umlegungsgebiete (keine Bebauungspläne).
    Ein Plan kann aus mehreren Flächen bestehen."""
    plaene: dict[str, tuple[dict, list]] = {}
    for f in features:
        p = f["properties"]
        nr = (p.get("nr_plan") or "").strip()
        if not nr or re.match(r"U\d", nr):
            continue
        aufstellung = re.match(r"A[\d_]", nr) is not None
        attr = {**p, "_name": f"Nr. {nr.replace('_', ' ')}", "_gemeinde": "München",
                "_art": "Außenbereichssatzung" if nr.startswith("ABS") else "Bebauungsplan in Aufstellung" if aufstellung else "Bebauungsplan",
                "_stand": "im_verfahren" if aufstellung else "festgesetzt"}
        plaene.setdefault(f"{nr}:{(p.get('nr_va') or '').strip()}", (attr, []))[1].append(f["geometry"])
    for schluessel, (attr, flaechen) in plaene.items():
        flaechen.sort(key=json.dumps)  # die Reihenfolge des Dienstes ist nicht zugesichert
        yield schluessel, attr, {"type": "GeometryCollection", "geometries": flaechen}


def _regensburg(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = f["properties"]
        datum = _datum(p.get("INKRAFTTRE"))
        yield f"{p['PLANID']}:{p.get('AENDERID') or ''}", {
            **p, "_name": (p.get("NAME") or p.get("NUMMER") or "").strip(), "_gemeinde": p.get("STADT"), "_art": ARTEN.get(p.get("PLANART")),
            "_datum": datum, "_stand": _in_kraft(p.get("RECHTSSTA"), datum), "_dokument": p.get("SCANURL")}, f["geometry"]


def _amberg(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = f["properties"]
        datum = _datum(p.get("inkrafttre"))
        yield p["planid"], {
            **p, "_name": (p.get("name") or p.get("nummer") or "").strip(), "_gemeinde": p.get("stadt"),
            "_art": ARTEN_TEXT.get(p.get("planart"), p.get("planart")), "_inhalt": p.get("beschreibu"),
            "_datum": datum, "_stand": _in_kraft(p.get("recht_co"), datum)}, f["geometry"]


def _cham(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = f["properties"]
        typ = p.get("BBP_TYP") or "Plan"
        # Eine Aufhebungssatzung ist selbst in Kraft, auf ihrer Fläche gilt der Plan aber gerade nicht mehr
        yield f"{p['BBP_NR']}:{p.get('BBP_NAM') or ''}", {
            **p, "_name": " ".join(x for x in (p.get("BBP_NR"), p.get("BBP_NAM")) if x), "_gemeinde": p.get("GDE_NAM"),
            "_art": "Bebauungsplan" if typ == "Plan" else f"Bebauungsplan ({typ})", "_datum": _datum(p.get("RVB_DAT1")),
            "_stand": "ausser_kraft" if typ == "Aufhebung" else "festgesetzt", "_dokument": p.get("HYPLK")}, f["geometry"]


def _memmingen(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = f["properties"]
        m = re.search(r'href="\s*(https?://[^"]+?)\s*"', p.get("Dateien") or "")
        yield f"{p.get('Nummer') or ''}:{p['Name']}", {
            **{k: v for k, v in p.items() if k != "Dateien"}, "_name": p["Name"], "_gemeinde": "Memmingen", "_art": "Bebauungsplan",
            "_inhalt": p.get("Planinfo"), "_datum": _datum(p.get("Datum_Rechtsverbindlich")),
            "_stand": "festgesetzt", "_dokument": m[1] if m else None}, f["geometry"]


@dataclass
class Stelle:
    url: str
    params: dict
    srid: int
    lesen: Callable[[list[dict]], Iterator[Plan]]
    hoechstens: int | None = None  # so viele Objekte gibt der Dienst je Abruf her
    format: Callable[[bytes], list[dict]] | None = None  # Leser, wenn die Antwort kein GeoJSON ist
    seiten: tuple[str, str, int] | None = None  # Parameter für Anzahl und Beginn sowie Größe, wenn der Dienst nur seitenweise liefert
    verbinden: Callable[[list[dict]], list[dict]] | None = None  # führt zusammengehörende Objekte aller Seiten zusammen
    holen: Callable[[httpx.Client], list[dict]] | None = None  # eigener Abruf, wenn ein Plan aus mehreren Adressen besteht


def _wfs(typ: str, **mehr: str) -> dict:
    return {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": typ, **mehr}


# --------------------------------------------------------------------------- Download

def _flaeche(wkb: bytes) -> dict:
    """Polygon oder MultiPolygon (ohne Höhe, Little Endian) aus einem GeoPackage als GeoJSON."""
    stelle = 0

    def lies(form: str) -> tuple:
        nonlocal stelle
        werte = struct.unpack_from("<" + form, wkb, stelle)
        stelle += struct.calcsize("<" + form)
        return werte

    def teil() -> tuple[int, list]:
        ordnung, typ = lies("BI")
        if ordnung != 1 or typ not in (3, 6):
            raise RuntimeError(f"Unerwartete Geometrie im GeoPackage (Typ {typ})")
        n = lies("I")[0]
        if typ == 6:
            return typ, [teil()[1] for _ in range(n)]
        ringe = []
        for _ in range(n):
            k = lies("I")[0]
            xy = lies(f"{2 * k}d")
            ringe.append([list(p) for p in zip(xy[::2], xy[1::2])])
        return typ, ringe

    typ, koordinaten = teil()
    return {"type": "Polygon" if typ == 3 else "MultiPolygon", "coordinates": koordinaten}


def geopackage_lesen(zip_inhalt: bytes) -> list[dict]:
    with tempfile.TemporaryDirectory() as ordner, zipfile.ZipFile(io.BytesIO(zip_inhalt)) as z:
        datei = Path(ordner) / "plaene.gpkg"
        datei.write_bytes(z.read(next(n for n in z.namelist() if n.lower().endswith(".gpkg"))))
        meta, _, geometrien, spalten = pyogrio.raw.read(datei)
    return [{"type": "Feature", "geometry": _flaeche(g),
             "properties": {f: None if w is None or str(w) in ("NaT", "nan") else str(w) for f, w in zip(meta["fields"], werte)}}
            for g, *werte in zip(geometrien, *spalten) if g is not None]


GEOSERVER = {"outputFormat": "application/json", "srsName": "EPSG:25833"}
STELLEN = {
    "muenchen": Stelle(MUENCHEN, _wfs("gsm_wfs:vagrund_baug_umgriff_opendata", **GEOSERVER), 25833, _muenchen),
    # ArcGIS liefert GeoJSON nur in Länge und Breite
    "regensburg": Stelle(REGENSBURG, _wfs("lkr_bauleitplanung:Bebauungsplaene_mit_Wirksamkeit_-_Geltungsbereiche", outputFormat="GEOJSON"),
                         4326, _regensburg),
    "amberg_sulzbach": Stelle(AMBERG, _wfs("geltungsbereiche:geltungsbereiche", **GEOSERVER), 25833, _amberg),
    "cham": Stelle(CHAM, {"where": "1=1", "outFields": "*", "outSR": "25833", "f": "geojson"}, 25833, _cham, hoechstens=10_000),
    "memmingen": Stelle(MEMMINGEN, {}, 25832, _memmingen, format=geopackage_lesen),
}


def _holen(client: httpx.Client, s: Stelle) -> list[dict]:
    if s.holen:
        features = s.holen(client)
    elif s.seiten:
        anzahl, beginn, groesse = s.seiten
        features, ohne_seiten = [], replace(s, seiten=None, hoechstens=groesse)
        while True:
            teil = _abruf(client, replace(ohne_seiten, params={**s.params, anzahl: groesse, beginn: len(features)}), ganz=False)
            features += teil
            if len(teil) < groesse:
                break
    else:
        features = _abruf(client, s)
    if s.verbinden:
        features = s.verbinden(features)
    features = [f for f in features if f.get("geometry")]
    if not features:
        raise RuntimeError("keine Pläne erhalten")
    return features


def _abruf(client: httpx.Client, s: Stelle, ganz: bool = True) -> list[dict]:
    for pause in (3, 10, None):  # kurze Aussetzer der Dienste überbrücken
        try:
            r = client.get(s.url, params=s.params or None)
            r.raise_for_status()
            break
        except httpx.HTTPError as e:
            if pause is None or isinstance(e, httpx.HTTPStatusError) and e.response.status_code < 500:
                raise
            time.sleep(pause)
    if s.format:
        features = s.format(r.content)
    else:
        d = r.json()
        features = d["features"]
        soll = d.get("numberMatched")
        mehr = d.get("exceededTransferLimit") or (d.get("properties") or {}).get("exceededTransferLimit")
        voll = s.hoechstens and len(features) >= s.hoechstens
        # seitenweise darf eine volle Seite weitere Pläne ankündigen, eine kurze nicht
        if (mehr or voll or isinstance(soll, int) and soll != len(features)) if ganz else mehr and not voll:
            raise RuntimeError(f"nur {len(features)} Pläne erhalten, der Dienst hat mehr")
    return features


def _vorheriger(basis: Path, name: str) -> Path | None:
    """Letzter Abruf dieser Quelle aus einem früheren Datumsordner."""
    frueher = sorted(p for p in basis.parent.glob(f"*/{name}.json.gz") if p.parent.name < basis.name)
    return frueher[-1] if frueher else None


def herunterladen(basis: Path, stellen: dict[str, Stelle] = STELLEN, gleichzeitig: int = 1, ausfaelle: int = 0,
                  anzahl: Callable[[httpx.Client], int] | None = None) -> dict:
    """So viele Quellen wie `ausfaelle` dürfen fehlen, auch wenn es von ihnen noch keinen früheren Abruf gibt."""
    basis.mkdir(parents=True, exist_ok=True)
    eintraege = {}
    with httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client, ThreadPoolExecutor(gleichzeitig) as pool:
        def einer(s: Stelle) -> tuple[list[dict], str | None]:
            try:
                return _holen(client, s), None
            except (httpx.HTTPError, RuntimeError, ValueError, KeyError, SyntaxError, zipfile.BadZipFile) as e:
                return [], f"{type(e).__name__}: {e}"[:300]

        for i, (name, (features, fehler)) in enumerate(zip(stellen, pool.map(einer, stellen.values())), 1):
            if fehler:
                alt = _vorheriger(basis, name)
                if alt:
                    features = json.loads(gzip.decompress(alt.read_bytes()))
                    print(f"  {name}: {fehler}; der Abruf vom {alt.parent.name} gilt weiter", flush=True)
                elif ausfaelle:
                    ausfaelle -= 1
                    print(f"  {name}: {fehler}; die Quelle fehlt vorerst", flush=True)
                else:
                    raise RuntimeError(f"B-Pläne {name}: {fehler}")
            (basis / f"{name}.json.gz").write_bytes(gzip.compress(json.dumps(features, ensure_ascii=False).encode()))
            eintraege[name] = {"anzahl": len(features), "fehler": fehler}
            print(f"  {i}/{len(stellen)} Quellen geladen ({name}: {len(features)})", flush=True)
        gesamt = anzahl(client) if anzahl else sum(e["anzahl"] for e in eintraege.values())
    meta = {"quellen": eintraege, "anzahl_quelle": gesamt,
            "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (basis / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


def anzahl_online(client: httpx.Client, stellen: dict[str, Stelle] = STELLEN) -> int:
    return sum(len(_holen(client, s)) for s in stellen.values())


# --------------------------------------------------------------------------- Lesen

def plaene_lesen(name: str, features: list[dict], stellen: dict[str, Stelle] = STELLEN) -> Iterator[tuple[str, dict, str]]:
    """(Kennung, Attribute, GeoJSON mit Koordinatensystem) je Plan. Gleiche Kennungen bekommen eine laufende Nummer."""
    s, gesehen = stellen[name], {}
    for schluessel, attr, geometrie in s.lesen(features):
        n = gesehen[schluessel] = gesehen.get(schluessel, 0) + 1
        sauber = {k: v.strip() if isinstance(v, str) else v for k, v in attr.items()
                  if v not in (None, "", "null") and not WEG.match(k)}
        yield (f"{name}:{schluessel}" + (f":{n}" if n > 1 else ""), sauber,
               json.dumps({**geometrie, "crs": {"type": "name", "properties": {"name": f"EPSG:{s.srid}"}}}))


def features_lesen(basis: Path, stellen: dict[str, Stelle] = STELLEN) -> Iterator[tuple[str, dict, str]]:
    for name in stellen:
        yield from plaene_lesen(name, json.loads(gzip.decompress((basis / f"{name}.json.gz").read_bytes())), stellen)

"""Bebauungspläne Hessen: Sammelabruf der kommunalen WFS, die im Geoportal Hessen registriert sind.

Hessen hat keinen landesweiten B-Plan-Dienst. Die Kommunen und Kreise melden ihre Dienste im Geoportal
Hessen an (Suche über mod_callMetadata), dazu kommen Dienste aus opendata.hessen.de. Die Dienste sind
uneinheitlich: INSPIRE PLU (plu:SpatialPlan), Kreisschemata (z. B. mabi:bauleitplanung) oder eigene
Feldnamen. Wir lesen jeden Dienst als GML, nehmen die Geometrie und alle einfachen Felder und leiten
Name, Datum, Stand, Dokument-Link und (falls vorhanden) die GRZ heuristisch ab. Abdeckung: nur die
Kommunen, die einen Dienst anbieten.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .wfs import USER_AGENT

SUCHE = "https://www.geoportal.hessen.de/mapbender/php/mod_callMetadata.php"
CKAN = "https://opendata.hessen.de/api/3/action/package_search"
SUCHBEGRIFFE = ["Bebauungspläne", "Bebauungsplan", "Bauleitplanung", "Bauleitpläne", "XPlanung"]
QUELLENANGABE = ("Kommunen und Kreise in Hessen über Geoportal Hessen / opendata.hessen.de "
                 "(Lizenzen je Dienst, überwiegend dl-de/by-2.0 bzw. dl-de/zero-2.0)")

TYP_JA = re.compile(r"bplan|b_plan|bebauungs|bauleitplan|spatialplan|bp_plan|geltungsbereich|rechtsplan", re.I)
TYP_NEIN = re.compile(r"grenze|fnp|flaechennutzung|flächennutzung|zoningelement|supplementary|satzung|"
                      r"punkt|linie|beschrift|text|anno|\bfnp\b|regionalplan", re.I)
GML_GEOM = re.compile(r"\}(MultiSurface|MultiPolygon|Polygon|Surface|CompositeSurface)$")


def _client() -> httpx.Client:
    return httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


def dienste(client: httpx.Client) -> dict[str, dict]:
    """GetCapabilities-URL (Originaldienst) -> {titel, quelle}."""
    gefunden: dict[str, dict] = {}
    for begriff in SUCHBEGRIFFE:
        seite = 1
        while True:
            r = client.get(SUCHE, params={"searchText": begriff, "searchResources": "wfs", "maxResults": 50,
                                          "outputFormat": "json", "searchPages": seite})
            d = r.json().get("wfs", {})
            srv = d.get("srv", [])
            for s in srv:
                url = s.get("originalGetCapabilitiesUrl") or s.get("wfsCapabilitiesUrl")
                if url:
                    gefunden.setdefault(_basis(url), {"titel": s.get("title"), "quelle": "geoportal.hessen.de"})
            if seite * 50 >= int(d.get("md", {}).get("nresults", 0)) or not srv:
                break
            seite += 1
    r = client.get(CKAN, params={"q": "bebauungspläne", "rows": 1000})
    for p in r.json()["result"]["results"]:
        for res in p["resources"]:
            if (res.get("format") or "").upper() == "WFS" and res.get("url"):
                gefunden.setdefault(_basis(res["url"]), {"titel": p["title"], "quelle": "opendata.hessen.de"})
    return gefunden


def _basis(url: str) -> str:
    """Dienst-URL ohne WFS-Parameter."""
    teile = urllib.parse.urlsplit(url)
    rest = [(k, v) for k, v in urllib.parse.parse_qsl(teile.query)
            if k.lower() not in ("service", "request", "version", "acceptversions")]
    return urllib.parse.urlunsplit((teile.scheme, teile.netloc, teile.path, urllib.parse.urlencode(rest), ""))


def _url(basis: str, **params) -> str:
    sep = "&" if "?" in basis and not basis.endswith("?") else ("" if basis.endswith("?") else "?")
    return basis + sep + urllib.parse.urlencode(params)


def _typen(client: httpx.Client, basis: str) -> tuple[str, list[str]]:
    for version in ("2.0.0", "1.1.0"):
        try:
            r = client.get(_url(basis, SERVICE="WFS", REQUEST="GetCapabilities", VERSION=version))
            if r.status_code != 200 or "FeatureType" not in r.text:
                continue
        except httpx.HTTPError:
            continue
        root = ET.fromstring(r.content)
        typen = []
        for ft in root.iter():
            if not ft.tag.endswith("}FeatureType"):
                continue
            name = next((e.text for e in ft if e.tag.endswith("}Name")), None)
            titel = next((e.text for e in ft if e.tag.endswith("}Title")), "") or ""
            if name and TYP_JA.search(name + " " + titel) and not TYP_NEIN.search(name + " " + titel):
                typen.append(name)
        v = root.get("version") or version
        return v, typen
    return "", []


def herunterladen(basis_ordner: Path) -> dict:
    basis_ordner.mkdir(parents=True, exist_ok=True)
    # meta.json entsteht erst am Ende: fehlt sie, wird ein unterbrochener Abruf fortgesetzt
    fortsetzen = not (basis_ordner / "meta.json").exists()
    with _client() as client:
        liste = dienste(client)
        print(f"B-Pläne HE: {len(liste)} Dienste gefunden", flush=True)
        protokoll = []

        def einer(paar) -> dict:
            url, info = paar
            eintrag = {"url": url, **info, "typen": [], "dateien": [], "fehler": None}
            try:
                version, typen = _typen(client, url)
                eintrag["typen"] = typen
                for t in typen:
                    params = {"SERVICE": "WFS", "REQUEST": "GetFeature", "VERSION": version, "SRSNAME": "EPSG:25832"}
                    params["TYPENAMES" if version.startswith("2") else "TYPENAME"] = t
                    name = hashlib.sha1((url + t).encode()).hexdigest()[:16] + ".gml.gz"
                    if fortsetzen and (basis_ordner / name).exists():
                        eintrag["dateien"].append({"typ": t, "datei": name})
                        continue
                    r = client.get(_url(url, **params))
                    r.raise_for_status()
                    if b"ExceptionReport" in r.content[:2000] or not r.content.lstrip().startswith(b"<"):
                        raise RuntimeError(r.text[:200])
                    tmp = basis_ordner / (name + ".tmp")
                    tmp.write_bytes(gzip.compress(r.content))
                    tmp.rename(basis_ordner / name)
                    eintrag["dateien"].append({"typ": t, "datei": name})
            except Exception as fehler:  # einzelne Kommunen fallen öfter aus, der Rest läuft weiter
                eintrag["fehler"] = str(fehler)[:300]
            return eintrag

        with ThreadPoolExecutor(max_workers=6) as pool:
            try:
                for i, e in enumerate(pool.map(einer, liste.items()), 1):
                    protokoll.append(e)
                    if i % 20 == 0 or i == len(liste):
                        print(f"  {i}/{len(liste)} Dienste abgefragt", flush=True)
            except BaseException:
                pool.shutdown(wait=False, cancel_futures=True)
                raise
    meta = {"dienste": protokoll, "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (basis_ordner / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    ok = sum(1 for e in protokoll if e["dateien"])
    print(f"  {ok} Dienste mit B-Plan-Daten, {sum(1 for e in protokoll if e['fehler'])} mit Fehler", flush=True)
    return meta


# --------------------------------------------------------------------------- Lesen

def _lokal(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _felder(f: ET.Element) -> dict:
    """Alle einfachen Felder (Text ohne Kinder) und xlink-Verweise, Geometrie ausgenommen."""
    werte: dict[str, str] = {}
    for e in f.iter():
        if e is f or GML_GEOM.search(e.tag) or "opengis.net/gml" in e.tag and _lokal(e.tag) in ("posList", "pos", "coordinates"):
            continue
        k = _lokal(e.tag)
        href = e.get("{http://www.w3.org/1999/xlink}href")
        if href and k not in werte:
            werte[k] = href
        if len(e) == 0 and e.text and e.text.strip() and k not in werte:
            werte[k] = e.text.strip()
    return werte


def _erstes(w: dict, *muster: str) -> str | None:
    for m in muster:
        rx = re.compile(m, re.I)
        for k, v in w.items():
            if rx.search(k) and v:
                return v
    return None


def _datum(text: str | None) -> str | None:
    if not text:
        return None
    m = re.search(r"(\d{4})-(\d\d)-(\d\d)", text) or None
    if m:
        return m.group(0)
    m = re.search(r"(\d\d)\.(\d\d)\.(\d{4})", text)
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None


def _stand(w: dict, datum: str | None) -> str:
    t = " ".join(str(v) for k, v in w.items()
                 if re.search(r"process|status|rechtsstand|rechtszustand|verfahren|stand", k, re.I)).lower()
    if re.search(r"obsolete|aufgehoben|außer kraft|ausser kraft", t):
        return "ausser_kraft"
    if re.search(r"legalforce|rechtsverbindlich|rechtskräftig|rechtskraeftig|in kraft", t):
        return "festgesetzt"
    # Viele INSPIRE-Dienste setzen pauschal „under elaboration“, obwohl ein Inkrafttreten eingetragen ist
    if datum:
        return "festgesetzt"
    if re.search(r"elaboration|adoption|aufstellung|im verfahren|entwurf|offenlage", t):
        return "im_verfahren"
    return "festgesetzt"


def _grz(w: dict) -> float | None:
    v = _erstes(w, r"^grz$", r"^grz_?max$", r"grundflaechenzahl|grundflächenzahl")
    try:
        x = float(str(v).replace(",", "."))
        return x if 0 < x <= 1 else None
    except (TypeError, ValueError):
        return None


def features_lesen(ordner: Path, meta: dict):
    """(plan_id, attribute, gml, gemeinde) je Plan."""
    for d in meta["dienste"]:
        for datei in d["dateien"]:
            try:
                root = ET.fromstring(gzip.decompress((ordner / datei["datei"]).read_bytes()))
            except ET.ParseError:
                continue
            for m in root:
                if _lokal(m.tag) not in ("member", "featureMember", "featureMembers"):
                    continue
                for f in m:
                    geom = next((e for e in f.iter() if GML_GEOM.search(e.tag)), None)
                    if geom is None:
                        continue
                    w = _felder(f)
                    gid = f.get("{http://www.opengis.net/gml/3.2}id") or f.get("{http://www.opengis.net/gml}id") or ""
                    schluessel = _erstes(w, r"^localId$", r"^plan_?id$", r"^objectid$", r"^id$") or gid
                    attr = {k: v for k, v in w.items() if len(v) < 1000}
                    links = {k: v for k, v in w.items() if str(v).startswith("http")
                             and not re.search(r"ows\.wfs|/wfs|codelist|inspire\.ec\.europa|GetCapabilities|\.xsd|/request=", v, re.I)}
                    url = (_erstes({k: v for k, v in links.items() if re.search(r"\.pdf|\.tif|\.jpg|\.png", v, re.I)}, r".")
                           or _erstes(links, r"officialDocument|dokument|document|pdf|scan|plan_?url|link"))
                    attr.update({
                        "_name": _erstes(w, r"officialTitle", r"^name$", r"planname|plan_name|bezeichnung|titel|title", r"^bez")
                                 or schluessel,
                        "_datum": (datum := _datum(_erstes(w, r"rechtskraft|inkraft|validFrom|bekanntmach|satzungsbeschluss",
                                                           r"^datum$|_datum$"))),
                        "_stand": _stand(w, datum),
                        "_gemeinde": _erstes(w, r"^gemeinde$|^gemeindename$|^gem_?name$") or None,
                        "_nutzungsrecht": _erstes(w, r"nutzungsrecht|lizenz|license|useconstraint"),
                        "_url": url,
                        "_grz": _grz(w),
                        "_dienst": d["url"],
                        "_typ": datei["typ"],
                    })
                    plan_id = hashlib.sha1(f"{d['url']}|{datei['typ']}|{schluessel}".encode()).hexdigest()[:20]
                    if re.fullmatch(r"\s*(ohne titel|unbenannt|-)?\s*", attr["_name"] or "", re.I):
                        nr = _erstes(w, r"projekt_?nr|plan_?nr|nummer|^nr$|alternativeTitle")
                        art = _erstes(w, r"^typ$|planart|plantypename")
                        attr["_name"] = " ".join(x for x in (nr, f"({art})" if art else None) if x) or "ohne Titel"
                    # Flächennutzungspläne und deren Änderungen stehen in manchen Kreisdiensten mit drin
                    if re.search(r"flächennutzungsplan|flaechennutzungsplan|\bFNP\b", attr["_name"] or "", re.I) \
                            or re.search(r"flächennutzung|\bFNP\b", " ".join(str(v) for k, v in w.items()
                                                                            if re.search(r"planart|plantyp|art", k, re.I)), re.I):
                        continue
                    if attr["_nutzungsrecht"] and re.search(r"nicht kommerziell|nur für nicht", attr["_nutzungsrecht"], re.I):
                        attr["_lizenz"] = "nur nicht kommerziell"
                    yield plan_id, attr, ET.tostring(geom, encoding="unicode")

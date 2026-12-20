"""Bebauungspläne der Städte Norderstedt und Elmshorn, die im landesweiten Dienst (siehe xplan) fehlen.

Norderstedt hat einen eigenen Dienst, die Planurkunden liegen im Open-Data-Portal des Landes. Elmshorn legt dort je Plan
einen Eintrag mit Umring und Planzeichnung ab; Name und Datum stehen nur in der Beschreibung des Eintrags.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from . import bplan_by
from .bplan_by import Plan, Stelle, _datum, _wfs

NORDERSTEDT = "https://geoservice.norderstedt.de/geoserver/bpl/ows"
KATALOG = "https://opendata.schleswig-holstein.de/api/3/action/package_search"
QUELLENANGABE = "Stadt Norderstedt, dl-de/by-2.0; Stadt Elmshorn, CC BY 4.0"
FREI = re.compile(r"/(cc-by/4\.0|dl-by-de/2\.0|dl-zero-de/2\.0|cc-zero.*)$")  # einzelne Einträge stehen unter CC BY-ND
NORDERSTEDT_ARTEN = {"bplan_34": "Innenbereichssatzung", "bplan_35": "Außenbereichssatzung", "bplan_tx": "Bebauungsplan (textliche Änderung)"}


def _eintraege(client: httpx.Client, stadt: str) -> list[dict]:
    r = client.get(KATALOG, params={"q": f"organization:{stadt}", "rows": 1000})
    r.raise_for_status()
    d = r.json()["result"]
    if d["count"] != len(d["results"]):
        raise RuntimeError(f"nur {len(d['results'])} von {d['count']} Einträgen erhalten")
    return [p for p in d["results"] if FREI.search(p.get("license_id") or "")]


def _norderstedt_holen(client: httpx.Client) -> list[dict]:
    features = bplan_by._abruf(client, Stelle(NORDERSTEDT, _wfs("bpl:bplan_gesamt", outputFormat="application/json"), 25832, _norderstedt))
    urkunden = {r["url"].rsplit("/", 1)[-1]: r["url"] for p in _eintraege(client, "norderstedt") for r in p["resources"]}
    for f in features:
        f["properties"]["_urkunde"] = urkunden.get(f["properties"].get("dok_plan"))
    return features


def _elmshorn_plaene(client: httpx.Client) -> list[tuple[dict, str]]:
    """(Eintrag, Adresse des Umrings) je Plan. Einige ältere Pläne haben keinen Umring als GeoJSON."""
    return [(p, umring) for p in _eintraege(client, "elmshorn") if p["title"].startswith("B-Plan - ")
            if (umring := next((r["url"] for r in p["resources"] if r["url"].endswith(".geojson")), None))]


def _elmshorn_holen(client: httpx.Client) -> list[dict]:
    def einer(eintrag: tuple[dict, str]) -> list[dict]:
        p, umring = eintrag
        m = re.match(r"(.*?)\s*Rechtswirksam seit:\s*([\d.]+)", p.get("notes") or "", re.S)
        zeichnung = next((r["url"] for r in p["resources"] if re.search(r"_x?Ps?\.pdf$", r["url"])), None)
        attr = {"kennung": p["title"].removeprefix("B-Plan - "), "_titel": m[1] if m else None, "_tag": m[2] if m else None, "_urkunde": zeichnung}
        return [{**f, "properties": attr} for f in bplan_by._abruf(client, Stelle(umring, {}, 4326, _elmshorn))]

    with ThreadPoolExecutor(6) as pool:
        return [f for teil in pool.map(einer, _elmshorn_plaene(client)) for f in teil]


def _norderstedt(features: list[dict]) -> Iterator[Plan]:
    for f in features:
        p = f["properties"]
        name = p.get("bezeich") or p["name"]
        yield p["name"], {
            **{k: p.get(k) for k in ("alt_name", "ortsteil", "bemerkung1", "vertrag", "layer", "stand", "vstand")},
            "name": name.replace("Bebaungsplan", "Bebauungsplan"), "gemeinde": "[Gemeinde: Norderstedt]",
            "planArtWert": NORDERSTEDT_ARTEN.get(p.get("layer"), "BPlan"), "beschreibung": p.get("ortsteil"),
            "inkrafttretensDatum": _datum(p.get("datum")) if p.get("stand") == "Rechtskraft" else None,
            "_stand": "festgesetzt" if p.get("stand") == "Rechtskraft" else "im_verfahren", "_dokument": p.get("_urkunde")}, f["geometry"]


def _elmshorn(features: list[dict]) -> Iterator[Plan]:
    plaene: dict[str, tuple[dict, list]] = {}
    for f in features:
        p = f["properties"]
        titel = re.sub(r"^.*Stadt Elmshorn:\s*|[.,]$", "", p.get("_titel") or "")
        plaene.setdefault(p["kennung"], ({
            "name": " ".join(x for x in (p["kennung"], titel) if x), "gemeinde": "[Gemeinde: Elmshorn]", "planArtWert": "BPlan",
            "inkrafttretensDatum": _datum(p.get("_tag")), "_stand": "festgesetzt", "_dokument": p.get("_urkunde")}, []))[1].append(f["geometry"])
    for kennung, (attr, flaechen) in plaene.items():
        yield kennung, attr, {"type": "GeometryCollection", "geometries": flaechen}


STELLEN = {
    "norderstedt": Stelle(NORDERSTEDT, {}, 25832, _norderstedt, holen=_norderstedt_holen),
    "elmshorn": Stelle(KATALOG, {}, 4326, _elmshorn, holen=_elmshorn_holen),
}


def anzahl_online(client: httpx.Client) -> int:
    r = client.get(NORDERSTEDT, params=_wfs("bpl:bplan_gesamt", resultType="hits"))
    r.raise_for_status()
    return int(re.search(r'numberMatched="(\d+)"', r.text)[1]) + len(_elmshorn_plaene(client))


def herunterladen(basis: Path) -> dict:
    return bplan_by.herunterladen(basis, STELLEN, gleichzeitig=2, ausfaelle=2, anzahl=anzahl_online)


def features_lesen(basis: Path) -> Iterator[tuple[str, dict, str]]:
    """Abrufe des Landesdienstes aus der Zeit vor diesen beiden Quellen bleiben lesbar."""
    if (basis / "meta.json").exists():
        yield from bplan_by.features_lesen(basis, STELLEN)

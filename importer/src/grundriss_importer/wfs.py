"""Seitenweiser Download aus einem WFS 2.0 (GeoServer) als GeoJSON, abgelegt als Rohdaten.

Jede Seite wird als seite_NNNNN.geojson.gz (bzw. .gml.gz) gespeichert. Ein abgebrochener Download
setzt beim nächsten Aufruf an der ersten fehlenden Seite fort.
"""

from __future__ import annotations

import gzip
import re
import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import httpx

USER_AGENT = "grundriss-importer/0.1 (+https://github.com/ymichel/Grundriss)"


@dataclass(frozen=True)
class WfsQuelle:
    url: str
    typename: str
    sort_by: str | None     # eindeutiges Feld für stabiles Paging (None: Dienst kann nicht sortieren)
    srs: str = "urn:ogc:def:crs:EPSG::25833"
    seitengroesse: int = 10_000
    format: str = "json"    # "json" (GeoJSON) oder "gml" (Dienst ohne GeoJSON)
    json_typ: str = "application/json"  # manche Dienste (deegree) kennen nur application/geo+json
    filter: str | None = None   # fes:Filter, z. B. nur ein Jahrgang

    @property
    def endung(self) -> str:
        return "geojson.gz" if self.format == "json" else "gml.gz"


def _params(q: WfsQuelle, **extra: str | int) -> dict[str, str | int]:
    return {
        "SERVICE": "WFS",
        "VERSION": "2.0.0",
        "REQUEST": "GetFeature",
        "TYPENAMES": q.typename,
        "SRSNAME": q.srs,
        **({"FILTER": q.filter} if q.filter else {}),
        **extra,
    }


def _get(client: httpx.Client, url: str, params: dict, versuche: int = 5) -> httpx.Response:
    for versuch in range(1, versuche + 1):
        try:
            r = client.get(url, params=params)
            r.raise_for_status()
            return r
        except (httpx.HTTPError, httpx.TimeoutException) as fehler:
            if versuch == versuche:
                raise
            warte = 2 ** versuch
            print(f"  Fehler ({fehler}), neuer Versuch in {warte} s …", flush=True)
            time.sleep(warte)
    raise AssertionError("unerreichbar")


def anzahl_treffer(client: httpx.Client, q: WfsQuelle) -> int:
    r = _get(client, q.url, _params(q, RESULTTYPE="hits"))
    marker = 'numberMatched="'
    start = r.text.index(marker) + len(marker)
    return int(r.text[start : r.text.index('"', start)])


def herunterladen(q: WfsQuelle, ziel: Path, limit: int | None = None) -> dict:
    """Lädt alle Objekte seitenweise nach `ziel`. Gibt die Metadaten zurück (auch als meta.json).

    Ein Ordner gehört zu genau einem Abruf. Fehlen Seiten, werden nur diese nachgeladen,
    aber nur wenn die Quelle noch gleich viele Objekte meldet; sonst beginnt der Abruf neu.
    """
    ziel.mkdir(parents=True, exist_ok=True)
    meta_datei = ziel / "meta.json"
    with httpx.Client(timeout=300, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        gesamt = anzahl_treffer(client, q)
        soll = min(gesamt, limit) if limit else gesamt
        seiten = -(-soll // q.seitengroesse)

        if meta_datei.exists():
            meta = json.loads(meta_datei.read_text(encoding="utf-8"))
            if (meta["anzahl_quelle"], meta["anzahl_geladen"], meta["seitengroesse"]) != (gesamt, soll, q.seitengroesse):
                # Seiten verschiedener Stände passen nicht zusammen
                print(f"Die Quelle hat sich seit dem Beginn des Abrufs geändert ({meta['anzahl_quelle']} -> {gesamt} Objekte), "
                      "der Download beginnt neu", flush=True)
                for alt in ziel.glob("seite_*"):
                    alt.unlink()
                meta_datei.unlink()
        if not meta_datei.exists():
            meta = {
                "url": q.url,
                "typename": q.typename,
                "srs": q.srs,
                "sort_by": q.sort_by,
                "seitengroesse": q.seitengroesse,
                "anzahl_quelle": gesamt,
                "anzahl_geladen": soll,
                "vollstaendig": soll == gesamt,
                "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            meta_datei.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

        print(f"{q.typename}: {gesamt} Objekte in der Quelle, lade {soll} in {seiten} Seiten nach {ziel}")
        for nr in range(seiten):
            datei = ziel / f"seite_{nr:05d}.{q.endung}"
            if datei.exists():
                continue
            start = nr * q.seitengroesse
            count = min(q.seitengroesse, soll - start)
            t0 = time.monotonic()
            extra: dict = {"STARTINDEX": start, "COUNT": count}
            if q.sort_by:
                extra["SORTBY"] = q.sort_by
            if q.format == "json":
                extra["OUTPUTFORMAT"] = q.json_typ
            # Manche Dienste (Rheinland-Pfalz) liefern unter Last einzelne Seiten leer, mit Status 200: wiederholen
            for versuch in range(1, 7):
                r = _get(client, q.url, _params(q, **extra))
                if q.format == "json":
                    n = len(r.json().get("features", []))
                else:
                    # Gezählt wird, was wirklich kam: manche Server (Hamburg) melden immer numberReturned="0"
                    n = len(re.findall(rb"<(?:\w+:)?member[\s>]", r.content))
                if n == count:
                    break
                if versuch == 6:
                    raise RuntimeError(f"Seite {nr}: {n} statt {count} Objekte erhalten. Antwort: {r.text[:300]!r}")
                print(f"  Seite {nr + 1}: {n} statt {count} Objekte, neuer Versuch in {15 * versuch} s …", flush=True)
                time.sleep(15 * versuch)
            tmp = datei.with_suffix(".tmp")
            with gzip.open(tmp, "wb", compresslevel=5) as f:
                f.write(r.content)
            tmp.rename(datei)
            print(f"  Seite {nr + 1}/{seiten}: {n} Objekte, {time.monotonic() - t0:.1f} s", flush=True)
    return meta


def gml_lesen(ordner: Path) -> Iterator[tuple[dict, bytes]]:
    """Liest (Attribute, WKB) aus gespeicherten GML-Seiten mit flachen Objekten (z. B. ALKIS vereinfacht).

    GDAL leitet die Feldtypen je Seite ab; ganzzahlige Gleitkommawerte (Nenner 1.0) werden
    deshalb wieder zu Ganzzahlen, damit sie als Text nicht '1.0' heißen.
    """
    import pyogrio

    pyogrio.set_gdal_config_options({"CPL_VSIL_GZIP_WRITE_PROPERTIES": "NO", "GML_SKIP_RESOLVE_ELEMS": "ALL"})
    dateien = sorted(ordner.glob("seite_*.gml.gz"))
    if not dateien:
        raise FileNotFoundError(f"Keine GML-Seiten in {ordner}")
    for nr, datei in enumerate(dateien, 1):
        with gzip.open(datei) as f:
            if b'numberReturned="0"' in f.read(5000):  # z. B. ein gemeindefreies Gebiet; GDAL findet dann keine Ebene
                continue
        meta, _, geometrien, felder = pyogrio.raw.read(f"/vsigzip/{datei}", WRITE_GFS="NO")
        namen = list(meta["fields"])
        for i, wkb in enumerate(geometrien):
            attr = {}
            for j, name in enumerate(namen):
                w = felder[j][i]
                w = w.item() if hasattr(w, "item") else w
                if isinstance(w, date):  # auch datetime; GDAL erkennt Datumsfelder je nach Dienst (z. B. Thüringen)
                    w = w.isoformat()
                elif isinstance(w, float):
                    w = None if w != w else (int(w) if w.is_integer() and name != "flaeche" else w)
                attr[name] = w
            yield attr, wkb
        if nr % 50 == 0:
            print(f"  {nr}/{len(dateien)} Seiten gelesen", flush=True)


def features_lesen(ordner: Path) -> Iterator[dict]:
    """Liest alle Features aus den gespeicherten Seiten eines Rohdaten-Ordners."""
    dateien = sorted(ordner.glob("seite_*.geojson.gz"))
    if not dateien:
        raise FileNotFoundError(f"Keine Rohdaten in {ordner}")
    for datei in dateien:
        with gzip.open(datei, "rb") as f:
            yield from json.load(f)["features"]

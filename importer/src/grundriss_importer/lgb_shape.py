"""Download der AdV-ALKIS-Shape-Pakete des LGB Brandenburg (je Landkreis eine ZIP-Datei).

Quelle: https://data.geobasis-bb.de/geobasis/daten/alkis/Vektordaten/shape/
Lizenz: Datenlizenz Deutschland Namensnennung 2.0, Bereitsteller GeoBasis-DE/LGB.

Der Ordner wird nach dem Datenstand benannt (Last-Modified der Pakete), nicht nach dem Abruftag.
Ein erneuter Abruf ohne neue Daten landet so im selben Ordner und lädt nichts nach.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx
import pyogrio

from .wfs import USER_AGENT

BASIS_URL = "https://data.geobasis-bb.de/geobasis/daten/alkis/Vektordaten/shape/"
QUELLENANGABE = "GeoBasis-DE/LGB, dl-de/by-2.0 (www.govdata.de/dl-de/by-2-0)"


def pakete(client: httpx.Client) -> dict[str, dict]:
    """Kreiskürzel -> {url, groesse, stand} für alle Pakete im Verzeichnis."""
    r = client.get(BASIS_URL)
    r.raise_for_status()
    kuerzel = sorted(set(re.findall(r'href="alkis_shape_([a-z]+)\.zip"', r.text)))
    if not kuerzel:
        raise RuntimeError(f"Keine Pakete unter {BASIS_URL} gefunden")
    ergebnis = {}
    for k in kuerzel:
        url = f"{BASIS_URL}alkis_shape_{k}.zip"
        h = client.head(url)
        h.raise_for_status()
        ergebnis[k] = {
            "url": url,
            "groesse": int(h.headers["content-length"]),
            "stand": parsedate_to_datetime(h.headers["last-modified"]).date().isoformat(),
        }
    return ergebnis


def herunterladen(basis: Path, kreise: list[str] | None = None) -> tuple[Path, dict]:
    """Lädt die Pakete nach basis/<Stand>[_kreise-…]/. Gibt Ordner und Metadaten zurück."""
    with httpx.Client(timeout=600, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        alle = pakete(client)
        if kreise:
            unbekannt = set(kreise) - set(alle)
            if unbekannt:
                raise SystemExit(f"Unbekannte Kreise: {', '.join(sorted(unbekannt))}. Verfügbar: {', '.join(alle)}")
            auswahl = {k: alle[k] for k in kreise}
        else:
            auswahl = alle

        stand = max(p["stand"] for p in auswahl.values())
        staende = {p["stand"] for p in auswahl.values()}
        ordner = basis / (stand + (f"_kreise-{'-'.join(sorted(auswahl))}" if kreise else ""))
        ordner.mkdir(parents=True, exist_ok=True)
        gesamt_mb = sum(p["groesse"] for p in auswahl.values()) / 1e6
        print(f"LGB ALKIS-Shape: {len(auswahl)} Pakete, {gesamt_mb:.0f} MB, Stand {', '.join(sorted(staende))} -> {ordner}")

        for k, p in auswahl.items():
            datei = ordner / f"alkis_shape_{k}.zip"
            if datei.exists() and datei.stat().st_size == p["groesse"]:
                continue
            tmp = datei.with_suffix(".tmp")
            with client.stream("GET", p["url"]) as r, tmp.open("wb") as f:
                r.raise_for_status()
                for block in r.iter_bytes(1 << 20):
                    f.write(block)
            if tmp.stat().st_size != p["groesse"]:
                raise RuntimeError(f"{p['url']}: Größe stimmt nicht")
            tmp.rename(datei)
            print(f"  {k}: {p['groesse'] / 1e6:.0f} MB geladen", flush=True)

    meta_datei = ordner / "meta.json"
    if meta_datei.exists():
        meta = json.loads(meta_datei.read_text(encoding="utf-8"))
        if meta["pakete"] != auswahl:
            raise RuntimeError(f"{ordner} gehört zu einem anderen Datenstand. Bitte einen neuen Ordner nehmen.")
    else:
        meta = {
            "url": BASIS_URL,
            "pakete": auswahl,
            "stand": stand,
            "vollstaendig": not kreise,
            "quellenangabe": QUELLENANGABE,
            "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        meta_datei.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return ordner, meta


def neuester_ordner(basis: Path) -> Path:
    """Jüngster vollständiger Datenstand (Ordnername = Stand der Pakete)."""
    ordner = sorted(p.parent for p in basis.glob("20??-??-??/meta.json"))
    if not ordner:
        raise FileNotFoundError(f"Keine Pakete in {basis}")
    return ordner[-1]


def flurstuecke_lesen(ordner: Path) -> Iterator[tuple[dict, bytes]]:
    """Liefert (Attribute, WKB) aller Flurstücke aus allen Paketen eines Ordners."""
    dateien = sorted(ordner.glob("alkis_shape_*.zip"))
    if not dateien:
        raise FileNotFoundError(f"Keine Pakete in {ordner}")
    for datei in dateien:
        pfad = f"/vsizip/{datei}/Flurstueck.shp"
        info = pyogrio.read_info(pfad)
        if info["crs"] != "EPSG:25833":
            raise RuntimeError(f"{datei.name}: unerwartetes Koordinatensystem {info['crs']}")
        meta, _, geometrien, felder = pyogrio.raw.read(pfad, encoding="UTF-8")
        namen = list(meta["fields"])
        for i, wkb in enumerate(geometrien):
            attr = {n: (None if felder[j][i] is None else _plain(felder[j][i])) for j, n in enumerate(namen)}
            attr["_paket"] = datei.stem.removeprefix("alkis_shape_")
            yield attr, wkb
        print(f"  {datei.name}: {len(geometrien)} Flurstücke gelesen", flush=True)


def _plain(wert):
    # numpy-Typen in normale Python-Werte für JSON
    wert = wert.item() if hasattr(wert, "item") else wert
    return None if isinstance(wert, float) and wert != wert else wert  # NaN -> None

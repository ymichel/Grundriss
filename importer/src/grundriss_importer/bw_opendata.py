"""Open GeoData Portal Baden-Württemberg (LGL), dl-de/by-2.0: Paketlisten, Flurstücke und Adressen.

Das Portal hat kein Verzeichnis. Die Adressen der Pakete stehen als Attribut an den Flächen der
Auswahlkarte (Vektorkacheln); in Zoomstufe 7 reichen vier Kacheln für das ganze Land.

Flurstücke: je Gemarkung ein ZIP mit Shapefiles (rund 3.400 Pakete, zusammen etwa 14 GB), viermal im Jahr neu.
Gespeichert wird nur die Ebene „flurstueck“, der Rest (Präsentation, Grenzpunkte, …) wird nicht gebraucht.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
import time
import urllib.parse
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import TypeVar

import httpx

from .wfs import USER_AGENT

T = TypeVar("T")
BASIS_URL = "https://opengeodata.lgl-bw.de"
QUELLENANGABE = "Datenquelle: LGL, www.lgl-bw.de, dl-de/by-2-0, Daten bearbeitet"
KARTENKACHELN = [(7, x, y) for x in (66, 67) for y in (43, 44)]  # decken das Land vollständig ab
GLEICHZEITIG = 3  # bei mehr Verbindungen bricht der Server ab
ADRESSEN_URL = BASIS_URL + "/data/hk/hk_bw.zip"
ADRESSEN_DATEI = "adressen-bw.txt"
FLURSTUECKE = re.compile(r'"(/data/alkis/ALKIS-oE_(\d+)_(?:[^"\\]|\\.)*_shp\.zip)"')


def _wiederholt(abruf: Callable[[], T]) -> T:
    """Der Server trennt öfter Verbindungen: bis zu fünf Versuche mit wachsender Pause."""
    for versuch in range(1, 6):
        try:
            return abruf()
        except (httpx.HTTPError, zipfile.BadZipFile):
            if versuch == 5:
                raise
            time.sleep(2 ** versuch)
    raise AssertionError("unerreichbar")


def _rohinhalt(client: httpx.Client, url: str) -> bytes:
    """Der Server meldet die Kacheln als gzip, auch wenn sie es nicht sind: deshalb selbst entpacken."""
    with client.stream("GET", url) as r:
        r.raise_for_status()
        inhalt = b"".join(r.iter_raw())
    return gzip.decompress(inhalt) if inhalt[:2] == b"\x1f\x8b" else inhalt


def _stand(client: httpx.Client, url: str) -> str:
    r = client.head(url)
    r.raise_for_status()
    return parsedate_to_datetime(r.headers["last-modified"]).date().isoformat()


def pfade(kachel: bytes, muster: re.Pattern) -> dict[str, str]:
    """Schlüssel (zweite Gruppe des Musters) -> Pfad. Umlaute stehen als JSON-Escape in den Kacheln."""
    return {schluessel: json.loads(f'"{pfad}"') for pfad, schluessel in muster.findall(kachel.decode("utf-8", "replace"))}


def paketliste(client: httpx.Client, ebene: str, muster: re.Pattern) -> dict[str, dict]:
    """Schlüssel -> {url, stand}. Alle Pakete eines Produkts erscheinen zusammen, der Stand kommt aus einer Stichprobe."""
    gefunden: dict[str, str] = {}
    for z, x, y in KARTENKACHELN:
        gefunden |= pfade(_wiederholt(lambda: _rohinhalt(client, f"{BASIS_URL}/tiles/vts/{ebene}/{z}/{x}/{y}.pbf")), muster)
    if not gefunden:
        raise RuntimeError(f"Keine Pakete in der Auswahlkarte „{ebene}“ gefunden (Aufbau geändert?)")
    urls = {k: BASIS_URL + urllib.parse.quote(p) for k, p in sorted(gefunden.items())}
    staende = []
    for url in list(urls.values())[:: max(1, len(urls) // 5)]:
        staende.append(_wiederholt(lambda u=url: _stand(client, u)))
    return {k: {"url": u, "stand": max(staende)} for k, u in urls.items()}


def nur_flurstuecke(paket: bytes) -> bytes:
    """Kleineres ZIP nur mit der Ebene „flurstueck“."""
    ziel = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(paket)) as alt, zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as neu:
        namen = [n for n in alt.namelist() if Path(n).stem == "flurstueck"]
        if not {"flurstueck.shp", "flurstueck.dbf", "flurstueck.shx"} <= {Path(n).name for n in namen}:
            raise RuntimeError(f"Paket ohne Ebene „flurstueck“: {alt.namelist()[:10]}")
        for n in namen:
            neu.writestr(Path(n).name, alt.read(n))
    return ziel.getvalue()


def herunterladen(basis: Path, limit: int | None = None) -> tuple[Path, dict]:
    """Lädt nach basis/<Stand>/. Ein abgebrochener Abruf setzt bei den fehlenden Gemarkungen fort."""
    with httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        alle = paketliste(client, "Gemarkungen", FLURSTUECKE)
        auswahl = dict(list(alle.items())[:limit]) if limit else alle
        stand = max(p["stand"] for p in auswahl.values())
        ordner = basis / (stand + (f"_test-{limit}" if limit else ""))
        ordner.mkdir(parents=True, exist_ok=True)
        fehlend = [(k, p["url"]) for k, p in auswahl.items() if not (ordner / f"{k}.zip").exists()]
        print(f"Flurstücke BW: {len(auswahl)} Gemarkungen, {len(fehlend)} zu laden, Stand {stand} -> {ordner}", flush=True)

        def eine(paar: tuple[str, str]) -> None:
            schluessel, url = paar

            def laden() -> bytes:
                r = client.get(url)
                r.raise_for_status()
                return nur_flurstuecke(r.content)

            inhalt = _wiederholt(laden)
            tmp = ordner / f"{schluessel}.tmp"
            tmp.write_bytes(inhalt)
            tmp.rename(ordner / f"{schluessel}.zip")

        with ThreadPoolExecutor(max_workers=GLEICHZEITIG) as pool:
            try:
                for i, _ in enumerate(pool.map(eine, fehlend), 1):
                    if i % 100 == 0 or i == len(fehlend):
                        print(f"  {i}/{len(fehlend)} Gemarkungen geladen", flush=True)
            except BaseException:
                pool.shutdown(wait=False, cancel_futures=True)
                raise
    meta = {"url": BASIS_URL + "/data/alkis/", "gemarkungen": len(auswahl), "stand": stand, "vollstaendig": not limit,
            "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (ordner / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return ordner, meta


def adressen_herunterladen(basis: Path) -> None:
    """Amtliche Hauskoordinaten des Landes (ein ZIP, rund 75 MB), Ordner nach dem Änderungsdatum der Datei."""
    with httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        stand = _wiederholt(lambda: _stand(client, ADRESSEN_URL))
        ordner = basis / stand
        if (ordner / "meta.json").exists():
            print(f"Adressen BW: Stand {stand} liegt schon vor", flush=True)
            return
        ordner.mkdir(parents=True, exist_ok=True)
        tmp = ordner / "hk_bw.tmp"

        def laden() -> None:
            with client.stream("GET", ADRESSEN_URL) as r, tmp.open("wb") as datei:
                r.raise_for_status()
                for stueck in r.iter_bytes(1 << 20):
                    datei.write(stueck)
            with zipfile.ZipFile(tmp) as z:
                z.getinfo(ADRESSEN_DATEI)

        _wiederholt(laden)
        tmp.rename(ordner / "hk_bw.zip")
    meta = {"url": ADRESSEN_URL, "stand": stand, "abgerufen": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (ordner / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"Adressen BW: Stand {stand} -> {ordner}", flush=True)


def hausnummer(nummer: str, zusatz: str) -> str:
    """'13' + 'a' -> '13a', '13' + '1' -> '13/1' (in Baden-Württemberg üblich)."""
    return f"{nummer}/{zusatz}" if zusatz[:1].isdigit() else nummer + zusatz


def adressen_lesen(ordner: Path) -> Iterator[tuple[str, str, str, str, str]]:
    """Straße, Hausnummer, Gemeinde, Ost- und Nordwert (EPSG:25832)."""
    with zipfile.ZipFile(ordner / "hk_bw.zip") as z, z.open(ADRESSEN_DATEI) as roh:
        zeilen = csv.DictReader(io.TextIOWrapper(roh, encoding="utf-8"), delimiter=";", quoting=csv.QUOTE_NONE)
        fehlend = {"str", "hnr", "adz", "gmd", "zone", "ostwert", "nordwert"} - set(zeilen.fieldnames or [])
        if fehlend:
            raise RuntimeError(f"Hauskoordinaten BW: Felder fehlen: {sorted(fehlend)}")
        for a in zeilen:
            if a["zone"] != "32":
                raise RuntimeError(f"Hauskoordinaten BW: unerwartete Zone {a['zone']}")
            if a["str"]:
                yield a["str"], hausnummer(a["hnr"], a["adz"]), a["gmd"], a["ostwert"], a["nordwert"]


def flurstuecke_lesen(ordner: Path) -> Iterator[tuple[dict, bytes]]:
    import pyogrio

    from .lgb_shape import _plain

    dateien = sorted(ordner.glob("*.zip"))
    if not dateien:
        raise FileNotFoundError(f"Keine Pakete in {ordner}")
    for nr, datei in enumerate(dateien, 1):
        pfad = f"/vsizip/{datei}/flurstueck.shp"
        info = pyogrio.read_info(pfad)
        if info["crs"] != "EPSG:25832":
            raise RuntimeError(f"{datei.name}: unerwartetes Koordinatensystem {info['crs']}")
        meta, _, geometrien, felder = pyogrio.raw.read(pfad)  # Zeichensatz steht in der .cpg-Datei
        namen = list(meta["fields"])
        for i, wkb in enumerate(geometrien):
            yield {n: _plain(felder[j][i]) for j, n in enumerate(namen)}, wkb
        if nr % 200 == 0:
            print(f"  {nr}/{len(dateien)} Gemarkungen gelesen", flush=True)

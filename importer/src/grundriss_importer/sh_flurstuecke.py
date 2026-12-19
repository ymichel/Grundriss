"""Flurstücke Schleswig-Holstein: ALKIS vereinfacht, aber nur über gespeicherte Abfragen.

Der Dienst lehnt freie Abfragen ab und kennt kein Paging: Abgerufen wird je Gemeinde. Die Gemeindeschlüssel
stehen in den Namen der gespeicherten Abfragen. Lübeck oder Kiel brauchen mehrere Minuten (rund 200
Flurstücke je Sekunde). Ein abgebrochener Abruf setzt bei den fehlenden Gemeinden fort.
"""

from __future__ import annotations

import gzip
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .wfs import USER_AGENT, _get

URL = "https://service.gdi-sh.de/WFS_SH_ALKIS_vereinf_OpenGBD"
WFS = {"SERVICE": "WFS", "VERSION": "2.0.0"}


def gemeinden(client: httpx.Client) -> list[str]:
    text = _get(client, URL, {**WFS, "REQUEST": "DescribeStoredQueries"}).text
    schluessel = sorted(set(re.findall(r'"GetNutzungFromGem(\d{8})"', text)))
    if len(schluessel) < 1000:
        raise RuntimeError(f"Nur {len(schluessel)} Gemeinden in den gespeicherten Abfragen gefunden (Aufbau geändert?)")
    return schluessel


def anzahl_pruefen(gml: bytes) -> int:
    """Zahl der Flurstücke; Fehler, wenn die Antwort unvollständig ist."""
    gemeldet = re.search(rb'numberReturned="(\d+)"', gml[:5000])
    ist = len(re.findall(rb"<wfs:member[\s>]", gml))
    # Gemeindefreie Gebiete können leer sein: dann schließt sich das Wurzelelement selbst
    vollstaendig = gml.rstrip().endswith(b"FeatureCollection>" if ist else (b"FeatureCollection>", b"/>"))
    if not gemeldet or int(gemeldet.group(1)) != ist or not vollstaendig:
        raise RuntimeError(f"unvollständige Antwort: {ist} Flurstücke, gemeldet {gemeldet and gemeldet.group(1).decode()}, {gml[:200]!r}")
    return ist


def herunterladen(ordner: Path, limit: int | None = None) -> dict:
    """Je Gemeinde eine Datei seite_<Schlüssel>.gml.gz; `limit` lädt nur so viele Gemeinden."""
    ordner.mkdir(parents=True, exist_ok=True)
    abgerufen = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with httpx.Client(timeout=600, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client:
        alle = gemeinden(client)
        auswahl = alle[:limit] if limit else alle
        print(f"Flurstücke SH: {len(auswahl)} Gemeinden nach {ordner}", flush=True)

        def eine(ags: str) -> int:
            datei = ordner / f"seite_{ags}.gml.gz"
            if datei.exists():
                with gzip.open(datei) as f:
                    return int(re.search(rb'numberReturned="(\d+)"', f.read(5000)).group(1))
            for versuch in range(1, 5):
                try:
                    gml = _get(client, URL, {**WFS, "REQUEST": "GetFeature", "STOREDQUERY_ID": "GetFlstByGemeinde",
                                             "gemeindeschluessel": ags}).content
                    n = anzahl_pruefen(gml)
                    break
                except RuntimeError as fehler:
                    if versuch == 4:
                        raise RuntimeError(f"Gemeinde {ags}: {fehler}") from fehler
                    time.sleep(15 * versuch)
            tmp = datei.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(gml, 5))
            tmp.rename(datei)
            return n

        summe = 0
        with ThreadPoolExecutor(max_workers=4) as pool:
            try:
                for i, n in enumerate(pool.map(eine, auswahl), 1):
                    summe += n
                    if i % 50 == 0 or i == len(auswahl):
                        print(f"  {i}/{len(auswahl)} Gemeinden, {summe} Flurstücke", flush=True)
                    if n == 0:
                        print(f"  {auswahl[i - 1]}: keine Flurstücke im Dienst", flush=True)
            except BaseException:
                pool.shutdown(wait=False, cancel_futures=True)
                raise
    meta = {"url": URL, "anzahl_quelle": summe, "anzahl_geladen": summe, "gemeinden": len(auswahl),
            "vollstaendig": len(auswahl) == len(alle), "abgerufen": abgerufen}
    (ordner / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta

"""Prüft, ob online ein neuerer Datenbestand vorliegt als lokal geladen – ohne Komplett-Download.

Je nach Quelle mit unterschiedlicher Sicherheit:
- Datum: Atom-Feed, Verzeichnisliste, Last-Modified oder Erstellungsdatum der Pakete (sicher)
- Stichtag: gibt es online einen jüngeren BRW-Jahrgang (sicher)
- Anzahl: WFS ohne Datenstand; eine geänderte Objektanzahl zeigt eine Fortführung an, eine gleiche
  Anzahl schließt Änderungen aber nicht aus (Schätzung)
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import httpx
import psycopg

from . import alkis_flurstuecke, boris, bplan, bplan_bw, bplan_by, bplan_ni, bplan_nw, bplan_rp, bplan_sh, bplan_sl, bplan_sn, bplan_th, bw_opendata, lgb_shape, lod2, wfs, xplan
from .wfs import USER_AGENT, WfsQuelle


@dataclass
class Befund:
    ergebnis: str          # neuer | aktuell | unbekannt | fehler
    online: str | None
    lokal: str | None
    methode: str


def _zahl(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _hits(client: httpx.Client, url: str, typename: str) -> int:
    return wfs.anzahl_treffer(client, WfsQuelle(url=url, typename=typename, sort_by=None))


def _anzahl(online: int, lokal: int | None) -> Befund:
    methode = "Objektanzahl im Dienst (Schätzung: gleiche Anzahl schließt Änderungen nicht aus)"
    if lokal is None:
        return Befund("unbekannt", f"{_zahl(online)} Objekte", None, methode)
    return Befund("neuer" if online != lokal else "aktuell", f"{_zahl(online)} Objekte", f"{_zahl(lokal)} Objekte", methode)


def _datum(online: str, lokal: str | None, methode: str) -> Befund:
    if not lokal:
        return Befund("unbekannt", f"Stand {online}", None, methode)
    return Befund("neuer" if online > lokal else "aktuell", f"Stand {online}", f"Stand {lokal}", methode)


def _roh_meta(lauf: dict) -> dict | None:
    """meta.json des zuletzt importierten Rohdaten-Ordners (fehlt, wenn die Rohdaten gelöscht wurden)."""
    if not lauf.get("rohdaten"):
        return None
    datei = Path(lauf["rohdaten"]) / "meta.json"
    try:
        return json.loads(datei.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def flurstuecke(client: httpx.Client, land: str, lauf: dict) -> Befund:
    if land == "BB":
        pakete = lgb_shape.pakete(client)
        return _datum(max(p["stand"] for p in pakete.values()), str(lauf["stichtag"]),
                      "Änderungsdatum der Kreispakete beim LGB")
    if land == "BW":
        pakete = bw_opendata.paketliste(client, "Gemarkungen", bw_opendata.FLURSTUECKE)
        return _datum(max(p["stand"] for p in pakete.values()), str(lauf["stichtag"]), "Änderungsdatum der Pakete beim LGL")
    if land == "SH":
        return Befund("unbekannt", None, None, "der Dienst nennt keine Gesamtzahl; nur durch neues Laden prüfbar")
    q = alkis_flurstuecke.WFS[land]
    return _anzahl(_hits(client, q.url, q.typename), lauf["anzahl_quelle"])


def bodenrichtwerte(client: httpx.Client, land: str, lauf: dict, jahr_lokal: int | None) -> Befund:
    if land in ("BE", "HE"):
        # Jahrgänge liegen je Jahr in einem eigenen Dienst: gibt es einen jüngeren?
        url = boris.BE_URL if land == "BE" else boris.HE_URL
        methode = "Gibt es online einen jüngeren Jahrgang?"
        if not jahr_lokal:
            return Befund("unbekannt", None, None, methode)
        for jahr in (jahr_lokal + 2, jahr_lokal + 1):
            r = client.get(url.format(jahr=jahr), params={"SERVICE": "WFS", "REQUEST": "GetCapabilities"})
            if r.status_code == 200 and "<Name>" in r.text:
                return Befund("neuer", f"Jahrgang {jahr}", f"Jahrgang {jahr_lokal}", methode)
        return Befund("aktuell", f"Jahrgang {jahr_lokal}", f"Jahrgang {jahr_lokal}", methode)
    if land in ("HH", "NW", "SN", "ST", "TH"):
        methode = "Gibt es online einen jüngeren Jahrgang?"
        neuester = max(boris.angebotene_jahre(client, land, date.today().year + 1))
        return Befund("neuer" if not jahr_lokal or neuester > jahr_lokal else "aktuell", f"Jahrgang {neuester}",
                      f"Jahrgang {jahr_lokal}" if jahr_lokal else None, methode)
    meta = _roh_meta(lauf)
    if land == "MV":
        online = sum(_hits(client, boris.MV_URL, f"boris:{e}") for e in boris.MV_EBENEN)
        return _anzahl(online, sum(t["anzahl_quelle"] for t in meta["teile"].values()) if meta else None)
    if land == "BB":
        online = _hits(client, boris.BB_URL, "br:BR_Bodenrichtwert")
        lokal = meta["teile"]["BR_Bodenrichtwert"]["anzahl_quelle"] if meta else None
        return _anzahl(online, lokal)
    online = wfs.anzahl_treffer(client, boris.hb_quelle()) if land == "HB" else _hits(client, boris.NI_URL, "boris:BR_BodenrichtwertZonal")
    lokal = meta["teile"]["aktuell"]["anzahl_quelle"] if meta else None
    return _anzahl(online, lokal)


def gebaeude(client: httpx.Client, land: str, lauf: dict) -> Befund:
    online = lod2.kachelliste(client, land)
    methode = "Datum und Größe je Kachel bzw. Paket" if land != "BE" else "Datum des Atom-Feeds"
    index_datei = Path(lauf["rohdaten"] or "").parent / "index.json"
    try:
        index = json.loads(index_datei.read_text())
        if land in lod2.STAND_UEBERNEHMEN:
            lod2.STAND_UEBERNEHMEN[land](online, index)
    except (OSError, ValueError):
        return _datum(max(k["stand"] for k in online.values()), str(lauf["stichtag"]), methode)
    geaendert = [n for n, k in online.items() if (k["stand"], k["groesse"]) != tuple((index.get(n) or {}).get(x) for x in ("stand", "groesse"))]
    stand = max(k["stand"] for k in online.values())
    if geaendert:
        return Befund("neuer", f"Stand {stand}, {len(geaendert)} von {len(online)} Kacheln neu oder geändert",
                      f"Stand {max(k['stand'] for k in index.values())}", methode)
    return Befund("aktuell", f"Stand {stand}", f"Stand {stand}", methode)


def bplaene(client: httpx.Client, land: str, lauf: dict) -> Befund:
    if land == "HE":
        return Befund("unbekannt", None, None, "rund 400 einzelne Dienste der Kommunen; nur durch neues Laden prüfbar")
    if land == "BW":
        online, lokal = bplan_bw.groesse_online(client), (_roh_meta(lauf) or {}).get("groesse")
        return Befund("unbekannt" if lokal is None else "neuer" if online != lokal else "aktuell", f"Datei mit {_zahl(online)} Byte",
                      lokal and f"Datei mit {_zahl(lokal)} Byte", "Größe der Datei beim Geoportal Raumordnung")
    if land == "BY":
        return _anzahl(bplan_by.anzahl_online(client), (_roh_meta(lauf) or {}).get("anzahl_quelle"))
    if land == "RP":
        return _anzahl(bplan_rp.anzahl_online(client), (_roh_meta(lauf) or {}).get("anzahl_quelle"))
    if land == "SN":
        return _anzahl(bplan_sn.anzahl_online(client), (_roh_meta(lauf) or {}).get("anzahl_quelle"))
    if land == "NI":
        return _anzahl(bplan_ni.anzahl_online(client), (_roh_meta(lauf) or {}).get("anzahl_quelle"))
    if land == "NW":
        return _anzahl(bplan_nw.anzahl_online(client), (_roh_meta(lauf) or {}).get("anzahl_quelle"))
    if land == "TH":
        return _anzahl(_hits(client, bplan_th.URL, bplan_th.TYP), (_roh_meta(lauf) or {}).get("anzahl_quelle"))
    if land == "SL":
        return _anzahl(bplan_sl.anzahl_online(client), (_roh_meta(lauf) or {}).get("anzahl_quelle"))
    ebenen = xplan.EBENEN if land in bplan.XPLAN else bplan.EBENEN[land]
    online = sum(_hits(client, bplan.URL[land], typ) for typ in ebenen.values())
    basis = Path(lauf["rohdaten"] or "")
    lokal = 0
    for stand in ebenen:
        try:
            lokal += json.loads((basis / stand / "meta.json").read_text())["anzahl_quelle"]
        except (OSError, ValueError, KeyError):
            return _anzahl(online, None)
    if land == "SH" and (staedte := (_roh_meta(lauf) or {}).get("anzahl_quelle")):
        online, lokal = online + bplan_sh.anzahl_online(client), lokal + staedte
    return _anzahl(online, lokal)


def pruefen(conn: psycopg.Connection, nur_land: str | None = None) -> list[tuple[str, str, Befund]]:
    """Prüft alle geladenen Länder und Datenarten und speichert das Ergebnis in meta.online_stand."""
    laeufe = conn.execute(
        """SELECT DISTINCT ON (land, quelle) land, quelle, stichtag, anzahl_quelle, rohdaten
           FROM meta.import_lauf
           WHERE status = 'ok' AND coalesce(bemerkung, '') NOT LIKE '%%entfernt%%'
             AND coalesce(bemerkung, '') NOT LIKE '%%verworfen%%' AND (%(land)s::text IS NULL OR land = %(land)s)
           ORDER BY land, quelle, id DESC""",
        {"land": nur_land},
    ).fetchall()
    jahre = dict(conn.execute(
        "SELECT land, max(extract(year FROM stichtag))::int FROM boris.brw_zone WHERE gueltig_bis IS NULL GROUP BY land"
    ).fetchall())
    aufgaben = []
    for land, quelle, stichtag, anzahl, roh in laeufe:
        lauf = {"stichtag": stichtag, "anzahl_quelle": anzahl, "rohdaten": roh}
        land = land.strip()
        if quelle == "alkis_flurstuecke":
            aufgaben.append((land, quelle, lambda c, l=land, x=lauf: flurstuecke(c, l, x)))
        elif quelle == "boris":
            aufgaben.append((land, quelle, lambda c, l=land, x=lauf: bodenrichtwerte(c, l, x, jahre.get(l))))
        elif quelle == "lod2":
            aufgaben.append((land, quelle, lambda c, l=land, x=lauf: gebaeude(c, l, x)))
        elif quelle == "bplan":
            aufgaben.append((land, quelle, lambda c, l=land, x=lauf: bplaene(c, l, x)))
        # Adressen entstehen aus den Flurstücken bzw. folgen ihnen und werden nicht eigens geprüft

    def eine(aufgabe):
        land, quelle, fn = aufgabe
        try:
            with httpx.Client(timeout=120, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as c:
                return land, quelle, fn(c)
        except Exception as fehler:  # ein Dienst, der gerade nicht antwortet, soll die übrigen nicht aufhalten
            return land, quelle, Befund("fehler", None, None, f"{type(fehler).__name__}: {str(fehler)[:200]}")

    with ThreadPoolExecutor(max_workers=6) as pool:
        ergebnisse = list(pool.map(eine, aufgaben))
    with conn.transaction():
        for land, quelle, b in ergebnisse:
            conn.execute(
                """INSERT INTO meta.online_stand (land, quelle, geprueft, ergebnis, online, lokal, methode)
                   VALUES (%s, %s, now(), %s, %s, %s, %s)
                   ON CONFLICT (land, quelle) DO UPDATE SET geprueft = now(), ergebnis = EXCLUDED.ergebnis,
                     online = EXCLUDED.online, lokal = EXCLUDED.lokal, methode = EXCLUDED.methode""",
                (land, quelle, b.ergebnis, b.online, b.lokal, b.methode),
            )
    return ergebnisse

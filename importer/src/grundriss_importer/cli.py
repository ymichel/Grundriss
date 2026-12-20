"""Kommandozeile: `grundriss migrate`, `grundriss flurstuecke --land BE`."""

from __future__ import annotations

import argparse
import time
from datetime import date
from pathlib import Path

from . import adressen, alkis_flurstuecke, arbeiter, boris, bplan, laender, lod2, online, pruefung
from .config import load_settings
from .db import connect, migrate

SPERRE_IMPORT = 7202


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="grundriss", description="Importer für den Grundstücks-Steckbrief")
    sub = parser.add_subparsers(dest="befehl", required=True)

    sub.add_parser("migrate", help="Datenbankschema anlegen bzw. aktualisieren")

    fs = sub.add_parser("flurstuecke", help="ALKIS-Flurstücke laden und mit der Historie abgleichen")
    fs.add_argument("--land", required=True, choices=alkis_flurstuecke.LAENDER, help="Bundesland")
    fs.add_argument("--rohdaten", type=Path, help="vorhandenen Rohdaten-Ordner verwenden statt herunterzuladen")
    fs.add_argument("--limit", type=int, help="BE: nur die ersten N Objekte laden (zum Testen)")
    fs.add_argument("--kreise", help="BB: nur diese Landkreise, z. B. ff,brb (zum Testen)")
    fs.add_argument("--nur-download", action="store_true", help="nur herunterladen, nicht importieren")
    fs.add_argument("--erzwingen", action="store_true", help="Plausibilitätsprüfungen übergehen")

    bw = sub.add_parser("bodenrichtwerte", help="BORIS-Bodenrichtwerte (alle Stichtage) laden und abgleichen")
    bw.add_argument("--land", required=True, choices=sorted(boris.SPALTEN), help="Bundesland")
    bw.add_argument("--rohdaten", type=Path, help="vorhandenen Rohdaten-Ordner verwenden statt herunterzuladen")
    bw.add_argument("--jahre", help="nur diese Jahrgänge, z. B. 2022,2024 (BE, HE, HH, NW, ST, TH)")
    bw.add_argument("--nur-download", action="store_true", help="nur herunterladen, nicht importieren")
    bw.add_argument("--erzwingen", action="store_true", help="Zonen ohne Geometrie überspringen statt abbrechen")

    ad = sub.add_parser("adressen", help="Adressen für die Suche laden (ersetzt die Adressen des Landes)")
    ad.add_argument("--land", required=True, choices=alkis_flurstuecke.LAENDER, help="Bundesland")

    gb = sub.add_parser("gebaeude", help="3D-Gebäude LoD2 laden und mit der Historie abgleichen")
    gb.add_argument("--land", required=True, choices=["BE", "BB", "BW", "BY", "HB", "HE", "HH", "NW", "NI", "MV", "SN", "RP", "SH", "SL", "ST", "TH"], help="Bundesland")
    gb.add_argument("--limit", type=int, help="nur die ersten N Kacheln (zum Testen)")
    gb.add_argument("--nur-download", action="store_true", help="nur herunterladen, nicht importieren")
    gb.add_argument("--erzwingen", action="store_true", help="Plausibilitätsprüfungen übergehen")

    bp = sub.add_parser("bplaene", help="Bebauungspläne (Geltungsbereiche) laden und abgleichen")
    bp.add_argument("--land", required=True, choices=["BE", "BB", "BW", "BY", "HB", "HE", "HH", "MV", "NI", "NW", "RP", "SH", "SL", "SN", "TH"], help="Bundesland")

    en = sub.add_parser("entfernen", help="Alle Daten eines Landes löschen (Flurstücke, Adressen, Bodenrichtwerte)")
    en.add_argument("--land", required=True, help="Bundesland, z. B. HH")
    en.add_argument("--ja", action="store_true", help="wirklich löschen")
    en.add_argument("--art", choices=list(pruefung.ARTEN), help="nur diese Datenart")
    en.add_argument("--rohdaten", action="store_true", help="auch die heruntergeladenen Rohdaten löschen")
    en.add_argument("--platz", action="store_true", help="Plattenplatz der Datenbank freigeben (sperrt die Tabellen)")
    en.add_argument("--kein-test", action="store_true", help="nicht als Testlauf vermerken")

    op = sub.add_parser("online-pruefen", help="Prüfen, ob online neuere Daten vorliegen (ohne Download)")
    op.add_argument("--land", help="nur dieses Land")

    sub.add_parser("laendergrenzen", help="Landesgrenzen (BKG VG250) für die Übersichtskarte laden")

    pr = sub.add_parser("pruefen", help="Kennzahlen eines Landes ausgeben (nach einem Testlauf)")
    pr.add_argument("--land", required=True, help="Bundesland, z. B. HH")

    for p in (fs, bw, ad, gb, bp):
        p.add_argument("--datum", type=date.fromisoformat, default=date.today(),
                       help="Tag des Abrufs (Name des Rohdaten-Ordners); zum Fortsetzen eines älteren Downloads")
        p.add_argument("--nur-import", action="store_true", help="schon heruntergeladene Rohdaten importieren, ohne Netz")
    for p in (ad, bp):
        p.add_argument("--nur-download", action="store_true", help="nur herunterladen, nicht importieren")
    sub.add_parser("arbeiter", help="Warteschlange der Daten-Seite abarbeiten (endet, wenn nichts mehr wartet)")

    args = parser.parse_args(argv)
    settings = load_settings()

    with connect(settings.dsn) as conn:
        neu = migrate(conn)
        if neu:
            print("Migrationen angewendet:", ", ".join(neu))
        if args.befehl == "migrate":
            if not neu:
                print("Schema ist aktuell.")
            return

        if args.befehl == "arbeiter":
            arbeiter.starten(conn, settings.data_dir)
            return

        # Importe teilen sich die Staging-Tabellen: immer nur einer, auch wenn einer von Hand gestartet wird
        if args.befehl in ("flurstuecke", "bodenrichtwerte", "gebaeude", "bplaene", "adressen", "entfernen") \
                and not getattr(args, "nur_download", False):
            if not conn.execute("SELECT pg_try_advisory_lock(%s)", (SPERRE_IMPORT,)).fetchone()[0]:
                print("Wartet auf einen anderen Import …", flush=True)
                conn.execute("SELECT pg_advisory_lock(%s)", (SPERRE_IMPORT,))
            conn.commit()

        if args.befehl == "flurstuecke":
            t0 = time.monotonic()
            erg = alkis_flurstuecke.importieren(
                conn,
                settings.data_dir,
                args.land,
                args.datum,
                rohdaten=args.rohdaten,
                limit=args.limit,
                kreise=args.kreise.split(",") if args.kreise else None,
                nur_download=args.nur_download,
                erzwingen=args.erzwingen,
                nur_import=args.nur_import,
            )
            if erg:
                pruefung.bestand_zaehlen(conn, args.land, "flurstuecke")
                print(
                    f"Fertig in {time.monotonic() - t0:.0f} s (Importlauf {erg.import_lauf}): "
                    f"{erg.anzahl_quelle} in der Quelle, {erg.neu} neu, {erg.geaendert} geändert, "
                    f"{erg.entfallen} entfallen, {erg.unveraendert} unverändert, "
                    f"{erg.ungueltige_geometrien} ungültige Geometrien"
                )

        if args.befehl == "bodenrichtwerte":
            t0 = time.monotonic()
            erg = boris.importieren(
                conn, settings.data_dir, args.land, args.datum, rohdaten=args.rohdaten,
                jahre=[int(j) for j in args.jahre.split(",")] if args.jahre else None,
                nur_download=args.nur_download, erzwingen=args.erzwingen, nur_import=args.nur_import,
            )
            if erg:
                pruefung.bestand_zaehlen(conn, args.land, "bodenrichtwerte")
                print(
                    f"Fertig in {time.monotonic() - t0:.0f} s (Importlauf {erg.import_lauf}): {erg.stichtage} Stichtage, "
                    f"{erg.anzahl_quelle} Zonen, {erg.neu} neu, {erg.geaendert} geändert, {erg.entfallen} entfallen, "
                    f"{erg.unveraendert} unverändert, {erg.ohne_geometrie} ohne Geometrie"
                )

        if args.befehl == "gebaeude":
            t0 = time.monotonic()
            erg = lod2.importieren(conn, settings.data_dir, args.land, date.today(), limit=args.limit,
                                   nur_import=args.nur_import,
                                   nur_download=args.nur_download, erzwingen=args.erzwingen)
            if erg:
                pruefung.bestand_zaehlen(conn, args.land, "gebaeude")
                print(
                    f"Fertig in {time.monotonic() - t0:.0f} s (Importlauf {erg.import_lauf}): {erg.kacheln} Kacheln, "
                    f"{erg.anzahl} Gebäude, {erg.neu} neu, {erg.geaendert} geändert, {erg.entfallen} entfallen, "
                    f"{erg.unveraendert} unverändert, {erg.ohne_grundriss} ohne Grundriss"
                )

        if args.befehl == "bplaene":
            t0 = time.monotonic()
            erg = bplan.importieren(conn, settings.data_dir, args.land, args.datum,
                                    nur_download=args.nur_download, nur_import=args.nur_import)
            if not erg:
                return
            pruefung.bestand_zaehlen(conn, args.land, "bplaene")
            print(f"Fertig in {time.monotonic() - t0:.0f} s (Importlauf {erg.import_lauf}): {erg.anzahl} Pläne, "
                  f"{erg.neu} neu, {erg.geaendert} geändert, {erg.entfallen} entfallen, {erg.unveraendert} unverändert")

        if args.befehl == "online-pruefen":
            t0 = time.monotonic()
            for land, quelle, b in sorted(online.pruefen(conn, args.land)):
                print(f"{land} {quelle:18} {b.ergebnis:9} online: {b.online or '–'} · lokal: {b.lokal or '–'} · {b.methode}")
            print(f"Fertig in {time.monotonic() - t0:.0f} s")
            return
        if args.befehl == "laendergrenzen":
            print(f"{laender.laden(conn, settings.data_dir / 'raw' / 'DE')} Länder geladen")
            return
        if args.befehl == "pruefen":
            for zeile in pruefung.kennzahlen(conn, args.land):
                print(zeile)

        if args.befehl == "entfernen":
            if not args.ja:
                raise SystemExit("Zum Löschen --ja angeben.")
            t0 = time.monotonic()
            print("Daten in der Datenbank löschen …", flush=True)
            meldung, betroffen = pruefung.entfernen(conn, args.land, args.art, test=not args.kein_test)
            print(meldung, flush=True)
            if args.rohdaten:
                print(pruefung.rohdaten_loeschen(settings.data_dir, args.land, args.art), flush=True)
            if args.platz:
                pruefung.platz_freigeben(conn, settings.data_dir, betroffen)
            print(f"Fertig in {time.monotonic() - t0:.0f} s")

        if args.befehl == "adressen":
            t0 = time.monotonic()
            erg = adressen.importieren(conn, settings.data_dir, args.land, args.datum,
                                       nur_download=args.nur_download, nur_import=args.nur_import)
            if not erg:
                return
            pruefung.bestand_zaehlen(conn, args.land, "adressen")
            print(f"Fertig in {time.monotonic() - t0:.0f} s (Importlauf {erg['import_lauf']}): {erg['anzahl']} Adressen")


if __name__ == "__main__":
    main()

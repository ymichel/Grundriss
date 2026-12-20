"""Hintergrundprozess für die Warteschlange (meta.auftrag): `grundriss arbeiter`.

Zwei Spuren laufen nebeneinander, in jeder höchstens ein Schritt. Jeder Schritt ist ein eigener Prozess mit Log in
logs/<land>_<art>.log. Anhalten geht mit SIGINT: Downloads setzen später bei der nächsten fehlenden Datei fort,
Importe laufen in einer Transaktion und werden vollständig zurückgerollt.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

SPERRE_ARBEITER = 7201      # nur ein Arbeiter je Datenbank (auch in web/lib/auftraege.ts)
SPUREN = ("download", "datenbank")

# Datenart -> (Befehl, Name der Logdatei)
BEFEHLE = {
    "alkis_flurstuecke": ("flurstuecke", "flurstuecke"),
    "adressen": ("adressen", "adressen"),
    "boris": ("bodenrichtwerte", "boris"),
    "lod2": ("gebaeude", "lod2"),
    "bplan": ("bplaene", "bplan"),
}


def argumente(a: dict) -> list[str]:
    land = a["land"].strip()
    if a["phase"] == "entfernen":
        # Beim Löschen und Neuladen wird der Platz gleich wieder gebraucht, deshalb dort ohne --platz
        return ["entfernen", "--land", land, "--rohdaten", "--kein-test", "--ja"] + (["--platz"] if a["aktion"] == "entfernen" else [])
    return [BEFEHLE[a["art"]][0], "--land", land, "--datum", a["datum"].isoformat(),
            "--nur-download" if a["phase"] == "download" else "--nur-import"]


def logdatei(logs: Path, a: dict) -> Path:
    name = "entfernen" if a["phase"] == "entfernen" else BEFEHLE[a["art"]][1]
    return logs / f"{a['land'].strip().lower()}_{name}.log"


@dataclass
class Lauf:
    auftrag: dict
    prozess: subprocess.Popen
    log: Path
    signal_um: float | None = None


def _letzte_zeile(log: Path) -> str:
    try:
        zeilen = [z.strip() for z in log.read_text(encoding="utf-8", errors="replace").splitlines() if z.strip() and not z.startswith("For more information")]
    except OSError:
        return ""
    return zeilen[-1][:500] if zeilen else ""


def _sigint_zulassen() -> None:
    """Im Hintergrund gestartete Prozesse erben ein ignoriertes SIGINT; der Schritt muss es aber sehen."""
    signal.signal(signal.SIGINT, signal.SIG_DFL)


class Arbeiter:
    def __init__(self, conn: psycopg.Connection, data_dir: Path, befehl: list[str] | None = None):
        self.conn = conn
        conn.autocommit = True
        conn.row_factory = dict_row
        self.logs = data_dir / "logs"
        self.logs.mkdir(parents=True, exist_ok=True)
        self.befehl = befehl or [sys.executable, "-m", "grundriss_importer.cli"]
        self.laeufe: dict[str, Lauf] = {}
        self.ende = False

    def aufraeumen(self) -> None:
        """Nach einem Absturz oder Neustart: übrig gebliebene Schritte beenden und neu einreihen."""
        for a in self.conn.execute("SELECT id, pid FROM meta.auftrag WHERE status = 'laeuft'").fetchall():
            if a["pid"] and self._ist_schritt(a["pid"]):
                self._signal(a["pid"], signal.SIGINT)
                for _ in range(60):
                    if not self._ist_schritt(a["pid"]):
                        break
                    time.sleep(0.5)
                else:
                    self._signal(a["pid"], signal.SIGKILL)
        self.conn.execute("""UPDATE meta.auftrag SET pid = NULL, wunsch = NULL,
                               status = CASE wunsch WHEN 'abbruch' THEN 'abgebrochen' WHEN 'pause' THEN 'pausiert' ELSE 'wartet' END
                             WHERE status = 'laeuft'""")

    def _ist_schritt(self, pid: int) -> bool:
        r = subprocess.run(["ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True)
        return self.befehl[-1] in r.stdout

    @staticmethod
    def _signal(pid: int, s: int) -> None:
        try:
            os.killpg(pid, s)   # eigene Prozessgruppe je Schritt, erreicht auch die Leseprozesse
        except ProcessLookupError:
            pass

    def schritt(self) -> None:
        """Ein Durchgang: Ergebnisse einsammeln, Wünsche ausführen, Nächstes starten."""
        self._einsammeln()
        self._wuensche()
        # Folgeschritte von Gescheitertem überspringen, auch über mehrere Stufen
        while self.conn.execute("""
                UPDATE meta.auftrag a SET status = 'uebersprungen', beendet = now(), meldung = 'ein Schritt davor ist nicht fertig geworden'
                WHERE a.status IN ('wartet', 'pausiert') AND EXISTS (
                    SELECT 1 FROM meta.auftrag v WHERE v.id = ANY(a.nach) AND v.status IN ('fehler', 'abgebrochen', 'uebersprungen'))
                """).rowcount:
            pass
        if self.ende:
            return
        for spur in SPUREN:
            if spur not in self.laeufe:
                self._starten(spur)

    def _starten(self, spur: str) -> None:
        a = self.conn.execute("""
            UPDATE meta.auftrag SET status = 'laeuft', gestartet = now(), beendet = NULL, meldung = NULL, wunsch = NULL
            WHERE id = (SELECT a.id FROM meta.auftrag a
                        WHERE a.spur = %s AND a.status = 'wartet' AND NOT EXISTS (
                            SELECT 1 FROM meta.auftrag v WHERE v.id = ANY(a.nach) AND v.status <> 'fertig')
                        ORDER BY a.rang, a.id LIMIT 1 FOR UPDATE)
              AND status = 'wartet'
            RETURNING *""", (spur,)).fetchone()
        if not a:
            return
        log = logdatei(self.logs, a)
        with log.open("w", encoding="utf-8") as f:
            f.write("gestartet\n")
            f.flush()
            p = subprocess.Popen([*self.befehl, *argumente(a)], stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 start_new_session=True, preexec_fn=_sigint_zulassen, env={**os.environ, "PYTHONUNBUFFERED": "1"})
        self.conn.execute("UPDATE meta.auftrag SET pid = %s WHERE id = %s", (p.pid, a["id"]))
        self.laeufe[spur] = Lauf(a, p, log)
        print(f"{a['land']} {a['art'] or ''} {a['phase']} gestartet (Auftrag {a['id']})", flush=True)

    def _wuensche(self) -> None:
        for lauf in self.laeufe.values():
            if lauf.signal_um is None:
                w = self.conn.execute("SELECT wunsch FROM meta.auftrag WHERE id = %s", (lauf.auftrag["id"],)).fetchone()
                if self.ende or (w and w["wunsch"]):
                    lauf.signal_um = time.monotonic()
                    self._signal(lauf.prozess.pid, signal.SIGINT)
            elif time.monotonic() - lauf.signal_um > 60:
                self._signal(lauf.prozess.pid, signal.SIGKILL)

    def _einsammeln(self) -> None:
        for spur, lauf in list(self.laeufe.items()):
            code = lauf.prozess.poll()
            if code is None:
                continue
            del self.laeufe[spur]
            if code == 0:
                status, meldung = "fertig", _letzte_zeile(lauf.log)
            elif lauf.signal_um is not None:
                status, meldung = None, None     # angehalten: Status ergibt sich aus dem Wunsch
                # kein Fehler: den Abbruch-Traceback im Log durch eine Zeile ersetzen
                lauf.log.write_text("Fertig: angehalten\n", encoding="utf-8")
            else:
                status, meldung = "fehler", _letzte_zeile(lauf.log) or f"Ende mit Code {code}"
            self.conn.execute("""
                UPDATE meta.auftrag SET pid = NULL, wunsch = NULL, meldung = %(m)s,
                    status = coalesce(%(s)s, CASE wunsch WHEN 'abbruch' THEN 'abgebrochen' WHEN 'pause' THEN 'pausiert' ELSE 'wartet' END),
                    beendet = CASE WHEN %(s)s IS NOT NULL OR wunsch = 'abbruch' THEN now() END
                WHERE id = %(id)s""", {"s": status, "m": meldung, "id": lauf.auftrag["id"]})
            print(f"Auftrag {lauf.auftrag['id']} beendet: {status or 'angehalten'}", flush=True)

    def stoppen(self, *_: object) -> None:
        self.ende = True

    def offen(self) -> bool:
        """Gibt es etwas zu tun? Pausierte Schritte zählen nicht, beim Fortsetzen startet die Daten-Seite den Arbeiter wieder."""
        return self.conn.execute("SELECT EXISTS (SELECT 1 FROM meta.auftrag WHERE status IN ('wartet', 'laeuft')) AS da").fetchone()["da"]

    def laufen(self, leerlauf: float = 60) -> None:
        """Arbeitet, bis `leerlauf` Sekunden lang nichts mehr zu tun ist."""
        zuletzt = time.monotonic()
        while not (self.ende and not self.laeufe):
            self.schritt()
            if self.laeufe or self.offen():
                zuletzt = time.monotonic()
            elif time.monotonic() - zuletzt > leerlauf:
                return
            time.sleep(1)


def starten(conn: psycopg.Connection, data_dir: Path) -> None:
    conn.autocommit = True
    a = Arbeiter(conn, data_dir)
    signal.signal(signal.SIGTERM, a.stoppen)
    signal.signal(signal.SIGINT, a.stoppen)
    # Nach dem Freigeben der Sperre noch einmal nachsehen: ein Auftrag kann genau beim Aufhören dazugekommen sein
    while conn.execute("SELECT pg_try_advisory_lock(%s) AS frei", (SPERRE_ARBEITER,)).fetchone()["frei"]:
        a.aufraeumen()
        a.laufen()
        conn.execute("SELECT pg_advisory_unlock(%s)", (SPERRE_ARBEITER,))
        if a.ende or not a.offen():
            return
    print("Es läuft schon ein Arbeiter.")

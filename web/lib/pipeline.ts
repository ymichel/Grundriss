import { execFile, execSync, spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { datenOrdner } from "./db";

// Datenarten der Übersicht -> Befehl des Importers und Name der Logdatei (für die Fortschrittsanzeige)
export const ARTEN = {
  alkis_flurstuecke: { befehl: "flurstuecke", log: "flurstuecke" },
  adressen: { befehl: "adressen", log: "adressen" },
  boris: { befehl: "bodenrichtwerte", log: "boris" },
  lod2: { befehl: "gebaeude", log: "lod2" },
  bplan: { befehl: "bplaene", log: "bplan" },
} as const;
export type Art = keyof typeof ARTEN;
export type Aktion = "laden" | "aktualisieren" | "neuladen" | "entfernen";

// Welche Pipeline es je Land gibt (entspricht den erlaubten Ländern im Importer)
const VEREINFACHT = ["HE", "NW", "NI", "SN", "MV", "RP", "ST", "TH", "HH", "HB", "SH", "SL"];
export function pipelines(land: string): Art[] {
  const arten: Art[] = [];
  if (["BE", "BB", "BW", ...VEREINFACHT].includes(land)) arten.push("alkis_flurstuecke", "adressen");
  if (["BE", "BB", "HE", "HB", "HH", "MV", "NI", "NW", "SN", "ST", "TH"].includes(land)) arten.push("boris");
  if (["BE", "BB", "BW", "BY", "HB", "HE", "HH", "NW", "NI", "MV", "SN", "RP", "SH", "SL", "ST", "TH"].includes(land)) arten.push("lod2");
  if (["BE", "BB", "BW", "BY", "HB", "HE", "HH", "MV", "NI", "NW", "RP", "SH", "SL", "SN", "TH"].includes(land)) arten.push("bplan");
  return arten;
}

// Läuft gerade ein Importer? (Schritte der Warteschlange und von Hand gestartete; Online-Prüfung und Arbeiter zählen nicht)
// `ps -eo args` funktioniert auf macOS und Linux gleich
export function laeuft(): boolean {
  try {
    return execSync("ps -eo args | grep -E '[b]in/grundriss |[g]rundriss_importer.cli ' | grep -v -E 'online-pruefen|arbeiter' || true", { encoding: "utf8" }).trim().length > 0;
  } catch {
    return false;
  }
}

// Online-Prüfung (ob neuere Daten vorliegen, ohne Download): läuft sie gerade?
export function onlinePruefungLaeuft(): boolean {
  try {
    return execSync("ps -eo args | grep '[b]in/grundriss online-pruefen' || true", { encoding: "utf8" }).trim().length > 0;
  } catch {
    return false;
  }
}

// Im Container ist der Importer als `grundriss` installiert, in der Entwicklung läuft er über uv
const IMPORTER = process.env.GRUNDRISS_IMPORTER ?? "uv run --project importer grundriss";
const umgebung = () => ({
  ...process.env,
  PATH: `${process.env.HOME}/.local/bin:/opt/homebrew/bin:${process.env.PATH}`,
  UV_PROJECT_ENVIRONMENT: process.env.UV_PROJECT_ENVIRONMENT ?? path.join(datenOrdner, "venv"),
  PYTHONUNBUFFERED: "1",
});

// Startet einen Importer-Befehl losgelöst vom Webserver, Ausgabe in logs/<log>
export function importerStarten(befehl: string, log: string, anhaengen = false): void {
  const logs = path.join(datenOrdner, "logs");
  mkdirSync(logs, { recursive: true });
  const kind = spawn("sh", ["-c", `exec ${IMPORTER} ${befehl} ${anhaengen ? ">>" : ">"} '${path.join(logs, log)}' 2>&1`], {
    cwd: path.join(process.cwd(), ".."),
    detached: true,
    stdio: "ignore",
    env: umgebung(),
  });
  kind.unref();
}

export function onlinePruefen(): void {
  if (!onlinePruefungLaeuft()) importerStarten("online-pruefen", "online_pruefen.log");
}

// Nur ein Land prüfen und auf das Ergebnis warten (steht danach in meta.online_stand). Antwortet ein Dienst nicht,
// endet die Prüfung nach drei Minuten ohne Fehler; dann fehlt dort ein frisches Ergebnis.
export function onlinePruefenLand(land: string): Promise<void> {
  return new Promise((fertig) => {
    execFile("sh", ["-c", `exec ${IMPORTER} online-pruefen --land ${land}`],
      { cwd: path.join(process.cwd(), ".."), env: umgebung(), timeout: 180_000 }, (fehler) => {
        if (fehler) console.error(`Online-Prüfung ${land}:`, fehler.message);
        fertig();
      });
  });
}

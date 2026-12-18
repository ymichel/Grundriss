import { execSync, spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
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
const VEREINFACHT = ["HE", "NW", "NI", "SN", "MV", "RP", "ST", "TH", "HH"];
export function pipelines(land: string): Art[] {
  const arten: Art[] = [];
  if (["BE", "BB", ...VEREINFACHT].includes(land)) arten.push("alkis_flurstuecke", "adressen");
  if (["BE", "BB", "HE", "NI"].includes(land)) arten.push("boris");
  if (["BE", "BB", "HE", "HH", "NW", "NI", "MV", "SN", "RP", "ST"].includes(land)) arten.push("lod2");
  if (["BE", "BB", "HE", "HH", "MV"].includes(land)) arten.push("bplan");
  return arten;
}

// Läuft gerade irgendein Importer? (auch von Hand im Terminal gestartete; die Online-Prüfung zählt nicht)
// `ps -eo args` funktioniert auf macOS und Linux gleich
export function laeuft(): boolean {
  try {
    return execSync("ps -eo args | grep '[b]in/grundriss ' | grep -v online-pruefen || true", { encoding: "utf8" }).trim().length > 0;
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
  PATH: `${process.env.HOME}/.local/bin:${process.env.PATH}`,
  UV_PROJECT_ENVIRONMENT: process.env.UV_PROJECT_ENVIRONMENT ?? path.join(datenOrdner, "venv"),
  PYTHONUNBUFFERED: "1",
});

export function onlinePruefen(): void {
  if (onlinePruefungLaeuft()) return;
  const logs = path.join(datenOrdner, "logs");
  mkdirSync(logs, { recursive: true });
  const kind = spawn("sh", ["-c", `${IMPORTER} online-pruefen > '${path.join(logs, "online_pruefen.log")}' 2>&1`], {
    cwd: path.join(process.cwd(), ".."),
    detached: true,
    stdio: "ignore",
    env: umgebung(),
  });
  kind.unref();
}

// Startet eine Aktion immer für das ganze Land, losgelöst vom Webserver.
// Jeder Schritt schreibt in logs/<land>_<art>.log, das Entfernen in logs/<land>_entfernen.log.
export function starten(land: string, aktion: Aktion): string[] {
  const logs = path.join(datenOrdner, "logs");
  mkdirSync(logs, { recursive: true });
  const datei = (name: string) => path.join(logs, `${land.toLowerCase()}_${name}.log`);
  const lauf = (cmd: string, log: string) => `${IMPORTER} ${cmd} > '${datei(log)}' 2>&1`;

  const schritte: string[] = [];
  const dateien: string[] = [];
  if (aktion === "entfernen" || aktion === "neuladen") {
    dateien.push(datei("entfernen"));
    // Beim Zurücksetzen wird der Platz gleich wieder gebraucht, deshalb dort ohne --platz
    schritte.push(lauf(`entfernen --land ${land} --rohdaten ${aktion === "entfernen" ? "--platz " : ""}--kein-test --ja`, "entfernen"));
  }
  if (aktion !== "entfernen") {
    const arten = pipelines(land);
    dateien.push(...arten.map((a) => datei(ARTEN[a].log)));
    const imp = (a: Art) => lauf(`${ARTEN[a].befehl} --land ${land}`, ARTEN[a].log);
    // Adressen entstehen aus den Flurstücken; die übrigen Datenarten laufen auch, wenn eine andere scheitert
    const importe = [
      `if ${imp("alkis_flurstuecke")}; then ${imp("adressen")}; ` +
        `else echo 'FEHL: übersprungen, weil der Flurstücks-Import gescheitert ist' > '${datei("adressen")}'; fi`,
      ...arten.filter((a) => a !== "alkis_flurstuecke" && a !== "adressen").map(imp),
    ].join("; ");
    schritte.push(`{ ${importe}; }`);
  }
  // Logdateien sofort anlegen, damit die Übersicht den Lauf gleich anzeigt
  dateien.forEach((d, i) => writeFileSync(d, i === 0 ? "gestartet\n" : "wartet\n"));
  const kind = spawn("sh", ["-c", schritte.join(" && ")], {
    cwd: path.join(process.cwd(), ".."),
    detached: true,
    stdio: "ignore",
    env: umgebung(),
  });
  kind.unref();
  return dateien;
}

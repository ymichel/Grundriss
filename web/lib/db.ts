import { readFileSync } from "node:fs";
import path from "node:path";
import { Pool, types } from "pg";

// date-Spalten als Text (YYYY-MM-DD) lassen, sonst verschiebt die Zeitzone den Tag
types.setTypeParser(1082, (v) => v);

// Zugangsdaten aus Umgebungsvariablen; in der Entwicklung auch aus der .env im Repository-Wurzelordner
function env(): Record<string, string> {
  const werte: Record<string, string> = {};
  // Entwicklung: .env und das vom Container erzeugte config/secrets.env im Repository-Wurzelordner
  for (const datei of [".env", "config/secrets.env"]) {
    try {
      const text = readFileSync(path.join(process.cwd(), "..", datei), "utf8");
      for (const zeile of text.split("\n")) {
        const m = zeile.match(/^\s*([A-Z_]+)\s*=\s*(.*)\s*$/);
        if (m) werte[m[1]] = m[2].replace(/^["']|["']$/g, "");
      }
    } catch {
      // Datei fehlt: nur Umgebungsvariablen
    }
  }
  return { ...werte, ...(process.env as Record<string, string>) };
}

const e = env();

// Ordner für Rohdaten (wie im Importer), für die Datenübersicht
export const datenOrdner = (e.GRUNDRISS_DATA_DIR ?? "~/grundriss-data").replace(/^~/, process.env.HOME ?? "~");

const globalFuerPool = globalThis as unknown as { grundrissPool?: Pool };

export const pool =
  globalFuerPool.grundrissPool ??
  new Pool({
    host: e.POSTGRES_HOST ?? "127.0.0.1",
    port: Number(e.POSTGRES_PORT ?? 5432),
    user: e.POSTGRES_USER ?? "grundriss",
    password: e.POSTGRES_PASSWORD,
    database: e.POSTGRES_DB ?? "grundriss",
    max: 5,
  });

if (process.env.NODE_ENV !== "production") globalFuerPool.grundrissPool = pool;

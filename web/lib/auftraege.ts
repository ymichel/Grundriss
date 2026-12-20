import type { PoolClient } from "pg";
import { pool } from "./db";
import { importerStarten, pipelines, type Aktion, type Art } from "./pipeline";

// Warteschlange der Daten-Seite (meta.auftrag). Hier werden Aufträge nur eingetragen und geändert,
// abgearbeitet werden sie vom Hintergrundprozess `grundriss arbeiter` (importer/…/arbeiter.py).

const SPERRE_ARBEITER = 7201; // wie in arbeiter.py
const SPERRE_AENDERN = 7203; // Änderungen an der Warteschlange nacheinander

export type Phase = "download" | "import" | "entfernen";
export type Status = "wartet" | "laeuft" | "pausiert" | "fertig" | "fehler" | "abgebrochen" | "uebersprungen";
export type Schritt = {
  id: number; gruppe: number; land: string; aktion: Aktion; art: Art | null; phase: Phase; nach: number[]; rang: number;
  status: Status; wunsch: "pause" | "abbruch" | null; meldung: string | null;
  erstellt: Date; gestartet: Date | null; beendet: Date | null;
};
export type Befehl = "abbrechen" | "pausieren" | "fortsetzen" | "neustarten" | "vorziehen";

export class AuftragFehler extends Error {}

const OFFEN = "('wartet', 'laeuft', 'pausiert')";

// Startet den Hintergrundprozess, wenn etwas zu tun ist und noch keiner läuft
export async function arbeiterSicherstellen(): Promise<void> {
  const { rows } = await pool.query<{ noetig: boolean }>(
    `SELECT EXISTS (SELECT 1 FROM meta.auftrag WHERE status IN ('wartet', 'laeuft'))
        AND NOT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND classid = 0 AND objid = $1 AND objsubid = 1 AND granted
                        AND database = (SELECT oid FROM pg_database WHERE datname = current_database())) AS noetig`,
    [SPERRE_ARBEITER],
  );
  if (rows[0].noetig) importerStarten("arbeiter", "arbeiter.log", true);
}

async function aendern<T>(tun: (c: PoolClient) => Promise<T>): Promise<T> {
  const c = await pool.connect();
  let erg: T;
  try {
    await c.query("BEGIN");
    await c.query("SELECT pg_advisory_xact_lock($1)", [SPERRE_AENDERN]);
    erg = await tun(c);
    await c.query("COMMIT");
  } catch (e) {
    await c.query("ROLLBACK");
    throw e;
  } finally {
    c.release();
  }
  await arbeiterSicherstellen();
  return erg;
}

// Trägt eine Aktion als Gruppe einzelner Schritte ein, für das ganze Land oder nur für `arten`
export function einreihen(land: string, aktion: Aktion, arten: Art[] = pipelines(land)): Promise<number> {
  return aendern(async (c) => {
    const offen = await c.query(`SELECT 1 FROM meta.auftrag WHERE land = $1 AND status IN ${OFFEN} LIMIT 1`, [land]);
    if (offen.rowCount) throw new AuftragFehler("Für dieses Land gibt es schon einen offenen Auftrag.");
    const { rows: [{ gruppe, start }] } = await c.query(
      "SELECT nextval('meta.auftrag_gruppe_seq') AS gruppe, floor(coalesce(max(rang), 0)) + 1 AS start FROM meta.auftrag");
    let n = 0;
    const neu = async (phase: Phase, art: Art | null, nach: number[]) => {
      const r = await c.query(
        "INSERT INTO meta.auftrag (gruppe, land, aktion, art, phase, nach, rang) VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id",
        [gruppe, land, aktion, art, phase, nach, start + n++ / 100]);
      return Number(r.rows[0].id);
    };
    const vorher = aktion === "entfernen" || aktion === "neuladen" ? [await neu("entfernen", null, [])] : [];
    if (aktion !== "entfernen") {
      let flurstuecke: number[] = [];
      for (const art of pipelines(land).filter((a) => arten.includes(a))) {
        // Adressen entstehen aus den Flurstücken; nur Berlin und Baden-Württemberg haben dafür eine eigene Quelle
        const download = art === "adressen" && !["BE", "BW"].includes(land) ? vorher : [await neu("download", art, vorher)];
        const id = await neu("import", art, art === "adressen" ? [...new Set([...download, ...flurstuecke])] : download);
        if (art === "alkis_flurstuecke") flurstuecke = [id];
      }
    }
    return Number(gruppe);
  });
}

const FOLGEN = `WITH RECURSIVE f AS (SELECT unnest($1::bigint[]) AS id
  UNION SELECT a.id FROM meta.auftrag a JOIN f ON f.id = ANY(a.nach))`;
const VORAUS = `WITH RECURSIVE v AS (SELECT unnest($1::bigint[]) AS id
  UNION SELECT unnest(a.nach) FROM meta.auftrag a JOIN v ON v.id = a.id)`;

// Ändert eine ganze Gruppe oder einen einzelnen Schritt
export function befehl(was: Befehl, ziel: { gruppe?: number; id?: number }): Promise<void> {
  return aendern(async (c) => {
    const { rows } = await c.query(
      "SELECT id, gruppe, land FROM meta.auftrag WHERE ($1::bigint IS NOT NULL AND id = $1) OR ($1::bigint IS NULL AND gruppe = $2)",
      [ziel.id ?? null, ziel.gruppe ?? null]);
    if (!rows.length) throw new AuftragFehler("Diesen Auftrag gibt es nicht mehr.");
    const ids = rows.map((r) => r.id);

    if (was === "abbrechen") {
      // Ein laufendes Entfernen lässt sich nicht anhalten, ohne das Land halb gelöscht zu lassen
      await c.query("UPDATE meta.auftrag SET wunsch = 'abbruch' WHERE id = ANY($1) AND status = 'laeuft' AND phase <> 'entfernen'", [ids]);
      await c.query("UPDATE meta.auftrag SET status = 'abgebrochen', beendet = now(), meldung = NULL WHERE id = ANY($1) AND status IN ('wartet', 'pausiert')", [ids]);
      await c.query(`${FOLGEN} UPDATE meta.auftrag a SET status = 'uebersprungen', beendet = now(), meldung = 'ein Schritt davor ist nicht fertig geworden'
        FROM f WHERE a.id = f.id AND a.status IN ('wartet', 'pausiert')
          AND NOT EXISTS (SELECT 1 FROM meta.auftrag l WHERE l.id = ANY($1) AND l.status IN ('laeuft', 'fertig'))`, [ids]);
    } else if (was === "pausieren") {
      await c.query("UPDATE meta.auftrag SET wunsch = 'pause' WHERE id = ANY($1) AND status = 'laeuft' AND phase = 'download' AND wunsch IS NULL", [ids]);
      await c.query("UPDATE meta.auftrag SET status = 'pausiert' WHERE id = ANY($1) AND status = 'wartet'", [ids]);
    } else if (was === "fortsetzen") {
      await c.query("UPDATE meta.auftrag SET wunsch = NULL WHERE id = ANY($1) AND status = 'laeuft' AND wunsch = 'pause'", [ids]);
      await c.query("UPDATE meta.auftrag SET status = 'wartet' WHERE id = ANY($1) AND status = 'pausiert'", [ids]);
    } else if (was === "neustarten") {
      const neuer = await c.query("SELECT 1 FROM meta.auftrag WHERE land = $1 AND gruppe > $2 LIMIT 1", [rows[0].land, rows[0].gruppe]);
      if (neuer.rowCount) throw new AuftragFehler("Für dieses Land gibt es schon einen neueren Auftrag.");
      await c.query(`${VORAUS}, ${FOLGEN.replace("WITH RECURSIVE ", "")}
        UPDATE meta.auftrag a SET status = 'wartet', meldung = NULL, gestartet = NULL, beendet = NULL
        WHERE (a.id IN (SELECT id FROM v) AND a.status IN ('fehler', 'abgebrochen', 'uebersprungen'))
           OR (a.id IN (SELECT id FROM f) AND a.status IN ('uebersprungen', 'abgebrochen')
               AND NOT EXISTS (SELECT 1 FROM meta.auftrag x WHERE x.id = ANY(a.nach) AND x.status IN ('fehler', 'abgebrochen') AND x.id NOT IN (SELECT id FROM v)))`,
        [ids]);
    } else if (was === "vorziehen") {
      // Schritte, die vorher fertig sein müssen, rücken mit nach vorn; die Reihenfolge untereinander bleibt
      await c.query(`${VORAUS}, w AS (SELECT a.id, a.rang FROM meta.auftrag a JOIN v USING (id) WHERE a.status IN ('wartet', 'pausiert'))
        UPDATE meta.auftrag a SET rang = a.rang - (SELECT max(rang) FROM w) - 1 + (SELECT min(rang) FROM meta.auftrag WHERE status IN ('wartet', 'pausiert'))
        FROM w WHERE a.id = w.id`, [ids]);
    }
  });
}

// Offene Aufträge in der Reihenfolge der Warteschlange, danach die zuletzt beendeten
export async function liste(beendete = 10): Promise<Schritt[][]> {
  const { rows } = await pool.query(
    `WITH g AS (
       SELECT gruppe, bool_or(status IN ${OFFEN}) AS offen, bool_or(status = 'laeuft') AS laeuft,
              min(rang) FILTER (WHERE status IN ${OFFEN}) AS rang, max(beendet) AS ende
       FROM meta.auftrag GROUP BY gruppe),
     auswahl AS (
       (SELECT * FROM g WHERE offen) UNION ALL (SELECT * FROM g WHERE NOT offen ORDER BY ende DESC LIMIT $1))
     SELECT a.id, a.gruppe, a.land, a.aktion, a.art, a.phase, a.nach, a.rang, a.status, a.wunsch, a.meldung,
            a.erstellt, a.gestartet, a.beendet
     FROM auswahl w JOIN meta.auftrag a USING (gruppe)
     ORDER BY w.offen DESC, w.laeuft DESC, w.rang, w.ende DESC, a.gruppe, a.id`, [beendete]);
  const gruppen = new Map<number, Schritt[]>();
  for (const r of rows) {
    const s: Schritt = { ...r, id: Number(r.id), gruppe: Number(r.gruppe), nach: r.nach.map(Number) };
    gruppen.set(s.gruppe, [...(gruppen.get(s.gruppe) ?? []), s]);
  }
  return [...gruppen.values()];
}

export const istOffen = (s: Schritt) => s.status === "wartet" || s.status === "laeuft" || s.status === "pausiert";

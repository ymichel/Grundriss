import { pool } from "./db";
import { onlinePruefenLand, pipelines, type Art } from "./pipeline";

// Was „Aktualisieren“ vorschlägt: Neues und Fehlendes laden, Aktuelles überspringen. Lässt sich nicht sicher sagen,
// ob es Änderungen gibt, entscheidet das Alter des letzten Imports.
export const NEU_NACH_TAGEN = 30;

export type Stand = { ergebnis: string; online: string | null; methode: string | null };
export type Vorschlag = { art: Art; laden: boolean; text: string };

export function vorschlagen(art: Art, alterTage: number | null, stand: Stand | null): Vorschlag {
  if (alterTage === null) return { art, laden: true, text: "noch nicht geladen" };
  const alter = alterTage < 1 ? "heute" : `vor ${Math.floor(alterTage)} ${alterTage < 2 ? "Tag" : "Tagen"}`;
  if (stand?.ergebnis === "neuer")
    return { art, laden: true, text: `neuere Daten online${stand.online ? `: ${stand.online}` : ""}` };
  if (stand?.ergebnis === "fehler")
    return { art, laden: false, text: `Online-Prüfung fehlgeschlagen, zuletzt ${alter} importiert` };
  // Gleiche Objektanzahl schließt Änderungen nicht aus, alle anderen Methoden sind sicher
  if (stand?.ergebnis === "aktuell" && !stand.methode?.startsWith("Objektanzahl"))
    return { art, laden: false, text: "aktuell" };
  const text = stand?.ergebnis === "aktuell" ? "keine Änderung erkennbar" : "online nicht prüfbar";
  return { art, laden: alterTage > NEU_NACH_TAGEN, text: `${text}, zuletzt ${alter} importiert` };
}

// Prüft ein Land online und schlägt je Datenart vor, ob sie geladen werden soll
export async function aktualisierungPlanen(land: string): Promise<Vorschlag[]> {
  const beginn = (await pool.query<{ jetzt: Date }>("SELECT now() AS jetzt")).rows[0].jetzt;
  await onlinePruefenLand(land);
  const { rows } = await pool.query<{ quelle: Art; tage: number } & Stand & { geprueft: Date | null }>(
    `SELECT b.quelle, extract(epoch FROM now() - l.beendet)::float / 86400 AS tage, o.ergebnis, o.online, o.methode, o.geprueft
     FROM meta.bestand b
     JOIN LATERAL (SELECT beendet FROM meta.import_lauf l WHERE l.land = b.land AND l.quelle = b.quelle AND l.status = 'ok'
                   ORDER BY id DESC LIMIT 1) l ON true
     LEFT JOIN meta.online_stand o ON o.land = b.land AND o.quelle = b.quelle
     WHERE b.land = $1`, [land]);
  const da = new Map(rows.map((r) => [r.quelle, r]));
  const plan = pipelines(land).filter((a) => a !== "adressen").map((art) => {
    const r = da.get(art);
    // ohne frisches Ergebnis (Prüfung abgebrochen) zählt ein altes nicht
    const stand = r && r.geprueft && r.geprueft >= beginn ? r : { ergebnis: "fehler", online: null, methode: null };
    return vorschlagen(art, r ? r.tage : null, stand);
  });
  if (pipelines(land).includes("adressen")) {
    const i = plan.findIndex((v) => v.art === "alkis_flurstuecke");
    const fehlt = !da.has("adressen");
    plan.splice(i + 1, 0, { art: "adressen", laden: fehlt || plan[i].laden, text: fehlt ? "noch nicht geladen" : "folgt den Flurstücken" });
  }
  return plan;
}

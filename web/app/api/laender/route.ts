import { NextResponse } from "next/server";
import { pool } from "@/lib/db";
import { OHNE_FLURSTUECKE } from "@/lib/livekarten";
import { pipelines } from "@/lib/pipeline";

export const dynamic = "force-dynamic";

// Landesgrenzen (BKG VG250, vereinfacht) mit Kennzeichen, ob Flurstücke des Landes geladen sind.
// Die Karte zeigt nicht geladene Länder verblasst.
export async function GET() {
  const grenzen = await pool.query<{ kuerzel: string; name: string; geometrie: unknown }>(
    `SELECT g.kuerzel, l.name, ST_AsGeoJSON(g.geom, 4)::json AS geometrie
     FROM meta.land_grenze g JOIN meta.land l USING (kuerzel)`,
  );
  // je Land einzeln abfragen: als Unterabfrage plant Postgres einen Seq-Scan über alle Flurstücke
  const geladen = await Promise.all(
    grenzen.rows.map((g) =>
      pool
        .query("SELECT 1 FROM alkis.flurstueck WHERE land = $1 AND gueltig_bis IS NULL LIMIT 1", [g.kuerzel])
        .then((r) => r.rowCount! > 0),
    ),
  );
  const teilweise = new Set((await pool.query<{ land: string }>(
    "SELECT DISTINCT land FROM meta.bestand WHERE land = ANY($1) AND quelle IN ('bplan', 'lod2') AND anzahl > 0", [[...OHNE_FLURSTUECKE]],
  )).rows.map((r) => r.land));
  return NextResponse.json({
    type: "FeatureCollection",
    features: grenzen.rows.map((g, i) => ({
      type: "Feature",
      properties: {
        kuerzel: g.kuerzel, name: g.name, geladen: geladen[i],
        // geladen | ladbar (Pipeline vorhanden) | ohne_pipeline (offen, noch nicht eingebaut)
        // | teilweise (Pläne oder Gebäude geladen, Flurstücke kostenpflichtig) | kostenpflichtig
        zustand: geladen[i] ? "geladen" : teilweise.has(g.kuerzel) ? "teilweise"
          : OHNE_FLURSTUECKE.has(g.kuerzel) ? "kostenpflichtig"
          : pipelines(g.kuerzel).length > 0 ? "ladbar" : "ohne_pipeline",
      },
      geometry: g.geometrie,
    })),
  });
}

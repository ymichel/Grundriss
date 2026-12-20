import { NextResponse } from "next/server";
import { pool } from "@/lib/db";
import { OHNE_FLURSTUECKE } from "@/lib/livekarten";

// Pläne und Gebäude an einem Punkt (?lon=…&lat=…), nur für Länder ohne offene Flurstücke; sonst { land: null }
export async function GET(req: Request) {
  const p = new URL(req.url).searchParams;
  const [lon, lat] = ["lon", "lat"].map((k) => Number(p.get(k) || NaN));
  if (!(lon >= 5 && lon <= 16 && lat >= 47 && lat <= 56)) return NextResponse.json({ fehler: "ungültiger Punkt" }, { status: 400 });

  const land = (await pool.query<{ kuerzel: string; name: string }>(
    `SELECT g.kuerzel, l.name FROM meta.land_grenze g JOIN meta.land l USING (kuerzel)
     WHERE g.kuerzel = ANY($3) AND ST_Intersects(g.geom, ST_Transform(ST_SetSRID(ST_Point($1, $2), 4326), ST_SRID(g.geom))) LIMIT 1`,
    [lon, lat, [...OHNE_FLURSTUECKE]],
  )).rows[0];
  if (!land) return NextResponse.json({ land: null });

  const punkt = "ST_Transform(ST_SetSRID(ST_Point($1, $2), 4326), 25833)";
  const [plaene, gebaeude, quellen] = await Promise.all([
    pool.query(
      `SELECT plan_id, name, art, stand, festgesetzt_am, gemeinde, inhalt, dokument_url, ST_AsGeoJSON(ST_Transform(geom, 4326), 7)::json AS geometrie
       FROM bplan.plan_aktuell WHERE land = $3 AND ST_Intersects(geom, ${punkt})
       ORDER BY array_position(ARRAY['festgesetzt', 'im_verfahren', 'ausser_kraft'], stand), festgesetzt_am DESC NULLS LAST`,
      [lon, lat, land.kuerzel],
    ),
    pool.query(
      `SELECT gebaeude_id, funktion_text AS funktion, grz_klasse AS klasse, dachform_text AS dachform, hoehe::float AS hoehe,
              grundflaeche::float AS grundflaeche, ST_AsGeoJSON(ST_Transform(geom, 4326), 7)::json AS geometrie
       FROM gebaeude.gebaeude_aktuell WHERE land = $3 AND ST_Intersects(geom, ${punkt})`,
      [lon, lat, land.kuerzel],
    ),
    pool.query<{ quelle: string; quellenangabe: string }>(
      `SELECT DISTINCT ON (quelle) quelle, quellenangabe FROM meta.import_lauf
       WHERE land = $1 AND quelle IN ('bplan', 'lod2') AND status = 'ok' ORDER BY quelle, id DESC`,
      [land.kuerzel],
    ),
  ]);
  const belegt = new Set([plaene.rowCount ? "bplan" : "", gebaeude.rowCount ? "lod2" : ""]);
  return NextResponse.json({
    land: land.name, lon, lat, plaene: plaene.rows, gebaeude: gebaeude.rows,
    gebaeude_geladen: quellen.rows.some((q) => q.quelle === "lod2"),
    quellen: quellen.rows.filter((q) => belegt.has(q.quelle)).map((q) => q.quellenangabe),
  });
}

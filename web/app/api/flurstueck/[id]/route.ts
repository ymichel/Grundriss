import { NextResponse } from "next/server";
import { pool } from "@/lib/db";

// Steckbrief-Daten zu einem Flurstück (version_id aus der Vektorkachel)
export async function GET(_req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) return NextResponse.json({ fehler: "ungültige ID" }, { status: 400 });

  const flurstueck = await pool.query(
    `SELECT f.version_id, f.land, f.kennzeichen, f.gemarkung, f.flur, f.zaehler, f.nenner, f.gemeinde,
            f.amtliche_flaeche::float AS amtliche_flaeche, f.lage, f.nutzung_text, f.gueltig_von,
            ST_AsGeoJSON(ST_Transform(f.geom, 4326), 7)::json AS geometrie,
            ST_X(m.punkt) AS lon, ST_Y(m.punkt) AS lat,
            (SELECT quellenangabe FROM meta.import_lauf l
              WHERE l.quelle = 'alkis_flurstuecke' AND l.land = f.land AND l.status = 'ok'
              ORDER BY l.id DESC LIMIT 1) AS quelle_flurstueck
     FROM alkis.flurstueck f, LATERAL (SELECT ST_Transform(ST_PointOnSurface(f.geom), 4326) AS punkt) m
     WHERE f.version_id = $1`,
    [id],
  );
  if (!flurstueck.rowCount) return NextResponse.json({ fehler: "nicht gefunden" }, { status: 404 });
  const f = flurstueck.rows[0];

  const bodenwert = await pool.query(
    `SELECT stichtag, brw_gewichtet::float AS brw, bodenwert::float AS bodenwert, abdeckung::float AS abdeckung,
            anzahl_zonen, ueberlagert
     FROM boris.bodenwert_flurstueck($1)`,
    [id],
  );
  const zonen = await pool.query(
    `SELECT zonen_nr, zonen_name, brw::float AS brw, entwicklungszustand, nutzung, gfz::float AS gfz,
            flaeche_m2::float AS flaeche_m2, flaeche_wirksam_m2::float AS flaeche_wirksam_m2, regel
     FROM boris.zonen_flurstueck($1)`,
    [id],
  );
  const alternativen = await pool.query(
    `SELECT zonen_nr, zonen_name, brw::float AS brw, nutzung, gfz::float AS gfz, ersetzt_zone,
            flaeche_m2::float AS flaeche_m2, bodenwert::float AS bodenwert
     FROM boris.alternativen_flurstueck($1)`,
    [id],
  );
  const quelleBrw = await pool.query(
    `SELECT quellenangabe FROM meta.import_lauf
     WHERE quelle = 'boris' AND land = $1 AND status = 'ok' ORDER BY id DESC LIMIT 1`,
    [f.land],
  );

  // Ist-GRZ aus den LoD2-Grundrissen (nur wo Gebäude geladen sind)
  const gebaeudeGeladen = await pool.query(
    `SELECT quellenangabe FROM meta.import_lauf
     WHERE quelle = 'lod2' AND land = $1 AND status = 'ok' ORDER BY id DESC LIMIT 1`,
    [f.land],
  );
  const bebauung = gebaeudeGeladen.rowCount
    ? (await pool.query(
        `SELECT ueberbaut_haupt::float AS ueberbaut_haupt, ueberbaut_gesamt::float AS ueberbaut_gesamt,
                grz_haupt::float AS grz_haupt, grz_gesamt::float AS grz_gesamt, anzahl,
                hoehe_max::float AS hoehe_max, gebaeude
         FROM gebaeude.ist_grz($1)`,
        [id],
      )).rows[0] ?? null
    : null;

  const plaene = await pool.query(
    `SELECT plan_id, name, art, stand, festgesetzt_am, inhalt, dokument_url, grz::float AS grz, gfz::float AS gfz,
            anteil::float AS anteil,
            (SELECT p.attribute->>'_lizenz' FROM bplan.plan_aktuell p WHERE p.plan_id = x.plan_id LIMIT 1) AS lizenz
     FROM bplan.plaene_flurstueck($1) x`,
    [id],
  );
  const quelleBplan = plaene.rowCount
    ? (await pool.query(
        `SELECT quellenangabe FROM meta.import_lauf WHERE quelle = 'bplan' AND land = $1 AND status = 'ok' ORDER BY id DESC LIMIT 1`,
        [f.land],
      )).rows[0]?.quellenangabe
    : null;

  // Gibt es für Land bzw. Gemeinde überhaupt B-Plan-Daten? (In diesen Ländern nur ein Teil der Kommunen,
  // in Baden-Württemberg fehlt der Regierungsbezirk Stuttgart außer der Stadt selbst)
  const bplanGeladen = (await pool.query(
    `SELECT 1 FROM bplan.plan WHERE land = $1 AND gueltig_bis IS NULL AND ($1 NOT IN ('HE', 'BW', 'NI', 'NW', 'RP', 'SN', 'TH') OR gemeinde = $2) LIMIT 1`,
    [f.land, f.gemeinde],
  )).rowCount! > 0;

  return NextResponse.json({
    plaene: plaene.rows,
    bplan_geladen: bplanGeladen,
    bebauung,
    flurstueck: f,
    bodenwert: bodenwert.rows[0] ?? null,
    zonen: zonen.rows,
    alternativen: alternativen.rows,
    quellen: [f.quelle_flurstueck, quelleBrw.rows[0]?.quellenangabe,
              bebauung ? gebaeudeGeladen.rows[0].quellenangabe : null, quelleBplan].filter(Boolean),
  });
}

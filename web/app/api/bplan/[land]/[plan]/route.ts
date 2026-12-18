import { NextResponse } from "next/server";
import { pool } from "@/lib/db";

// Zulässige GRZ/GFZ eines Bebauungsplans erfassen (aus der Planurkunde) und den Abgleich neu berechnen.
// Nur für den lokalen Betrieb gedacht: keine Anmeldung.
export async function PUT(req: Request, { params }: { params: Promise<{ land: string; plan: string }> }) {
  const { land, plan } = await params;
  const planId = decodeURIComponent(plan);
  const body = (await req.json()) as { grz?: number | null; gfz?: number | null; bemerkung?: string | null };
  const grz = body.grz == null || Number.isNaN(body.grz) ? null : Number(body.grz);
  const gfz = body.gfz == null || Number.isNaN(body.gfz) ? null : Number(body.gfz);
  if (grz != null && !(grz > 0 && grz <= 1)) return NextResponse.json({ fehler: "GRZ muss zwischen 0 und 1 liegen" }, { status: 400 });
  if (gfz != null && !(gfz > 0 && gfz <= 10)) return NextResponse.json({ fehler: "GFZ muss zwischen 0 und 10 liegen" }, { status: 400 });

  const vorhanden = await pool.query("SELECT 1 FROM bplan.plan_aktuell WHERE land = $1 AND plan_id = $2", [land, planId]);
  if (!vorhanden.rowCount) return NextResponse.json({ fehler: "Plan nicht gefunden" }, { status: 404 });

  if (grz == null && gfz == null) {
    await pool.query("DELETE FROM bplan.festsetzung WHERE land = $1 AND plan_id = $2", [land, planId]);
    await pool.query("DELETE FROM bplan.grz_abgleich WHERE land = $1 AND plan_id = $2", [land, planId]);
    return NextResponse.json({ geloescht: true });
  }
  await pool.query(
    `INSERT INTO bplan.festsetzung (land, plan_id, grz, gfz, bemerkung) VALUES ($1, $2, $3, $4, $5)
     ON CONFLICT (land, plan_id) DO UPDATE SET grz = EXCLUDED.grz, gfz = EXCLUDED.gfz,
       bemerkung = EXCLUDED.bemerkung, erfasst_am = now()`,
    [land, planId, grz, gfz, body.bemerkung ?? null],
  );
  const n = await pool.query("SELECT bplan.abgleich_berechnen($1, $2) AS n", [land, planId]);
  return NextResponse.json({ flurstuecke: n.rows[0].n });
}

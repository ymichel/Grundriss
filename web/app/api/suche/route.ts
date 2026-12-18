import { NextResponse } from "next/server";
import { pool } from "@/lib/db";

// Adresssuche; jeder Treffer bringt das Flurstück unter dem Adresspunkt mit
export async function GET(req: Request) {
  const q = new URL(req.url).searchParams.get("q")?.trim() ?? "";
  if (q.length < 3) return NextResponse.json({ treffer: [] });

  const r = await pool.query(
    `SELECT s.land, s.strasse, s.hausnummer, s.plz, s.ort, s.lon, s.lat,
            (SELECT f.version_id FROM alkis.flurstueck_aktuell f
              WHERE f.land = s.land
                AND ST_Intersects(f.geom, ST_Transform(ST_SetSRID(ST_Point(s.lon, s.lat), 4326), 25833))
              LIMIT 1) AS flurstueck
     FROM adresse.suchen($1, 8) s`,
    [q.slice(0, 100)],
  );
  return NextResponse.json({ treffer: r.rows });
}

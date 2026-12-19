import { NextResponse } from "next/server";
import { kachelUrl, LUFTBILDER } from "@/lib/luftbild";

// Luftbild-Kachel für Dienste, die Browsern den direkten Abruf nicht erlauben. Nur die fest eingetragenen Dienste, nichts wird gespeichert.
export async function GET(req: Request, { params }: { params: Promise<{ land: string; z: string; x: string; y: string }> }) {
  const { land, ...kachel } = await params;
  const dienst = Object.hasOwn(LUFTBILDER, land) ? LUFTBILDER[land] : undefined;
  if (!dienst?.ueberServer) return NextResponse.json({ fehler: "unbekannter Dienst" }, { status: 404 });
  const werte = [kachel.z, kachel.x, kachel.y];
  const [z, x, y] = werte.map(Number);
  if (!werte.every((w) => /^\d{1,8}$/.test(w)) || z > 22 || x >= 2 ** z || y >= 2 ** z)
    return NextResponse.json({ fehler: "ungültige Kachel" }, { status: 400 });
  try {
    const r = await fetch(kachelUrl(dienst, z, x, y), { signal: AbortSignal.any([req.signal, AbortSignal.timeout(30_000)]), cache: "no-store" });
    const typ = r.headers.get("content-type") ?? "";
    if (!r.ok || !typ.startsWith("image/")) return NextResponse.json({ fehler: `Luftbild-Dienst: ${r.status}` }, { status: 502 });
    return new Response(r.body, { headers: { "Content-Type": typ, "Cache-Control": "public, max-age=86400" } });
  } catch {
    return NextResponse.json({ fehler: "Luftbild-Dienst nicht erreichbar" }, { status: 502 });
  }
}

import { NextResponse } from "next/server";
import { laeuft, pipelines, starten, type Aktion } from "@/lib/pipeline";

// Pipelines aus der Datenübersicht auslösen. Nur für vertrauenswürdige Absender (siehe GRUNDRISS_AKTIONEN).
export async function POST(req: Request) {
  // x-grundriss-lokal setzt nur der Proxy (proxy.mjs), anhand der echten Absenderadresse
  if (req.headers.get("x-grundriss-lokal") !== "1")
    return NextResponse.json({ fehler: "nur lokal erlaubt" }, { status: 403 });

  const { land, aktion } = (await req.json()) as { land: string; aktion: Aktion };
  if (!/^[A-Z]{2}$/.test(land)) return NextResponse.json({ fehler: "Land fehlt" }, { status: 400 });
  if (!["laden", "aktualisieren", "neuladen", "entfernen"].includes(aktion))
    return NextResponse.json({ fehler: "unbekannte Aktion" }, { status: 400 });
  if (!pipelines(land).length)
    return NextResponse.json({ fehler: "für dieses Land gibt es keine Pipeline" }, { status: 400 });
  if (laeuft()) return NextResponse.json({ fehler: "Es läuft bereits ein Import oder ein Entfernen. Bitte warten." }, { status: 409 });

  const log = starten(land, aktion);
  return NextResponse.json({ gestartet: true, log });
}

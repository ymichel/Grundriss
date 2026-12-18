import { NextResponse } from "next/server";
import { onlinePruefen } from "@/lib/pipeline";

// Online-Prüfung von Hand anstoßen (sonst einmal täglich beim Aufruf des Datenbestands).
// Nur für vertrauenswürdige Absender (x-grundriss-lokal setzt der Proxy, siehe GRUNDRISS_AKTIONEN).
export async function POST(req: Request) {
  if (req.headers.get("x-grundriss-lokal") !== "1")
    return NextResponse.json({ fehler: "von diesem Gerät aus nicht erlaubt" }, { status: 403 });
  onlinePruefen();
  return NextResponse.json({ gestartet: true });
}

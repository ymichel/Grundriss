import { NextResponse } from "next/server";
import { aktualisierungPlanen } from "@/lib/aktualisierung";
import { pipelines } from "@/lib/pipeline";

// Prüft ein Land online und liefert je Datenart einen Vorschlag für „Aktualisieren“. Startet selbst nichts.
export async function POST(req: Request) {
  if (req.headers.get("x-grundriss-lokal") !== "1")
    return NextResponse.json({ fehler: "nur lokal erlaubt" }, { status: 403 });
  const { land } = (await req.json()) as { land?: string };
  if (!land || !/^[A-Z]{2}$/.test(land) || !pipelines(land).length)
    return NextResponse.json({ fehler: "für dieses Land gibt es keine Pipeline" }, { status: 400 });
  return NextResponse.json({ plan: await aktualisierungPlanen(land) });
}

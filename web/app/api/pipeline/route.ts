import { NextResponse } from "next/server";
import { AuftragFehler, befehl, einreihen, type Befehl } from "@/lib/auftraege";
import { pipelines, type Aktion } from "@/lib/pipeline";

const AKTIONEN: string[] = ["laden", "aktualisieren", "neuladen", "entfernen"] satisfies Aktion[];
const BEFEHLE: string[] = ["abbrechen", "pausieren", "fortsetzen", "neustarten", "vorziehen"] satisfies Befehl[];
const fehler = (text: string, status: number) => NextResponse.json({ fehler: text }, { status });

// Aufträge einreihen ({ land, aktion }) oder ändern ({ befehl, gruppe } bzw. { befehl, id }).
export async function POST(req: Request) {
  // x-grundriss-lokal setzt nur der Proxy (proxy.mjs), und nur für vertrauenswürdige Absender
  if (req.headers.get("x-grundriss-lokal") !== "1") return fehler("nur lokal erlaubt", 403);

  const a = (await req.json()) as { land?: string; aktion?: string; befehl?: string; gruppe?: number; id?: number };
  try {
    if (a.befehl !== undefined) {
      if (!BEFEHLE.includes(a.befehl)) return fehler("unbekannter Befehl", 400);
      if (!Number.isSafeInteger(a.id ?? a.gruppe)) return fehler("Auftrag fehlt", 400);
      await befehl(a.befehl as Befehl, a.id != null ? { id: a.id } : { gruppe: a.gruppe });
      return NextResponse.json({ ok: true });
    }
    if (!a.land || !/^[A-Z]{2}$/.test(a.land)) return fehler("Land fehlt", 400);
    if (!a.aktion || !AKTIONEN.includes(a.aktion)) return fehler("unbekannte Aktion", 400);
    if (!pipelines(a.land).length) return fehler("für dieses Land gibt es keine Pipeline", 400);
    return NextResponse.json({ gruppe: await einreihen(a.land, a.aktion as Aktion) });
  } catch (e) {
    if (e instanceof AuftragFehler) return fehler(e.message, 409);
    throw e;
  }
}

import { NextResponse } from "next/server";
import { AuftragFehler, befehl, einreihen, type Befehl } from "@/lib/auftraege";
import { pipelines, type Aktion, type Art } from "@/lib/pipeline";

const AKTIONEN: string[] = ["laden", "aktualisieren", "neuladen", "entfernen"] satisfies Aktion[];
const BEFEHLE: string[] = ["abbrechen", "pausieren", "fortsetzen", "neustarten", "vorziehen"] satisfies Befehl[];
const fehler = (text: string, status: number) => NextResponse.json({ fehler: text }, { status });

// Aufträge einreihen ({ land, aktion }, beim Aktualisieren auch { arten }) oder ändern ({ befehl, gruppe } bzw. { befehl, id }).
export async function POST(req: Request) {
  // x-grundriss-lokal setzt nur der Proxy (proxy.mjs), und nur für vertrauenswürdige Absender
  if (req.headers.get("x-grundriss-lokal") !== "1") return fehler("nur lokal erlaubt", 403);

  const a = (await req.json()) as { land?: string; aktion?: string; befehl?: string; gruppe?: number; id?: number; arten?: unknown };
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
    if (a.arten === undefined) return NextResponse.json({ gruppe: await einreihen(a.land, a.aktion as Aktion) });
    const moeglich: unknown[] = pipelines(a.land);
    if (a.aktion !== "aktualisieren" || !Array.isArray(a.arten) || !a.arten.length || !a.arten.every((x) => moeglich.includes(x)))
      return fehler("unbekannte Datenart", 400);
    return NextResponse.json({ gruppe: await einreihen(a.land, "aktualisieren", a.arten as Art[]) });
  } catch (e) {
    if (e instanceof AuftragFehler) return fehler(e.message, 409);
    throw e;
  }
}

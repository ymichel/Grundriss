"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

type Status = "wartet" | "laeuft" | "pausiert" | "fertig" | "fehler" | "abgebrochen" | "uebersprungen";
type Befehl = "abbrechen" | "pausieren" | "fortsetzen" | "neustarten" | "vorziehen";
export type SchrittAnsicht = {
  id: number; titel: string; phase: "download" | "import" | "entfernen"; status: Status; wunsch: "pause" | "abbruch" | null;
  nach: number[]; text: string; prozent: number | null; zeit: string; log: string;
};
export type HandlaufAnsicht = { titel: string; text: string; prozent: number | null };
export type GruppenAnsicht = { gruppe: number; titel: string; neuester: boolean; zeit: string; schritte: SchrittAnsicht[] };

const STATUS: Record<Status, string> = {
  wartet: "wartet", laeuft: "läuft", pausiert: "pausiert", fertig: "fertig", fehler: "gescheitert",
  abgebrochen: "abgebrochen", uebersprungen: "übersprungen",
};
const OFFEN: Status[] = ["wartet", "laeuft", "pausiert"];
const offen = (s: SchrittAnsicht) => OFFEN.includes(s.status);

function gruppenStatus(s: SchrittAnsicht[]): Status {
  for (const x of ["laeuft", "wartet", "pausiert", "fehler", "abgebrochen"] as const) if (s.some((y) => y.status === x)) return x;
  return "fertig";
}

// alle noch offenen Schritte, die direkt oder über Zwischenschritte auf `id` warten
function folgen(schritte: SchrittAnsicht[], id: number): SchrittAnsicht[] {
  const weg = new Set([id]);
  for (const s of schritte) if (s.nach.some((n) => weg.has(n))) weg.add(s.id); // Schritte stehen in Reihenfolge ihrer ids
  return schritte.filter((s) => s.id !== id && weg.has(s.id) && offen(s));
}

export default function Auftraege({ gruppen, vonHand, gesperrt }: { gruppen: GruppenAnsicht[]; vonHand: HandlaufAnsicht[]; gesperrt: boolean }) {
  const router = useRouter();
  const [beschaeftigt, setBeschaeftigt] = useState(false);
  const senden = async (befehl: Befehl, ziel: { gruppe?: number; id?: number }, frage?: string) => {
    if (frage && !confirm(frage)) return;
    setBeschaeftigt(true);
    try {
      const r = await fetch("/api/pipeline", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ befehl, ...ziel }),
      });
      if (!r.ok) alert((await r.json()).fehler ?? "Das hat nicht geklappt");
    } catch {
      alert("Das hat nicht geklappt");
    }
    router.refresh();
    setBeschaeftigt(false);
  };
  const knopf = (text: string, tun: () => void, gefahr = false) => (
    <button key={text} disabled={gesperrt || beschaeftigt} className={gefahr ? "gefahr" : ""} onClick={tun}>{text}</button>
  );

  const gruppenKnoepfe = (g: GruppenAnsicht) => {
    const s = g.schritte;
    const ziel = { gruppe: g.gruppe };
    const entfernt = s.some((x) => x.phase === "entfernen" && x.status === "laeuft");
    const abbrechbar = s.some((x) => offen(x) && !(x.phase === "entfernen" && x.status === "laeuft") && x.wunsch !== "abbruch");
    return (
      <span className="knoepfe inline">
        {s.some((x) => x.status === "wartet") && !s.some((x) => x.status === "laeuft") && knopf("Nach vorn", () => senden("vorziehen", ziel))}
        {s.some((x) => x.phase !== "entfernen" && (x.status === "wartet" || (x.status === "laeuft" && x.phase === "download" && !x.wunsch)))
          && knopf("Pausieren", () => senden("pausieren", ziel))}
        {s.some((x) => x.status === "pausiert" || x.wunsch === "pause") && knopf("Fortsetzen", () => senden("fortsetzen", ziel))}
        {abbrechbar && knopf("Abbrechen", () => senden("abbrechen", ziel,
          `${g.titel} abbrechen?\n\nAlle noch nicht fertigen Schritte entfallen. Was schon heruntergeladen oder importiert ist, bleibt erhalten.`
          + (entfernt ? "\n\nDas laufende Entfernen lässt sich nicht anhalten und wird noch zu Ende geführt." : "")), true)}
        {g.neuester && !s.some(offen) && s.some((x) => x.status !== "fertig") && knopf("Neu starten", () => senden("neustarten", ziel))}
      </span>
    );
  };
  const schrittKnoepfe = (g: GruppenAnsicht, x: SchrittAnsicht) => {
    const ziel = { id: x.id };
    const weg = folgen(g.schritte, x.id);
    return (
      <span className="knoepfe inline">
        {x.status === "wartet" && knopf("Nach vorn", () => senden("vorziehen", ziel))}
        {x.phase === "download" && (x.status === "wartet" || (x.status === "laeuft" && !x.wunsch)) && knopf("Pausieren", () => senden("pausieren", ziel))}
        {(x.status === "pausiert" || x.wunsch === "pause") && knopf("Fortsetzen", () => senden("fortsetzen", ziel))}
        {offen(x) && x.wunsch !== "abbruch" && !(x.phase === "entfernen" && x.status === "laeuft") && knopf("Abbrechen", () => senden("abbrechen", ziel,
          `${x.titel} abbrechen?` + (x.phase === "import" && x.status === "laeuft" ? "\n\nDer Import wird vollständig zurückgenommen, der bisherige Datenstand bleibt." : "")
          + (weg.length ? `\n\nDamit entfallen auch: ${weg.map((w) => w.titel).join(", ")}.` : "")), true)}
        {g.neuester && (x.status === "fehler" || x.status === "abgebrochen") && knopf("Neu starten", () => senden("neustarten", ziel))}
      </span>
    );
  };

  const zeile = (g: GruppenAnsicht) => {
    const st = gruppenStatus(g.schritte);
    const fertig = g.schritte.filter((s) => s.status === "fertig").length;
    const jetzt = g.schritte.filter((s) => s.status === "laeuft");
    return (
      // aktive Aufträge sind aufgeklappt; wer einen zuklappt, behält das beim Aktualisieren der Seite
      <details key={g.gruppe} open={g.schritte.some(offen)} className={`auftrag auftrag-${st}`}>
        <summary>
          <strong>{g.titel}</strong>
          <span className={`marke marke-${st}`}>{STATUS[st]}</span>
          <span className="klein">{fertig} von {g.schritte.length} {g.schritte.length === 1 ? "Schritt" : "Schritten"} fertig · {g.zeit}</span>
          <span onClick={(e) => { if (!(e.target instanceof HTMLButtonElement)) return; e.stopPropagation(); e.preventDefault(); }}>{gruppenKnoepfe(g)}</span>
          {jetzt.map((s) => <Lauf key={s.id} s={s} />)}
        </summary>
        <table>
          <tbody>
            {g.schritte.map((s) => (
              <tr key={s.id}>
                <td>{s.titel}</td>
                <td><span className={`marke marke-${s.status}`}>{STATUS[s.status]}</span></td>
                <td>{s.status === "laeuft" ? <Lauf s={s} kurz /> : <span className="klein">{s.text}{s.status === "fehler" && ` (Log: ${s.log})`}</span>}</td>
                <td className="klein">{s.zeit}</td>
                <td>{schrittKnoepfe(g, s)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    );
  };
  const aktive = gruppen.filter((g) => g.schritte.some(offen));
  const beendete = gruppen.filter((g) => !g.schritte.some(offen));
  return (
    <section className="auftraege">
      {vonHand.map((h) => (
        <div key={h.titel} className="auftrag auftrag-laeuft von-hand">
          <strong>{h.titel}</strong><span className="marke marke-laeuft">läuft</span>
          <Fortschritt text={h.text} prozent={h.prozent} />
          <span className="klein">von Hand gestartet, hier nur Anzeige</span>
        </div>
      ))}
      {aktive.length ? aktive.map(zeile) : vonHand.length === 0 && <p className="klein">Es läuft und wartet nichts.</p>}
      {beendete.length > 0 && (
        <details className="beendet"><summary className="klein">Zuletzt beendet ({beendete.length})</summary>{beendete.map(zeile)}</details>
      )}
    </section>
  );
}

function Lauf({ s, kurz = false }: { s: SchrittAnsicht; kurz?: boolean }) {
  const wunsch = s.wunsch === "pause" ? " · wird angehalten" : s.wunsch === "abbruch" ? " · wird abgebrochen" : "";
  return <Fortschritt text={[!kurz && s.titel, s.text].filter(Boolean).join(", ")} prozent={s.prozent} zusatz={wunsch} />;
}

function Fortschritt({ text, prozent, zusatz = "" }: { text: string; prozent: number | null; zusatz?: string }) {
  return (
    <span className="lauf">
      <span className="klein">{[text, prozent != null && `${Math.floor(prozent)} %`].filter(Boolean).join(", ")}{zusatz}</span>
      {prozent != null && <span className="balken"><span style={{ width: `${prozent}%` }} /></span>}
    </span>
  );
}

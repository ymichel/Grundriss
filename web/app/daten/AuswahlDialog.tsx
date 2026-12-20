"use client";

import { useEffect, useRef, useState } from "react";
import type { Vorschlag } from "@/lib/aktualisierung";

// Prüft beim Öffnen online und zeigt je Datenart, ob sich das Laden lohnt; geladen wird nur, was angehakt ist
export default function AuswahlDialog({ land, landName, titel, starten, schliessen }: {
  land: string; landName: string; titel: Record<string, string>; starten: (arten: string[]) => void; schliessen: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [plan, setPlan] = useState<Vorschlag[] | null>(null);
  const [gewaehlt, setGewaehlt] = useState<Set<string>>(new Set());
  const [fehler, setFehler] = useState<string | null>(null);

  useEffect(() => {
    dialog.current?.showModal();
    const abbruch = new AbortController();
    (async () => {
      try {
        const r = await fetch("/api/aktualisieren", {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ land }), signal: abbruch.signal,
        });
        const a = await r.json();
        if (!r.ok) throw new Error(a.fehler);
        setPlan(a.plan);
        setGewaehlt(new Set((a.plan as Vorschlag[]).filter((v) => v.laden).map((v) => v.art)));
      } catch (e) {
        if (!abbruch.signal.aborted) setFehler((e as Error).message || "Online-Prüfung fehlgeschlagen");
      }
    })();
    return () => abbruch.abort();
  }, [land]);

  const umschalten = (art: string) => setGewaehlt((g) => {
    const neu = new Set(g);
    if (!neu.delete(art)) neu.add(art);
    return neu;
  });
  return (
    <dialog ref={dialog} className="auswahl" onClose={schliessen}>
      <h2>{landName} aktualisieren</h2>
      {fehler ? <p>{fehler}</p> : !plan ? <p>Prüfe online, ob es neuere Daten gibt …</p> : (
        <>
          <p className="klein">{plan.some((v) => v.laden)
            ? "Vorgeschlagen ist, was neu ist, fehlt oder länger nicht abgeglichen wurde. Die Historie bleibt erhalten."
            : "Es ist nichts zu tun. Du kannst trotzdem einzelne Datenarten neu abgleichen."}</p>
          {plan.map((v) => (
            <label key={v.art}>
              <input type="checkbox" checked={gewaehlt.has(v.art)} onChange={() => umschalten(v.art)} />
              <span><strong>{titel[v.art]}</strong><br /><span className="klein">{v.text}</span></span>
            </label>
          ))}
        </>
      )}
      <div className="knoepfe">
        {plan && <button disabled={!gewaehlt.size} onClick={() => starten([...gewaehlt])}>Aktualisieren</button>}
        <button onClick={() => dialog.current?.close()}>Abbrechen</button>
      </div>
    </dialog>
  );
}

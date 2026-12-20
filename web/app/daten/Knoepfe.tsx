"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import AuswahlDialog from "./AuswahlDialog";

type Aktion = "laden" | "aktualisieren" | "neuladen" | "entfernen";
const TEXT: Record<Aktion, string> = {
  laden: "Laden", aktualisieren: "Aktualisieren", entfernen: "Entfernen", neuladen: "Löschen und neu laden (auch Historie)",
};

// Knöpfe für ein Land; jede Aktion gilt für alle verfügbaren Datenarten und kommt als Auftrag in die Warteschlange
export default function Knoepfe({ land, landName, arten, aktionen, gesperrt = false, offen = false }: {
  land: string; landName: string; arten: { quelle: string; titel: string }[]; aktionen: Aktion[]; gesperrt?: boolean; offen?: boolean;
}) {
  const router = useRouter();
  const [laeuft, setLaeuft] = useState(false);
  const [auswahl, setAuswahl] = useState(false);
  const liste = arten.map((a) => a.titel).join(", ");
  const FRAGE: Record<Exclude<Aktion, "aktualisieren">, string> = {
    laden: `${landName} laden?\n\nGeladen wird alles, was es für das Land gibt: ${liste}.\nDas kann je nach Land mehrere Stunden dauern.`,
    entfernen: `${landName} wirklich entfernen?\n\nGelöscht werden alle Daten des Landes samt Historie und die heruntergeladenen Rohdateien. Das lässt sich nicht rückgängig machen; ein späteres Laden lädt alles neu herunter, frühere Stände sind weg.`,
    neuladen: `${landName} löschen und neu laden?\n\nAchtung: Alle Daten, die Rohdateien UND die gesamte Historie (frühere Stände) werden gelöscht und danach neu heruntergeladen und importiert. Frühere Stände lassen sich danach nicht mehr abrufen.\n\nIm Normalfall reicht „Aktualisieren“. Löschen und neu laden ist nur nach einem Importfehler oder einer Änderung der Datenstruktur nötig.`,
  };
  const ausloesen = async (aktion: Aktion, nur?: string[]) => {
    if (aktion !== "aktualisieren" && !confirm(FRAGE[aktion])) return;
    setAuswahl(false);
    setLaeuft(true);
    try {
      const r = await fetch("/api/pipeline", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ land, aktion, arten: nur }),
      });
      if (!r.ok) alert((await r.json()).fehler ?? "Start fehlgeschlagen");
    } catch {
      alert("Start fehlgeschlagen");
    }
    // Danach steht der Auftrag in der Liste, und die Knöpfe dieses Landes bleiben bis zum Ende gesperrt
    router.refresh();
    setLaeuft(false);
  };
  const knopf = (a: Aktion) => (
    <button key={a} disabled={laeuft || gesperrt || offen} className={a === "entfernen" || a === "neuladen" ? "gefahr" : ""}
            title={gesperrt ? "Aktionen sind von diesem Gerät aus nicht erlaubt" : offen ? "Für dieses Land gibt es schon einen offenen Auftrag" : undefined}
            onClick={() => (a === "aktualisieren" ? setAuswahl(true) : ausloesen(a))}>
      {TEXT[a]}
    </button>
  );
  return (
    <div className="knoepfe">
      {aktionen.filter((a) => a !== "neuladen").map(knopf)}
      {aktionen.includes("neuladen") && (
        <details className="mehr"><summary>Mehr</summary>{knopf("neuladen")}</details>
      )}
      {auswahl && <AuswahlDialog land={land} landName={landName} titel={Object.fromEntries(arten.map((a) => [a.quelle, a.titel]))}
                                 starten={(nur) => ausloesen("aktualisieren", nur)} schliessen={() => setAuswahl(false)} />}
    </div>
  );
}

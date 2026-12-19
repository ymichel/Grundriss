"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

type Aktion = "laden" | "aktualisieren" | "neuladen" | "entfernen";
const TEXT: Record<Aktion, string> = {
  laden: "Laden", aktualisieren: "Aktualisieren", entfernen: "Entfernen", neuladen: "Zurücksetzen (Historie wird gelöscht)",
};

// Knöpfe für ein Land; jede Aktion gilt für alle verfügbaren Datenarten und kommt als Auftrag in die Warteschlange
export default function Knoepfe({ land, landName, arten, aktionen, gesperrt = false, offen = false }: {
  land: string; landName: string; arten: string[]; aktionen: Aktion[]; gesperrt?: boolean; offen?: boolean;
}) {
  const router = useRouter();
  const [laeuft, setLaeuft] = useState(false);
  const liste = arten.join(", ");
  const FRAGE: Record<Aktion, string> = {
    laden: `${landName} laden?\n\nGeladen wird alles, was es für das Land gibt: ${liste}.\nDas kann je nach Land mehrere Stunden dauern.`,
    aktualisieren: `${landName} aktualisieren?\n\nAktualisiert werden: ${liste}. Noch fehlende Datenarten werden mitgeladen, die Historie bleibt erhalten.\nDas kann je nach Land mehrere Stunden dauern.`,
    entfernen: `${landName} wirklich entfernen?\n\nGelöscht werden alle Daten des Landes samt Historie und die heruntergeladenen Rohdateien. Das lässt sich nicht rückgängig machen; ein späteres Laden lädt alles neu herunter, frühere Stände sind weg.`,
    neuladen: `${landName} zurücksetzen?\n\nAchtung: Alle Daten, die Rohdateien UND die gesamte Historie (frühere Stände) werden gelöscht und danach neu heruntergeladen und importiert. Frühere Stände lassen sich danach nicht mehr abrufen.\n\nIm Normalfall reicht „Aktualisieren“. Zurücksetzen ist nur nach einem Importfehler oder einer Änderung der Datenstruktur nötig.`,
  };
  const ausloesen = async (aktion: Aktion) => {
    if (!confirm(FRAGE[aktion])) return;
    setLaeuft(true);
    try {
      const r = await fetch("/api/pipeline", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ land, aktion }),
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
            onClick={() => ausloesen(a)}>
      {TEXT[a]}
    </button>
  );
  return (
    <div className="knoepfe">
      {aktionen.filter((a) => a !== "neuladen").map(knopf)}
      {aktionen.includes("neuladen") && (
        <details className="mehr"><summary>Mehr</summary>{knopf("neuladen")}</details>
      )}
    </div>
  );
}

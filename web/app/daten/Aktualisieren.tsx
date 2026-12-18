"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

// Lädt die Daten der Übersicht still nach (ohne Neuladen der Seite, Scrollposition bleibt),
// solange ein Lauf aktiv ist und die Seite sichtbar ist.
export default function Aktualisieren({ sekunden = 20 }: { sekunden?: number }) {
  const router = useRouter();
  useEffect(() => {
    const t = setInterval(() => {
      if (document.visibilityState === "visible") router.refresh();
    }, sekunden * 1000);
    return () => clearInterval(t);
  }, [router, sekunden]);
  return null;
}

"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

export default function OnlinePruefen({ laeuft, gesperrt }: { laeuft: boolean; gesperrt: boolean }) {
  const router = useRouter();
  const [gestartet, setGestartet] = useState(false);
  if (laeuft || gestartet) return <span className="klein"> · Prüfung läuft (dauert einige Minuten) …</span>;
  return (
    <span className="knoepfe inline">
      <button disabled={gesperrt} title={gesperrt ? "Von diesem Gerät aus nicht erlaubt (GRUNDRISS_AKTIONEN)" : undefined}
              onClick={async () => {
                setGestartet(true);
                await fetch("/api/online", { method: "POST" });
                setTimeout(() => router.refresh(), 1500);
              }}>Jetzt prüfen</button>
    </span>
  );
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import type { VersionInfo } from "@/lib/version";

// Kopfzeile: Name, Navigation, installierte Version und Hinweis auf ein Update
export default function Kopfzeile() {
  const pfad = usePathname();
  const [info, setInfo] = useState<VersionInfo | null>(null);
  const [befehl, setBefehl] = useState(false);

  useEffect(() => {
    fetch("/api/version")
      .then((r) => (r.ok ? r.json() : null))
      .then(setInfo)
      .catch(() => {});
  }, []);

  const reiter = (href: string, text: string, aktiv: boolean) => (
    <Link href={href} className={aktiv ? "aktiv" : undefined}>{text}</Link>
  );

  return (
    <header className="kopfzeile">
      <Link href="/" className="marke">
        <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
          <rect x="2" y="2" width="18" height="18" rx="2" fill="none" stroke="currentColor" strokeWidth="2" />
          <path d="M2 11h10V2M12 11v9" stroke="currentColor" strokeWidth="2" fill="none" />
        </svg>
        Grundriss
      </Link>
      <nav>
        {reiter("/", "Karte", pfad === "/")}
        {reiter("/daten", "Daten", pfad.startsWith("/daten"))}
      </nav>
      <div className="rechts">
        {info && <span>Version {info.installiert}</span>}
        {info?.update && (
          <span className="update-wrap">
            <button className="update" onClick={() => setBefehl(!befehl)}>Update auf {info.neueste} verfügbar</button>
            {befehl && (
              <div className="update-befehl" role="dialog">
                Im Ordner der <code>docker-compose.yml</code> auf der Shell:<br />
                <code>docker compose pull &amp;&amp; docker compose up -d</code>
                {info.url && <div><a href={info.url} target="_blank" rel="noreferrer">Was ist neu?</a></div>}
              </div>
            )}
          </span>
        )}
      </div>
    </header>
  );
}

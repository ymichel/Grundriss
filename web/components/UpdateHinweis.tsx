"use client";

import { useEffect, useState } from "react";
import type { VersionInfo } from "@/lib/version";

// Kleiner Hinweis unten links, wenn es eine neuere Version gibt. Das Update selbst läuft auf der Shell.
// Ausblenden gilt je Version: Bei der nächsten neuen Version erscheint der Hinweis wieder.
export default function UpdateHinweis() {
  const [info, setInfo] = useState<VersionInfo | null>(null);
  const [zu, setZu] = useState(true);

  useEffect(() => {
    fetch("/api/version")
      .then((r) => (r.ok ? r.json() : null))
      .then((i: VersionInfo | null) => {
        if (!i?.update) return;
        setInfo(i);
        setZu(localStorage.getItem("grundriss-update-ausgeblendet") === i.neueste);
      })
      .catch(() => {});
  }, []);

  if (!info || zu) return null;
  return (
    <div className="update-hinweis" role="status">
      <strong>Neue Version {info.neueste}</strong> verfügbar (installiert: {info.installiert}).{" "}
      {info.url && <a href={info.url} target="_blank" rel="noreferrer">Was ist neu?</a>}
      <div className="klein">
        Update auf der Shell im Ordner der <code>docker-compose.yml</code>:<br />
        <code>docker compose pull &amp;&amp; docker compose up -d</code>
      </div>
      <button
        aria-label="Hinweis ausblenden"
        onClick={() => { localStorage.setItem("grundriss-update-ausgeblendet", info.neueste ?? ""); setZu(true); }}
      >×</button>
    </div>
  );
}

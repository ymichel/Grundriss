// Installierte Version und Hinweis auf eine neuere Version (nur Anzeige, das Update läuft auf der Shell).
// GRUNDRISS_VERSION setzt der Image-Build (z. B. 0.1.1; "main" oder "dev" bei Entwicklungsständen).
// GRUNDRISS_UPDATE_PRUEFEN=aus schaltet die Abfrage bei GitHub ab.

const REPO = process.env.GRUNDRISS_UPDATE_REPO ?? "ymichel/Grundriss";
const CACHE_MS = 6 * 60 * 60 * 1000;

export const installiert = process.env.GRUNDRISS_VERSION ?? "dev";
export const pruefen = (process.env.GRUNDRISS_UPDATE_PRUEFEN ?? "an").toLowerCase() !== "aus";

export type VersionInfo = {
  installiert: string;
  neueste: string | null;
  update: boolean;
  url: string | null;
  geprueft: boolean;
};

const semver = (v: string) => v.replace(/^v/, "").match(/^(\d+)\.(\d+)\.(\d+)$/)?.slice(1).map(Number) ?? null;

export function neuer(a: string, b: string): boolean {
  const x = semver(a), y = semver(b);
  if (!x || !y) return false;
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] > y[i];
  return false;
}

const cache = globalThis as unknown as { grundrissVersion?: { zeit: number; neueste: string | null } };

async function neuesteVersion(): Promise<string | null> {
  if (cache.grundrissVersion && Date.now() - cache.grundrissVersion.zeit < CACHE_MS) return cache.grundrissVersion.neueste;
  let neueste: string | null = null;
  try {
    const r = await fetch(`https://api.github.com/repos/${REPO}/tags?per_page=100`, {
      headers: { accept: "application/vnd.github+json", "user-agent": "grundriss-update-check" },
      signal: AbortSignal.timeout(5000),
      cache: "no-store",
    });
    if (r.ok) {
      const tags = (await r.json()) as { name: string }[];
      for (const t of tags) {
        const v = t.name.replace(/^v/, "");
        if (semver(v) && (!neueste || neuer(v, neueste))) neueste = v;
      }
    }
  } catch {
    // kein Netz oder GitHub nicht erreichbar: kein Hinweis, später erneut versuchen
  }
  // Fehlschläge nur kurz merken, damit GitHub nicht bei jedem Seitenaufruf gefragt wird
  cache.grundrissVersion = { zeit: neueste ? Date.now() : Date.now() - CACHE_MS + 10 * 60 * 1000, neueste };
  return neueste;
}

export async function versionInfo(): Promise<VersionInfo> {
  if (!pruefen) return { installiert, neueste: null, update: false, url: null, geprueft: false };
  const neueste = await neuesteVersion();
  const update = !!neueste && neuer(neueste, installiert);
  return {
    installiert,
    neueste,
    update,
    url: update ? `https://github.com/${REPO}/releases/tag/v${neueste}` : null,
    geprueft: true,
  };
}

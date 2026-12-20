import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import Link from "next/link";
import { headers } from "next/headers";
import { datenOrdner, pool } from "@/lib/db";
import { arbeiterSicherstellen, istOffen, liste, type Schritt } from "@/lib/auftraege";
import { ARTEN as PIPELINE_ARTEN, laeuft as importerLaeuft, onlinePruefen, onlinePruefungLaeuft, pipelines } from "@/lib/pipeline";
import { LIVEKARTEN } from "@/lib/livekarten";
import { LUFTBILDER } from "@/lib/luftbild";
import Aktualisieren from "./Aktualisieren";
import Auftraege, { type GruppenAnsicht } from "./Auftraege";
import Knoepfe from "./Knoepfe";
import OnlinePruefen from "./OnlinePruefen";
import { versionInfo } from "@/lib/version";

type Fortschritt = { prozent: number | null; phase: string };

// Was ein Importer gerade tut, aus den Zeilen seiner Logdatei
function ausLog(zeilen: string[]): Fortschritt {
  const letzte = zeilen[zeilen.length - 1] ?? "";
  if (/^Wartet auf/.test(letzte)) return { prozent: null, phase: "wartet auf einen anderen Import" };
  const bruch = [...zeilen].reverse().map((z) => z.match(/(\d+)\/(\d+)/)).find(Boolean);
  const phase = /gelesen/.test(letzte) ? "Rohdaten lesen" : /Seite|geladen|abgefragt/.test(letzte) ? "Download"
    : /staging|Abgleich|Lese/.test(letzte) ? "Import in die Datenbank" : "läuft";
  const prozent = bruch && phase !== "Import in die Datenbank" ? Math.min(100, (100 * Number(bruch[1])) / Number(bruch[2])) : null;
  return { prozent, phase };
}
const logZeilen = (datei: string): string[] => {
  try { return readFileSync(datei, "utf8").trim().split("\n"); } catch { return []; }
};

// Von Hand gestartete Importer: Logdateien logs/<land>_<art>…log, in den letzten 5 Minuten geschrieben
const LOG_ART: Record<string, Art> = {
  flurstuecke: "alkis_flurstuecke", lod2: "lod2", boris: "boris", adressen: "adressen", bplan: "bplan",
};
function vonHand(): Map<string, Fortschritt> {
  const erg = new Map<string, Fortschritt>();
  const ordner = path.join(datenOrdner, "logs");
  let dateien: string[] = [];
  try { dateien = readdirSync(ordner); } catch { return erg; }
  for (const d of dateien) {
    const m = d.match(/^([a-z]{2})_(flurstuecke|lod2|boris|adressen|bplan)/);
    if (!m || Date.now() - statSync(path.join(ordner, d)).mtime.getTime() > 5 * 60 * 1000) continue;
    const zeilen = logZeilen(path.join(ordner, d));
    if (/^Fertig/.test(zeilen[zeilen.length - 1]) || /Error|Traceback|SystemExit/.test(zeilen.slice(-5).join(" "))) continue;
    erg.set(`${m[1].toUpperCase()}:${LOG_ART[m[2]]}`, ausLog(zeilen));
  }
  return erg;
}

// Aufträge der Warteschlange
const schrittLog = (s: Schritt) => `logs/${s.land.toLowerCase()}_${s.art ? PIPELINE_ARTEN[s.art].log : "entfernen"}.log`;
function schrittStand(s: Schritt): Fortschritt {
  if (s.status === "laeuft") {
    const zeilen = logZeilen(path.join(datenOrdner, schrittLog(s)));
    if (s.phase === "entfernen") return { prozent: null, phase: zeilen.length < 2 ? "wird entfernt" : `wird entfernt: ${zeilen[zeilen.length - 1]}` };
    const f = ausLog(zeilen);
    return f.phase === "läuft" ? { ...f, phase: PHASE_TITEL[s.phase] } : f;
  }
  return { prozent: null, phase: s.status === "wartet" || s.status === "pausiert" ? s.status : s.meldung ?? "" };
}
const AKTION_TITEL = { laden: "laden", aktualisieren: "aktualisieren", neuladen: "löschen und neu laden", entfernen: "entfernen" };
const PHASE_TITEL = { download: "Download", import: "Import", entfernen: "Entfernen" };
const schrittTitel = (s: Schritt) =>
  s.phase === "entfernen" ? "Entfernen" : `${ARTEN.find((a) => a.quelle === s.art)?.titel}, ${PHASE_TITEL[s.phase]}`;

// Anzeige je Zelle: der laufende, sonst der gescheiterte, pausierte oder wartende Schritt der Datenart
function jeZelle(gruppen: Schritt[][], neueste: Map<string, number>): Map<string, Fortschritt> {
  const erg = new Map<string, Fortschritt>();
  for (const g of gruppen) {
    if (neueste.get(g[0].land) !== g[0].gruppe) continue;
    for (const art of new Set(g.map((s) => s.art))) {
      const s = ["laeuft", "fehler", "pausiert", "wartet"].map((st) => g.find((x) => x.art === art && x.status === st)).find(Boolean);
      if (!art || !s) continue;
      erg.set(`${s.land}:${art}`, s.status === "fehler" ? { prozent: null, phase: `Fehlgeschlagen (Log: ${schrittLog(s)})` } : schrittStand(s));
    }
  }
  return erg;
}

// Ergebnis der Online-Prüfung für eine Zelle
function OnlineStand({ o, adressen }: {
  o?: { ergebnis: string; online: string | null; lokal: string | null; methode: string }; adressen: boolean;
}) {
  if (adressen) return <div className="klein grau">online: folgt den Flurstücken</div>;
  if (!o) return null;
  const schaetzung = o.methode.startsWith("Objektanzahl");
  const text: Record<string, string> = {
    neuer: schaetzung ? "vermutlich neuer verfügbar" : "neuer verfügbar",
    aktuell: schaetzung ? "keine Änderung erkennbar" : "aktuell",
    unbekannt: "unbekannt",
    fehler: "Prüfung fehlgeschlagen",
  };
  const titel = [o.online && `online: ${o.online}`, o.lokal && `lokal: ${o.lokal}`, `Prüfung: ${o.methode}`].filter(Boolean).join("\n");
  return (
    <div className="klein" title={titel}>
      <span className={`online online-${o.ergebnis}`}>{text[o.ergebnis] ?? o.ergebnis}</span>
      {o.ergebnis === "neuer" && o.online && <> · online {o.online}</>}
    </div>
  );
}

function Balken({ f }: { f: Fortschritt }) {
  return (
    <div className="fortschritt">
      <div className="klein">{f.phase}{f.prozent != null ? `: ${f.prozent.toLocaleString("de-DE", { maximumFractionDigits: 0 })} %` : " …"}</div>
      {f.prozent != null && <div className="balken"><div style={{ width: `${f.prozent}%` }} /></div>}
    </div>
  );
}

// Neueste Rohdaten je Land und Quelle (Ordner raw/<Land>/<Quelle>/<Datum>), um laufende Downloads zu zeigen
function rohdaten(): Map<string, { datum: string; seiten: number; geaendert: Date }> {
  const erg = new Map<string, { datum: string; seiten: number; geaendert: Date }>();
  const ls = (p: string) => { try { return readdirSync(p); } catch { return []; } };
  for (const land of ls(path.join(datenOrdner, "raw"))) {
    for (const quelle of ls(path.join(datenOrdner, "raw", land))) {
      const datum = ls(path.join(datenOrdner, "raw", land, quelle)).filter((d) => /^\d{4}-\d\d-\d\d$/.test(d)).sort().pop();
      if (!datum) {
        // LoD2: Kachelspiegel ohne Datumsordner, Stand aus index.json
        try {
          const m = statSync(path.join(datenOrdner, "raw", land, quelle, "index.json")).mtime;
          erg.set(`${land}:${quelle}`, { datum: m.toISOString().slice(0, 10), seiten: 0, geaendert: m });
        } catch { /* nichts */ }
        continue;
      }
      const ordner = path.join(datenOrdner, "raw", land, quelle, datum);
      const dateien = ls(ordner).filter((d) => d.startsWith("seite_"));
      const geaendert = dateien.length ? statSync(path.join(ordner, dateien.sort().pop()!)).mtime : statSync(ordner).mtime;
      erg.set(`${land}:${quelle}`, { datum, seiten: dateien.length, geaendert });
    }
  }
  return erg;
}

// Lokaler Datenbestand je Bundesland: was ist geladen, wie viel, welcher Stand, wann zuletzt importiert
export const dynamic = "force-dynamic";

type Art = "alkis_flurstuecke" | "adressen" | "boris" | "lod2" | "bplan";
const ARTEN: { quelle: Art; titel: string }[] = [
  { quelle: "alkis_flurstuecke", titel: "Flurstücke" },
  { quelle: "adressen", titel: "Adressen" },
  { quelle: "boris", titel: "Bodenrichtwerte" },
  { quelle: "lod2", titel: "Gebäude (LoD2)" },
  { quelle: "bplan", titel: "B-Pläne" },
];

// Bestand aus meta.bestand (der Importer zählt nach jedem Import und jedem Entfernen; live zählen dauert zu lange),
// Stand und Zeitpunkt aus dem letzten erfolgreichen Importlauf
const SQL = `
WITH lauf AS (
    SELECT DISTINCT ON (quelle, land) quelle, land, stichtag, beendet, quellenangabe, bemerkung
    FROM meta.import_lauf l WHERE status = 'ok' ORDER BY quelle, land, id DESC
)
SELECT b.land, b.quelle, b.anzahl, b.stand_daten, l.stichtag::text AS abruf, l.beendet, l.quellenangabe
FROM meta.bestand b LEFT JOIN lauf l USING (quelle, land)`;


// Hinweise je Land und Datenart, wenn nichts geladen ist
const ZELLE: Record<string, string> = {
  "BY:alkis_flurstuecke": "kostenpflichtig; Grenzen live als Karte (Parzellarkarte)", "BY:boris": "kostenpflichtig", "BY:adressen": "kostenpflichtig",
  "SN:boris": "nur Leipzig und Chemnitz; für die übrigen Kommunen kein offener Download",
  "RP:boris": "kein Download mit Werten; live als Karte, auch je Flurstück abrufbar",
  "SH:boris": "nicht offen: nur Ansicht, Weitergabe genehmigungs- und kostenpflichtig",
  "SL:boris": "nicht offen: nur Ansicht im Geoportal",
  "BW:boris": "kein Download: BORIS-BW nur zur Ansicht",
  "BW:bplan": "Regierungsbezirke Freiburg, Karlsruhe und Tübingen sowie die Stadt Stuttgart; für den übrigen Bezirk Stuttgart keine offenen Daten",
  "HB:bplan": "nur Stadt Bremen",
  "BY:bplan": "nur München, Memmingen und die Landkreise Regensburg, Amberg-Sulzbach und Cham; landesweit live als Karte (DiPlanPortal)",
  "SH:bplan": "nur Pläne, die als XPlanung vorliegen, sowie Norderstedt und Elmshorn",
  "SL:bplan": "nur Gemeinden mit eigenem Dienst",
  "SN:bplan": "nur Dresden, Chemnitz und Zwickau; landesweit live als Karte (RAPIS)",
  "RP:bplan": "nur Kommunen, die ihre Pläne dem Geoportal des Landes melden; einige große Städte wie Mainz, Trier und Ludwigshafen fehlen",
  "HE:bplan": "nur Kommunen mit eigenem Dienst",
  "NW:bplan": "nur Kommunen, die ihre Pläne dem Land melden", "TH:bplan": "nur Kommunen, die ihre Pläne dem Land melden",
  "NI:bplan": "nur die Landkreise Nienburg/Weser, Osterholz, Rotenburg (Wümme) und Stade sowie rund 45 weitere Städte und Gemeinden",
  "ST:bplan": "kein landesweiter Dienst, nur einzelne Kommunen",
};
// Grundregel: jede Landes-Pipeline sieht alle Datenarten vor. Was es nicht gibt, steht hier
// ausdrücklich; alles andere ohne Pipeline gilt als „noch nicht eingebaut“.
const NICHT_OFFEN = new Set(["BY:alkis_flurstuecke", "BY:boris", "BY:adressen", "SH:boris", "SL:boris", "BW:boris", "RP:boris"]);
const nochNicht = <><span className="marke-offen">noch nicht eingebaut</span></>;

const zahl = (n: number | string) => Number(n).toLocaleString("de-DE");
const datum = (d: string | null) => (d ? new Date(d).toLocaleDateString("de-DE") : "–");
const zeit = (d: Date | null) =>
  d ? d.toLocaleString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "–";

export default async function Datenbestand({ searchParams }: { searchParams: Promise<{ ansicht?: string }> }) {
  const gewuenscht = (await searchParams).ansicht;
  const ansicht = gewuenscht === "offen" || gewuenscht === "auftraege" || gewuenscht === "quellen" ? gewuenscht : "geladen";
  const [laender, bestand, groesse] = await Promise.all([
    pool.query<{ kuerzel: string; name: string }>("SELECT kuerzel, name FROM meta.land ORDER BY name"),
    pool.query(SQL),
    pool.query<{ g: string }>("SELECT pg_size_pretty(pg_database_size(current_database())) AS g"),
  ]);
  // Läuft gerade ein Import? (Importläufe sind bis zum Ende in einer Transaktion und deshalb unsichtbar)
  const aktiv = await pool.query<{ q: string }>(
    "SELECT query AS q FROM pg_stat_activity WHERE datname = current_database() AND state = 'active' AND pid <> pg_backend_pid()",
  );
  const tabelle: Record<Art, string> = {
    alkis_flurstuecke: "alkis.flurstueck", adressen: "adresse.adresse", boris: "boris.brw_zone",
    lod2: "gebaeude.gebaeude", bplan: "bplan.plan",
  };
  const laeuft = { rows: Object.entries(tabelle).filter(([, t]) => aktiv.rows.some((r) => r.q.includes(t)))
    .map(([quelle]) => ({ quelle })) as { quelle: string; land?: string }[] };
  const roh = rohdaten();
  // Online-Stand: Ergebnis der letzten Prüfung; ist sie älter als einen Tag, wird sie im Hintergrund neu gestartet
  const online = await pool.query<{ land: string; quelle: string; geprueft: Date; ergebnis: string; online: string | null;
                                     lokal: string | null; methode: string }>(
    "SELECT land, quelle, geprueft, ergebnis, online, lokal, methode FROM meta.online_stand",
  );
  const onlineMap = new Map(online.rows.map((o) => [`${o.land}:${o.quelle}`, o]));
  const zuletztGeprueft = online.rows.reduce<Date | null>((m, o) => (!m || o.geprueft > m ? o.geprueft : m), null);
  const pruefungLaeuft = onlinePruefungLaeuft();
  if (!pruefungLaeuft && (!zuletztGeprueft || Date.now() - zuletztGeprueft.getTime() > 24 * 60 * 60 * 1000)) onlinePruefen();
  // Pipeline-Knöpfe nur für vertrauenswürdige Absender, sonst ausgegraut (x-grundriss-lokal setzt der Proxy, siehe GRUNDRISS_AKTIONEN)
  const vonHier = (await headers()).get("x-grundriss-lokal") === "1";
  const importAktiv = importerLaeuft();
  const version = await versionInfo();
  const auftraege = await liste();
  if (auftraege.some((g) => g.some(istOffen))) await arbeiterSicherstellen();
  const neueste = new Map<string, number>();
  for (const [s] of auftraege) neueste.set(s.land, Math.max(s.gruppe, neueste.get(s.land) ?? 0));
  const offenesLand = new Set(auftraege.filter((g) => g.some(istOffen)).map((g) => g[0].land));
  // Logdateien von Aufträgen sehen aus wie die von Hand gestarteter Läufe: was gerade oder eben in der Warteschlange war, zählt nicht
  const ausAuftrag = new Set(auftraege.flat().filter((s) => s.status === "laeuft" || (s.beendet && Date.now() - s.beendet.getTime() < 6 * 60 * 1000))
    .map((s) => `${s.land}:${s.art}`));
  const handlaeufe = new Map(importAktiv ? [...vonHand()].filter(([k]) => !ausAuftrag.has(k)) : []);
  const laufend = new Map([...handlaeufe, ...jeZelle(auftraege, neueste)]);
  const auftragHier = auftraege.some((g) => g.some((s) => s.status === "laeuft" || s.status === "wartet"));
  const landName = new Map(laender.rows.map((l) => [l.kuerzel, l.name]));
  const gruppen: GruppenAnsicht[] = auftraege.map((g) => ({
    gruppe: g[0].gruppe, titel: `${landName.get(g[0].land)} ${AKTION_TITEL[g[0].aktion]}`, neuester: neueste.get(g[0].land) === g[0].gruppe,
    zeit: g.some(istOffen) ? `eingereiht ${zeit(g[0].erstellt)}`
      : `beendet ${zeit(g.reduce<Date | null>((m, s) => (s.beendet && (!m || s.beendet > m) ? s.beendet : m), null))}`,
    schritte: g.map((s) => {
      const stand = schrittStand(s);
      return {
        id: s.id, titel: schrittTitel(s), phase: s.phase, status: s.status, wunsch: s.wunsch, nach: s.nach,
        // „Flurstücke, Download“ sagt schon, was läuft
        text: (istOffen(s) && s.status !== "laeuft") || /^(Download|Import)/.test(stand.phase) ? "" : stand.phase, prozent: stand.prozent, log: schrittLog(s),
        zeit: s.beendet ? zeit(s.beendet) : s.gestartet && s.status === "laeuft" ? `seit ${zeit(s.gestartet)}` : "",
      };
    }),
  }));
  const rohHinweis = (land: string, quelle: Art, abruf: string | null) => {
    const r = roh.get(`${land}:${quelle}`);
    if (!r || (abruf && r.datum <= abruf)) return null;
    const frisch = Date.now() - r.geaendert.getTime() < 10 * 60 * 1000;
    return `Rohdaten vom ${datum(r.datum)}${r.seiten ? ` (${zahl(r.seiten)} Seiten)` : ""} ${frisch ? "werden geladen" : "noch nicht importiert"}`;
  };
  const zelle = new Map(bestand.rows.map((r) => [`${r.land}:${r.quelle}`, r]));
  // Erst die geladenen Länder, dann alle übrigen, jeweils alphabetisch
  // Status aus der Datenbank: ein Land gilt als geladen, sobald Flurstücke da sind; sonst der feste Text
  const hatDaten = (k: string) => zelle.has(`${k}:alkis_flurstuecke`);
  const hatWas = (k: string) => ARTEN.some((a) => zelle.has(`${k}:${a.quelle}`));
  const geladen = (k: string) => (hatWas(k) ? 0 : 1);
  const entfernen = new Map(auftraege.flat().filter((s) => s.phase === "entfernen" && s.status === "laeuft").map((s) => [s.land, schrittStand(s).phase]));
  const status = (k: string) =>
    hatWas(k) ? (pipelines(k).every((a) => zelle.has(`${k}:${a}`)) ? "geladen" : "teilweise geladen")
      : offenesLand.has(k) || [...laufend.keys()].some((x) => x.startsWith(k + ":") && neueste.get(k) === undefined) ? "wird geladen"
      : pipelines(k).length > 0 ? "Pipeline vorhanden, nicht geladen" : "–";
  const alle = [...laender.rows].sort((a, b) => geladen(a.kuerzel) - geladen(b.kuerzel) || a.name.localeCompare(b.name, "de"));

  return (
    <main className="datenseite">
      <h1>Lokaler Datenbestand</h1>
      <p className="klein">
        Je Land: Anzahl der aktuellen Objekte, Datenstand und Zeitpunkt des letzten Imports. Datenbank: {groesse.rows[0].g}.
        Stand der Seite: {zeit(new Date())}. Grundriss-Version: {version.installiert}
        {version.update ? <> · <strong>neue Version {version.neueste} verfügbar</strong> (Update: <code>docker compose pull &amp;&amp; docker compose up -d</code>)</>
          : version.geprueft && version.neueste ? " (aktuell)" : ""}.
      </p>
      <p className="klein">
        Leere Felder: {nochNicht} = Daten sind (vermutlich) offen, die Pipeline dafür fehlt noch ·
        „kostenpflichtig“ bzw. „nicht offen“ = wird nicht geladen · „kein Download“ = nur als Karte oder Einzelauskunft abrufbar, wird nicht geladen.
      </p>
      <p className="klein">
        Online-Stand {zuletztGeprueft ? `geprüft am ${zeit(zuletztGeprueft)}` : "noch nicht geprüft"} (automatisch einmal täglich,
        ohne Download){vonHier || pruefungLaeuft ? <OnlinePruefen laeuft={pruefungLaeuft} gesperrt={!vonHier} /> : null}
      </p>
      {(importAktiv || auftragHier || laufend.size > 0 || pruefungLaeuft) && <Aktualisieren sekunden={auftragHier ? 5 : 20} />}
      {!vonHier && <p className="klein hinweis-lauf">Laden, Aktualisieren und Entfernen sind von diesem Gerät aus gesperrt (Einstellung GRUNDRISS_AKTIONEN in config/grundriss.env).</p>}
      {importAktiv && !auftragHier && <p className="klein hinweis-lauf">
        Ein von Hand gestarteter Import läuft. Neue Aufträge kannst du trotzdem einreihen; ihr Import beginnt, wenn er fertig ist.
      </p>}
      <nav className="tabs">
        <Link href="/daten" className={ansicht === "geladen" ? "aktiv" : ""}>
          Geladen ({alle.filter((l) => geladen(l.kuerzel) === 0).length})
        </Link>
        <Link href="/daten?ansicht=offen" className={ansicht === "offen" ? "aktiv" : ""}>
          Nicht geladen ({alle.filter((l) => geladen(l.kuerzel) === 1).length})
        </Link>
        <Link href="/daten?ansicht=auftraege" className={ansicht === "auftraege" ? "aktiv" : ""}>
          Aufträge ({offenesLand.size + handlaeufe.size})
        </Link>
        <Link href="/daten?ansicht=quellen" className={ansicht === "quellen" ? "aktiv" : ""}>Quellen</Link>
      </nav>
      {ansicht === "auftraege" && <Auftraege gruppen={gruppen} gesperrt={!vonHier} vonHand={[...handlaeufe].map(([k, f]) => {
        const [land, art] = k.split(":");
        return { titel: `${landName.get(land)}, ${ARTEN.find((a) => a.quelle === art)?.titel}`, text: f.phase, prozent: f.prozent };
      })} />}
      {(ansicht === "geladen" || ansicht === "offen") && <table className="bestand">
        <thead>
          <tr><th>Land</th><th>Status</th>{ARTEN.map((a) => <th key={a.quelle}>{a.titel}</th>)}<th>Luftbilder</th></tr>
        </thead>
        {[
          { titel: "Geladen", gruppe: alle.filter((l) => geladen(l.kuerzel) === 0) },
          { titel: "Nicht geladen", gruppe: alle.filter((l) => geladen(l.kuerzel) === 1) },
        ].filter(({ titel }) => (titel === "Geladen") === (ansicht === "geladen")).map(({ titel, gruppe }) => (
          <tbody key={titel} className={titel === "Geladen" ? "gruppe-geladen" : "gruppe-offen"}>
          {gruppe.map((l) => (
            <tr key={l.kuerzel} className={"status-" + (hatDaten(l.kuerzel) ? "ok" : pipelines(l.kuerzel).length > 0 ? "vorbereitet" : "offen")}>
              <th>
                {l.name}
                {pipelines(l.kuerzel).length > 0 && (
                  <Knoepfe land={l.kuerzel} landName={l.name} gesperrt={!vonHier} offen={offenesLand.has(l.kuerzel)}
                           arten={ARTEN.filter((a) => pipelines(l.kuerzel).includes(a.quelle))}
                           aktionen={hatWas(l.kuerzel) ? ["aktualisieren", "entfernen", "neuladen"] : ["laden"]} />
                )}
              </th>
              <td className="statuszelle">
                {status(l.kuerzel)}
                {entfernen.has(l.kuerzel) && <div className="klein">{entfernen.get(l.kuerzel)}</div>}
              </td>
              {ARTEN.map((a) => {
                const z = zelle.get(`${l.kuerzel}:${a.quelle}`);
                const lauf = laeuft.rows.find((r) => r.quelle === a.quelle);
                const hinweis = rohHinweis(l.kuerzel, a.quelle, z?.abruf ?? null);
                const online = onlineMap.get(`${l.kuerzel}:${a.quelle}`); // gilt nur, wenn seitdem nicht neu importiert wurde
                const f = laufend.get(`${l.kuerzel}:${a.quelle}`);
                if (!z && f) return <td key={a.quelle}><Balken f={f} /></td>;
                if (!z) return (
                  <td key={a.quelle} className="leer">
                    {lauf && entfernen.size === 0 && roh.has(`${l.kuerzel}:${a.quelle}`) ? "Import läuft"
                      : hinweis ?? ZELLE[`${l.kuerzel}:${a.quelle}`] ?? (NICHT_OFFEN.has(`${l.kuerzel}:${a.quelle}`) ? "nicht offen"
                        : pipelines(l.kuerzel).includes(a.quelle) ? "–" : nochNicht)}
                  </td>
                );
                return (
                  <td key={a.quelle}>
                    <strong>{zahl(z.anzahl)}</strong>
                    {a.quelle === "boris" && z.stand_daten && <div>{z.stand_daten}</div>}
                    {a.quelle === "bplan" && z.stand_daten && <div>{z.stand_daten}</div>}
                    {ZELLE[`${l.kuerzel}:${a.quelle}`] && <div className="klein">{ZELLE[`${l.kuerzel}:${a.quelle}`]}</div>}
                    {a.quelle === "alkis_flurstuecke" && z.stand_daten && <div>jüngste Fortführung {datum(z.stand_daten)}</div>}
                    <div className="klein">Stand {datum(z.abruf)} · importiert {zeit(z.beendet)}</div>
                    <OnlineStand o={online && (!z.beendet || online.geprueft > z.beendet) ? online : undefined} adressen={a.quelle === "adressen"} />
                    {f ? <Balken f={f} /> : hinweis && <div className="klein">{hinweis}</div>}
                  </td>
                );
              })}
              <td className={LUFTBILDER[l.kuerzel] ? "" : "leer"}>{LUFTBILDER[l.kuerzel]
                ? <>Dienst (DOP 20 cm)<div className="klein">live von {LUFTBILDER[l.kuerzel].anbieter}, nicht lokal</div></> : nochNicht}</td>
            </tr>
          ))}
          </tbody>
        ))}
      </table>}

      {ansicht === "quellen" && <section className="reiter-inhalt">
      <p className="klein">Die geladenen Daten stammen von den Vermessungsverwaltungen, Gutachterausschüssen und Planungsbehörden
        der Länder. Quellenvermerk und Lizenz je Datenart:</p>
      <table className="quellen">
        <tbody>
          {alle.filter((l) => hatWas(l.kuerzel)).map((l) => (
            <tr key={l.kuerzel}>
              <th>{l.name}</th>
              <td>{ARTEN.map((a) => zelle.get(`${l.kuerzel}:${a.quelle}`)).filter((z) => z?.quellenangabe)
                .map((z) => <div key={z!.quelle} className="klein"><strong>{ARTEN.find((a) => a.quelle === z!.quelle)?.titel}:</strong> {z!.quellenangabe}</div>)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>Karten live</h3>
      <table className="quellen">
        <tbody>
          {Object.values(LIVEKARTEN).map((k) => (
            <tr key={k.land + k.titel}><th>{landName.get(k.land)}, {k.titel}</th><td className="klein">{k.quelle} ({k.hinweis})</td></tr>
          ))}
        </tbody>
      </table>

      <h3 id="luftbilder">Luftbilder</h3>
      <table className="quellen">
        <tbody>
          {laender.rows.filter((l) => LUFTBILDER[l.kuerzel]).map((l) => (
            <tr key={l.kuerzel}><th>{l.name}</th><td className="klein">{LUFTBILDER[l.kuerzel].quelle}</td></tr>
          ))}
        </tbody>
      </table>
      </section>}
    </main>
  );
}

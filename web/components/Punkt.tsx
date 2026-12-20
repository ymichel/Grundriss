import type { Geometry } from "geojson";
import { diplanAuskunft } from "@/lib/livekarten";

export type PunktDaten = {
  land: string; lon: number; lat: number; quellen: string[]; gebaeude_geladen: boolean;
  plaene: { plan_id: string; name: string; art: string | null; stand: string; festgesetzt_am: string | null; gemeinde: string | null;
            inhalt: string | null; dokument_url: string | null; geometrie: Geometry }[];
  gebaeude: { gebaeude_id: string; funktion: string | null; klasse: string; dachform: string | null; hoehe: number | null;
              grundflaeche: number; geometrie: Geometry }[];
};

const STAND: Record<string, string> = { festgesetzt: "festgesetzt", im_verfahren: "im Verfahren", ausser_kraft: "außer Kraft" };
const zahl = (n: number, stellen = 0) => n.toLocaleString("de-DE", { maximumFractionDigits: stellen });

// Auskunft zu einem angeklickten Punkt in Ländern ohne offene Flurstücke
export default function Punkt({ d }: { d: PunktDaten }) {
  return (
    <>
      <p className="hinweis">In {d.land} sind Flurstücke und Bodenrichtwerte kostenpflichtig. Deshalb gibt es hier keinen Steckbrief, sondern
        nur Pläne und Gebäude an der angeklickten Stelle.</p>
      <h2>Bebauungsplan</h2>
      {d.plaene.map((p) => (
        <div key={p.plan_id} className={"zone" + (p.stand !== "festgesetzt" ? " inaktiv" : "")}>
          <strong>{p.name}</strong> · {STAND[p.stand]}
          {p.festgesetzt_am && ` ${p.stand === "festgesetzt" ? "seit" : "vom"} ${new Date(p.festgesetzt_am).toLocaleDateString("de-DE")}`}
          <div className="klein">
            {[p.art, p.gemeinde, p.inhalt].filter(Boolean).join(" · ")}
            {p.dokument_url && <> · <a href={p.dokument_url} target="_blank" rel="noreferrer">Planurkunde</a></>}
          </div>
        </div>
      ))}
      {!d.plaene.length && <p className="hinweis">Hier ist kein Plan geladen. Offene Plandaten gibt es nur von einzelnen Städten und
        Landkreisen; ob ein Plan gilt, ist deshalb offen.</p>}
      {d.land === "Bayern" && <p className="klein">
        <a href={diplanAuskunft(d.lon, d.lat)} target="_blank" rel="noreferrer">Auskunft des DiPlanPortals zu dieser Stelle</a>
        {" "}(landesweit, aber noch nicht alle Gemeinden)</p>}
      <h2>Gebäude</h2>
      {d.gebaeude.map((g) => (
        <div key={g.gebaeude_id} className="zone">
          <strong>{g.funktion ?? "Gebäude"}</strong>{g.klasse === "neben" ? " (Nebengebäude)" : ""}
          <div className="klein">
            Grundfläche {zahl(g.grundflaeche)} m²{g.hoehe != null && ` · ${zahl(g.hoehe, 1)} m hoch`}{g.dachform ? ` · ${g.dachform}` : ""}
          </div>
        </div>
      ))}
      {!d.gebaeude.length && <p className="hinweis">
        {d.gebaeude_geladen ? "An dieser Stelle ist kein Gebäude erfasst." : "Für dieses Land sind noch keine Gebäude geladen."}</p>}
      {d.quellen.length > 0 && <div className="quellen">Quellen: {d.quellen.join(" · ")}</div>}
    </>
  );
}

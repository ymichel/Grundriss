"use client";

import maplibregl, { type GeoJSONSource, type Map as MlMap } from "maplibre-gl";
import { brwRpAuskunft, LIVEKARTEN, rapisAuskunft } from "@/lib/livekarten";
import { luftbildKachel } from "@/lib/luftbild";
import Punkt, { type PunktDaten } from "./Punkt";
import { useEffect, useRef, useState } from "react";
import type { Geometry as GeoJSONGeometry } from "geojson";

// Kacheln über den Proxy desselben Servers (proxy.mjs), damit nur ein Port nötig ist
const MARTIN = process.env.NEXT_PUBLIC_MARTIN_URL ?? (typeof window !== "undefined" ? `${window.location.origin}/tiles` : "");
const BASEMAP =
  "https://sgx.geodatenzentrum.de/wmts_basemapde/tile/1.0.0/de_basemapde_web_raster_grau/default/GLOBAL_WEBMERCATOR/{z}/{y}/{x}.png";

const LAENDER: Record<string, string> = {
  BE: "Berlin", BB: "Brandenburg", HE: "Hessen", BW: "Baden-Württemberg", BY: "Bayern", HB: "Bremen",
  HH: "Hamburg", MV: "Mecklenburg-Vorpommern", NI: "Niedersachsen", NW: "Nordrhein-Westfalen",
  RP: "Rheinland-Pfalz", SL: "Saarland", SN: "Sachsen", ST: "Sachsen-Anhalt", SH: "Schleswig-Holstein", TH: "Thüringen",
};

type Steckbrief = {
  flurstueck: {
    version_id: number; land: string; kennzeichen: string; gemarkung: string | null; flur: string | null;
    zaehler: string | null; nenner: string | null; gemeinde: string | null; amtliche_flaeche: number | null;
    lage: string | null; nutzung_text: string | null; gueltig_von: string; geometrie: GeoJSONGeometry; lon: number; lat: number;
  };
  bodenwert: { stichtag: string | null; brw: number | null; bodenwert: number | null; abdeckung: number | null;
               anzahl_zonen: number; ueberlagert: boolean } | null;
  zonen: { zonen_nr: string; zonen_name: string | null; brw: number | null; entwicklungszustand: string | null;
           nutzung: string | null; gfz: number | null; flaeche_m2: number; flaeche_wirksam_m2: number;
           regel: string | null }[];
  alternativen: { zonen_nr: string; zonen_name: string | null; brw: number; nutzung: string | null; gfz: number | null;
                  ersetzt_zone: string; flaeche_m2: number; bodenwert: number }[];
  bplan_geladen: boolean;
  plaene: { plan_id: string; name: string; art: string | null; stand: string; festgesetzt_am: string | null;
            inhalt: string | null; dokument_url: string | null; grz: number | null; gfz: number | null; anteil: number;
            lizenz: string | null }[];
  bebauung: {
    ueberbaut_haupt: number; ueberbaut_gesamt: number; grz_haupt: number | null; grz_gesamt: number | null;
    anzahl: number; hoehe_max: number | null;
    gebaeude: { id: string; funktion: string | null; klasse: string; dachform: string | null; hoehe: number | null;
                grundflaeche: number; auf_flurstueck: number }[];
  } | null;
  quellen: string[];
};

type Treffer = {
  land: string; strasse: string; hausnummer: string | null; plz: string | null; ort: string | null;
  lon: number; lat: number; flurstueck: string | null;
};

const euro = (n: number | null | undefined, stellen = 0) =>
  n == null ? "–" : n.toLocaleString("de-DE", { style: "currency", currency: "EUR", maximumFractionDigits: stellen });
const zahl = (n: number | null | undefined, stellen = 0) =>
  n == null ? "–" : n.toLocaleString("de-DE", { maximumFractionDigits: stellen });
const AMPEL: Record<string, { text: string; farbe: string }> = {
  reserve: { text: "Reserve", farbe: "#2e7d32" },
  nahe: { text: "nahe am Limit", farbe: "#f9a825" },
  darueber: { text: "darüber", farbe: "#c62828" },
};
const ampel = (ist: number | null | undefined, zul: number | null | undefined) =>
  ist == null || zul == null ? null : ist > zul ? "darueber" : ist >= 0.8 * zul ? "nahe" : "reserve";
const datum = (d: string | null | undefined) => (d ? new Date(d).toLocaleDateString("de-DE") : "–");

const LUFTBILD_AB = 13;
const BPLAN_AB = LIVEKARTEN.diplan.ab;

// Adresse ändern, ohne dass der Next-Router davon erfährt: Mit fremdem Zustand würde er die Seite neu
// abgleichen, und danach kämen weder die Kartenposition (#…) noch die Auswahl in der URL an.
function urlSetzen(url: URL) {
  window.history.replaceState(window.history.state, "", url);
}

export default function Karte() {
  const container = useRef<HTMLDivElement>(null);
  const gewaehlt = useRef<string | null>(null);
  const startHash = useRef<string | null>(null);
  const karte = useRef<MlMap | null>(null);
  const [zoom, setZoom] = useState(6);
  const [brwSichtbar, setBrwSichtbar] = useState(false);
  const [abgleichSichtbar, setAbgleichSichtbar] = useState(false);
  const [luftbildSichtbar, setLuftbildSichtbar] = useState(false);
  const [bplanSichtbar, setBplanSichtbar] = useState(false);
  const [punkt, setPunkt] = useState<PunktDaten | null>(null);
  const [daten, setDaten] = useState<Steckbrief | null>(null);
  const [laedt, setLaedt] = useState(false);
  const waehlenRef = useRef<(id: string | number, hinzoomen?: boolean) => void>(() => {});
  const [suche, setSuche] = useState("");
  const [treffer, setTreffer] = useState<Treffer[]>([]);

  // Adresssuche mit kurzer Verzögerung beim Tippen
  useEffect(() => {
    if (suche.trim().length < 3) { setTreffer([]); return; }
    const t = setTimeout(async () => {
      const r = await fetch(`/api/suche?q=${encodeURIComponent(suche)}`);
      if (r.ok) setTreffer((await r.json()).treffer);
    }, 200);
    return () => clearTimeout(t);
  }, [suche]);

  const trefferWaehlen = (t: Treffer) => {
    setTreffer([]);
    setSuche(`${t.strasse} ${t.hausnummer ?? ""}, ${t.ort ?? ""}`.trim());
    if (t.flurstueck) waehlenRef.current(t.flurstueck, true);
    else karte.current?.flyTo({ center: [t.lon, t.lat], zoom: 18 });
  };

  useEffect(() => {
    if (!container.current) return;
    // Startposition aus der URL (#zoom/breite/länge), damit Links auf eine Stelle zeigen können
    // Beim ersten Aufruf merken: Beim zweiten Durchlauf (React-Entwicklungsmodus) hat die erste Karte die URL
    // schon überschrieben
    // Ohne Position in der URL: zuletzt gezeigter Ausschnitt in diesem Tab (z. B. nach einem Wechsel zu „Daten“)
    startHash.current ??= window.location.hash || sessionStorage.getItem("karte-position") || "";
    const [z, lat, lng] = startHash.current.slice(1).split("/").map(Number);
    const ausHash = [z, lat, lng].every(Number.isFinite) && z > 0;
    maplibregl.addProtocol("luftbild", luftbildKachel);
    const map = new maplibregl.Map({
      container: container.current,
      // ohne Position in der URL: ganz Deutschland
      center: ausHash ? [lng, lat] : [10.45, 51.16],
      zoom: ausHash ? z : 5,
      maxZoom: 20,
      hash: true, // Position laufend in die URL schreiben, z. B. #17/52.57/13.43
      style: {
        version: 8,
        sources: {
          laender: { type: "geojson", data: "/api/laender" },
          basemap: {
            type: "raster", tiles: [BASEMAP], tileSize: 256, maxzoom: 18,
            attribution: "Grundkarte © GeoBasis-DE / BKG (basemap.de, CC BY 4.0)",
          },
          luftbild: {
            type: "raster", tileSize: 256, minzoom: 8, maxzoom: 21, bounds: [5.8, 47.2, 15.1, 55.1],
            tiles: ["luftbild://{z}/{x}/{y}"],
            attribution: 'Luftbilder: Landesvermessungen, <a href="/daten?ansicht=quellen#luftbilder">Quellen je Land</a>',
          },
          parzellen: {
            type: "raster", tileSize: 512, minzoom: LIVEKARTEN.parzellen.ab, maxzoom: 19, bounds: [...LIVEKARTEN.parzellen.bounds],
            tiles: [LIVEKARTEN.parzellen.tiles], attribution: LIVEKARTEN.parzellen.quelle,
          },
          diplan: {
            type: "raster", tileSize: 512, minzoom: LIVEKARTEN.diplan.ab, maxzoom: 19, bounds: [...LIVEKARTEN.diplan.bounds],
            tiles: [LIVEKARTEN.diplan.tiles], attribution: LIVEKARTEN.diplan.quelle,
          },
          rapis: {
            type: "raster", tileSize: 512, minzoom: LIVEKARTEN.rapis.ab, maxzoom: 19, bounds: [...LIVEKARTEN.rapis.bounds],
            tiles: [LIVEKARTEN.rapis.tiles], attribution: LIVEKARTEN.rapis.quelle,
          },
          "brw-rp": {
            type: "raster", tileSize: 512, minzoom: LIVEKARTEN.brwRp.ab, maxzoom: 19, bounds: [...LIVEKARTEN.brwRp.bounds],
            tiles: [LIVEKARTEN.brwRp.tiles], attribution: LIVEKARTEN.brwRp.quelle,
          },
          bplaene: { type: "vector", url: `${MARTIN}/bplaene` },
          flurstuecke: {
            type: "vector", url: `${MARTIN}/flurstuecke`,
            // Flurstücke, Bodenrichtwerte und Gebäude kommen je Land aus anderer Quelle: Vermerke stehen auf /daten
            attribution: 'Flurstücke, Bodenrichtwerte, Gebäude: amtliche Daten der Länder, <a href="/daten?ansicht=quellen">Quellen je Land</a>',
          },
          brw: {
            type: "vector", url: `${MARTIN}/brw`,
          },
          gebaeude: {
            type: "vector", url: `${MARTIN}/gebaeude`,
          },
          abgleich: { type: "vector", url: `${MARTIN}/grz_abgleich` },
          auswahl: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
        },
        layers: [
          { id: "hintergrund", type: "background", paint: { "background-color": "#eef0f2" } },
          { id: "basemap", type: "raster", source: "basemap" },
          { id: "luftbild", type: "raster", source: "luftbild", minzoom: LUFTBILD_AB, layout: { visibility: "none" } },
          // Nicht geladene Bundesländer verblassen
          // ladbar: hell; offen ohne Pipeline: grau; kostenpflichtig: grau mit roter Schraffur
          { id: "laender-verblasst", type: "fill", source: "laender", filter: ["all", ["!", ["get", "geladen"]], ["!=", ["get", "zustand"], "teilweise"]],
            paint: {
              "fill-color": ["match", ["get", "zustand"], "ladbar", "#f3f4f6", "#c9cdd3"],
              "fill-opacity": ["interpolate", ["linear"], ["zoom"], 5, 0.9, 9, 0.85, 13, 0.7],
            } },
          // Pläne und Gebäude geladen, Flurstücke kostenpflichtig: heller Schleier, der beim Heranzoomen verschwindet
          { id: "laender-teilweise", type: "fill", source: "laender", maxzoom: 13, filter: ["==", ["get", "zustand"], "teilweise"],
            paint: { "fill-color": "#f3f4f6", "fill-opacity": ["interpolate", ["linear"], ["zoom"], 5, 0.7, 13, 0] } },
          { id: "laender-kosten", type: "fill", source: "laender", filter: ["==", ["get", "zustand"], "kostenpflichtig"],
            paint: { "fill-pattern": "schraffur" } },
          { id: "laender-grenze", type: "line", source: "laender", maxzoom: 12,
            paint: { "line-color": "#9ca3af", "line-width": 0.8 } },
          // geladene Länder zusätzlich mit kräftiger Umrandung
          { id: "laender-geladen-rand", type: "line", source: "laender", maxzoom: 12, filter: ["get", "geladen"],
            paint: { "line-color": "#1d4ed8", "line-width": ["interpolate", ["linear"], ["zoom"], 5, 1.5, 10, 2.5], "line-opacity": 0.8 } },
          { id: "laender-teilweise-rand", type: "line", source: "laender", maxzoom: 12, filter: ["==", ["get", "zustand"], "teilweise"],
            paint: { "line-color": "#1d4ed8", "line-width": 1.5, "line-dasharray": [3, 2], "line-opacity": 0.8 } },
          { id: "parzellen", type: "raster", source: "parzellen", minzoom: LIVEKARTEN.parzellen.ab },
          { id: "diplan", type: "raster", source: "diplan", minzoom: LIVEKARTEN.diplan.ab, layout: { visibility: "none" } },
          { id: "rapis", type: "raster", source: "rapis", minzoom: LIVEKARTEN.rapis.ab, layout: { visibility: "none" } },
          { id: "brw-rp", type: "raster", source: "brw-rp", minzoom: LIVEKARTEN.brwRp.ab, layout: { visibility: "none" } },
          {
            id: "bplan-flaeche", type: "fill", source: "bplaene", "source-layer": "bplaene", layout: { visibility: "none" },
            paint: { "fill-color": ["match", ["get", "stand"], "festgesetzt", "#7c3aed", "im_verfahren", "#0891b2", "#9ca3af"], "fill-opacity": 0.12 },
          },
          {
            id: "bplan-linie", type: "line", source: "bplaene", "source-layer": "bplaene", layout: { visibility: "none" },
            paint: { "line-color": ["match", ["get", "stand"], "festgesetzt", "#7c3aed", "im_verfahren", "#0891b2", "#9ca3af"], "line-width": 1.2 },
          },
          {
            id: "brw-flaeche", type: "fill", source: "brw", "source-layer": "brw",
            layout: { visibility: "none" },
            paint: {
              "fill-opacity": 0.35,
              "fill-color": ["interpolate", ["linear"], ["coalesce", ["get", "brw"], 0],
                0, "#f7fbff", 50, "#c6dbef", 200, "#6baed6", 600, "#2171b5", 1500, "#08306b"],
            },
          },
          {
            id: "brw-linie", type: "line", source: "brw", "source-layer": "brw",
            layout: { visibility: "none" }, paint: { "line-color": "#08306b", "line-width": 0.8 },
          },
          {
            id: "flurstuecke-flaeche", type: "fill", source: "flurstuecke", "source-layer": "flurstuecke",
            paint: { "fill-color": "#d9822b", "fill-opacity": 0.04 },
          },
          {
            id: "flurstuecke-linie", type: "line", source: "flurstuecke", "source-layer": "flurstuecke",
            paint: { "line-color": "#b35c00", "line-width": ["interpolate", ["linear"], ["zoom"], 14, 0.4, 18, 1.4] },
          },
          {
            id: "abgleich", type: "fill", source: "abgleich", "source-layer": "grz_abgleich",
            layout: { visibility: "none" },
            paint: {
              "fill-color": ["match", ["get", "ampel"], "reserve", "#2e7d32", "nahe", "#f9a825", "darueber", "#c62828", "#999999"],
              "fill-opacity": 0.45,
            },
          },
          {
            id: "gebaeude", type: "fill", source: "gebaeude", "source-layer": "gebaeude",
            paint: {
              "fill-color": ["match", ["get", "grz_klasse"], "haupt", "#7a7a7a", "neben", "#b8b8b8", "#dddddd"],
              "fill-opacity": 0.55, "fill-outline-color": "#555555",
            },
          },
          {
            id: "auswahl-flaeche", type: "fill", source: "auswahl",
            paint: { "fill-color": "#ffcc00", "fill-opacity": 0.35 },
          },
          {
            id: "auswahl-linie", type: "line", source: "auswahl",
            paint: { "line-color": "#c81e1e", "line-width": 2.5 },
          },
        ],
      },
    });
    map.addControl(new maplibregl.NavigationControl(), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    map.on("zoom", () => setZoom(map.getZoom()));
    setZoom(map.getZoom());
    // ohne Position in der URL: ganz Deutschland passend zur Fenstergröße
    if (!ausHash) map.fitBounds([5.87, 47.27, 15.04, 55.06], { padding: 20, duration: 0 });
    const positionMerken = () => {
      const m = map.getCenter();
      sessionStorage.setItem("karte-position", `#${map.getZoom().toFixed(2)}/${m.lat.toFixed(5)}/${m.lng.toFixed(5)}`);
    };
    positionMerken();
    map.on("moveend", positionMerken);
    map.on("mousemove", "flurstuecke-flaeche", () => (map.getCanvas().style.cursor = "pointer"));
    map.on("mouseleave", "flurstuecke-flaeche", () => (map.getCanvas().style.cursor = ""));
    const waehlen = async (id: string | number, hinzoomen = false) => {
      gewaehlt.current = String(id);
      setLaedt(true);
      try {
        const r = await fetch(`/api/flurstueck/${id}`);
        if (!r.ok) return;
        const d: Steckbrief = await r.json();
        setPunkt(null);
        setDaten(d);
        (map.getSource("auswahl") as GeoJSONSource).setData({
          type: "Feature", properties: {}, geometry: d.flurstueck.geometrie,
        });
        // Auswahl in der URL merken (?flurstueck=<id>), damit der Steckbrief verlinkbar ist
        const url = new URL(window.location.href);
        url.searchParams.set("flurstueck", String(id));
        urlSetzen(url);
        if (hinzoomen) {
          const b = new maplibregl.LngLatBounds();
          const koordinaten = (g: unknown): void => {
            if (Array.isArray(g) && typeof g[0] === "number") b.extend(g as [number, number]);
            else if (Array.isArray(g)) g.forEach(koordinaten);
          };
          koordinaten((d.flurstueck.geometrie as { coordinates: unknown }).coordinates);
          map.fitBounds(b, { padding: 80, maxZoom: 18, duration: 0 });
        }
      } finally {
        setLaedt(false);
      }
    };
    waehlenRef.current = waehlen;
    map.on("click", "flurstuecke-flaeche", (e) => {
      const id = e.features?.[0]?.id;
      if (id == null) return;
      // Klick auf das schon gewählte Flurstück hebt die Auswahl auf
      if (String(id) === gewaehlt.current) {
        gewaehlt.current = null;
        setDaten(null);
        (map.getSource("auswahl") as GeoJSONSource).setData({ type: "FeatureCollection", features: [] });
        const url = new URL(window.location.href);
        url.searchParams.delete("flurstueck");
        urlSetzen(url);
        return;
      }
      waehlen(id);
    });
    // Länder ohne offene Flurstücke: Pläne und Gebäude an der angeklickten Stelle
    map.on("click", async (e) => {
      if (map.getZoom() < 13 || map.queryRenderedFeatures(e.point, { layers: ["flurstuecke-flaeche"] }).length) return;
      const r = await fetch(`/api/punkt?lon=${e.lngLat.lng}&lat=${e.lngLat.lat}`);
      const d: PunktDaten | { land: null } | null = r.ok ? await r.json() : null;
      if (!d?.land) return;
      gewaehlt.current = null;
      setDaten(null);
      setPunkt(d);
      (map.getSource("auswahl") as GeoJSONSource).setData({
        type: "FeatureCollection",
        features: (d.gebaeude.length ? d.gebaeude : d.plaene.slice(0, 1)).map((g) => ({ type: "Feature", properties: {}, geometry: g.geometrie })),
      });
      const url = new URL(window.location.href);
      url.searchParams.delete("flurstueck");
      urlSetzen(url);
    });
    const start = new URLSearchParams(window.location.search).get("flurstueck");
    // nicht auf "load" warten: das kommt erst, wenn alle Kacheln da sind (bei ganz Deutschland dauert das)
    if (start && /^\d+$/.test(start)) map.once("style.load", () => waehlen(start, !ausHash));
    karte.current = map;
    // Beim Ende des Stil-Ladens den aktuellen Stand der Ebenen-Schalter anwenden (nicht den beim Start)
    map.once("load", () => ebenenRef.current());
    // Schraffur für kostenpflichtige Länder
    {
      const n = 12, px = new Uint8Array(n * n * 4);
      for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
        const i = (y * n + x) * 4, strich = (x + y) % n < 2;
        px.set(strich ? [185, 28, 28, 150] : [0, 0, 0, 0], i);
      }
      map.addImage("schraffur", { width: n, height: n, data: px });
    }
    return () => map.remove();
  }, []);

  // Sichtbarkeit setzen. isStyleLoaded() ist false, solange irgendeine Kachel lädt (z. B. ein langsamer
  // Luftbild-Server), und vor dem Laden wirft setLayoutProperty. Deshalb: versuchen; klappt es nicht, wendet
  // der load-Handler oben später den dann aktuellen Stand an.
  const ebenen = () => {
    const map = karte.current;
    if (!map) return;
    const stand: [string[], boolean][] = [
      [["brw-rp", "brw-flaeche", "brw-linie"], brwSichtbar],
      [["abgleich"], abgleichSichtbar],
      [["luftbild"], luftbildSichtbar],
      [["diplan", "rapis", "bplan-flaeche", "bplan-linie"], bplanSichtbar],
    ];
    try {
      for (const [ids, an] of stand)
        for (const id of ids) if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", an ? "visible" : "none");
      // Der Schleier über nicht geladenen Ländern soll das Luftbild nicht verdecken
      for (const id of ["laender-verblasst", "laender-kosten"])
        if (map.getLayer(id)) map.setLayerZoomRange(id, 0, luftbildSichtbar ? LUFTBILD_AB : 24);
    } catch {
      /* Stil noch nicht geladen */
    }
  };
  const ebenenRef = useRef(ebenen);
  ebenenRef.current = ebenen;
  useEffect(ebenen, [brwSichtbar, abgleichSichtbar, luftbildSichtbar, bplanSichtbar]);

  const grzSpeichern = async (land: string, planId: string, wert: string) => {
    const grz = wert.trim() === "" ? null : Number(wert.replace(",", "."));
    const r = await fetch(`/api/bplan/${land}/${encodeURIComponent(planId)}`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ grz }),
    });
    if (!r.ok) { alert((await r.json()).fehler ?? "Speichern fehlgeschlagen"); return; }
    if (daten) await waehlenRef.current?.(daten.flurstueck.version_id);
    // Kacheln der Abgleich-Ebene neu laden
    const quelle = karte.current?.getSource("abgleich") as { setUrl?: (u: string) => void } | undefined;
    quelle?.setUrl?.(`${MARTIN}/grz_abgleich?t=${Date.now()}`);
  };

  const f = daten?.flurstueck;
  const b = daten?.bodenwert;
  const alt = (nr: string) => daten?.alternativen.find((a) => a.zonen_nr === nr);

  return (
    <div className="app">
      <div className="karte">
        <div ref={container} className="kartenflaeche" />
        <div className="suche">
          <input
            type="search" placeholder="Adresse suchen, z. B. Zolaring 71 Ludwigsfelde" value={suche}
            onChange={(e) => setSuche(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && treffer[0]) trefferWaehlen(treffer[0]); }}
          />
          {treffer.length > 0 && (
            <ul>
              {treffer.map((t, i) => (
                <li key={i} onClick={() => trefferWaehlen(t)}>
                  <strong>{t.strasse} {t.hausnummer}</strong>
                  <span>{[t.plz, t.ort].filter(Boolean).join(" ")} · {LAENDER[t.land] ?? t.land}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="kartenspalte">
        <div className="ebenen">
          <label>
            <input type="checkbox" checked={brwSichtbar} onChange={(e) => setBrwSichtbar(e.target.checked)} /> Bodenrichtwertzonen
          </label>
          <label className={zoom < BPLAN_AB ? "aus" : undefined} title={zoom < BPLAN_AB ? "Zum Anzeigen näher heranzoomen" : undefined}>
            <input type="checkbox" checked={bplanSichtbar} disabled={zoom < BPLAN_AB}
                   onChange={(e) => setBplanSichtbar(e.target.checked)} /> Bebauungspläne
          </label>
          {/* Luftbilder erst ab Stadtteil-Ebene; die Wahl bleibt beim Herauszoomen erhalten */}
          <label className={zoom < LUFTBILD_AB ? "aus" : undefined}
                 title={zoom < LUFTBILD_AB ? "Zum Anzeigen näher heranzoomen" : undefined}>
            <input type="checkbox" checked={luftbildSichtbar} disabled={zoom < LUFTBILD_AB}
                   onChange={(e) => setLuftbildSichtbar(e.target.checked)} /> Luftbild
          </label>
          <label>
            <input type="checkbox" checked={abgleichSichtbar} onChange={(e) => setAbgleichSichtbar(e.target.checked)} /> GRZ-Abgleich
          </label>
          <div className="legende-laender">
            <div><span className="kasten geladen" /> geladen</div>
            <div><span className="kasten ladbar" /> ladbar, noch nicht geladen</div>
            <div><span className="kasten ohne" /> offen, Pipeline fehlt noch</div>
            <div><span className="kasten teilweise" /> nur Pläne und Gebäude</div>
            <div><span className="kasten kosten" /> kostenpflichtig</div>
          </div>
        </div>
        {brwSichtbar && (
          <div className="legende">
            <div className="klein"><strong>Bodenrichtwert (neuester Stichtag)</strong></div>
            <div className="legende-balken" />
            <div className="legende-skala"><span>0</span><span>50</span><span>200</span><span>600</span><span>≥ 1.500 €/m²</span></div>
            <div className="klein">Fläche: Farbe nach Wert je m², Linie: Zonengrenze. Werte über 1.500 €/m² haben alle das dunkelste Blau.</div>
            <div className="klein">Rheinland-Pfalz: rosa Karte des Landes mit den Werten als Text{zoom < LIVEKARTEN.brwRp.ab && ", sichtbar nach weiterem Heranzoomen"}.</div>
          </div>
        )}
        {bplanSichtbar && zoom >= BPLAN_AB && (
          <div className="legende">
            <div className="klein"><strong>Bebauungspläne</strong></div>
            <div className="klein"><span className="plan festgesetzt" /> festgesetzt <span className="plan verfahren" /> im Verfahren{" "}
              <span className="plan ausser" /> außer Kraft</div>
            <div className="klein">Bayern zusätzlich: <span className="plan diplan" /> rechtskräftig laut DiPlanPortal</div>
            <div className="klein">Sachsen zusätzlich: <span className="plan rapis" /> in Kraft, grau in Planung, laut Landesdirektion</div>
          </div>
        )}
        </div>
        {zoom < 14 && <div className="zoomhinweis">Zum Anzeigen der Flurstücke weiter hineinzoomen</div>}
      </div>

      <aside className="leiste">
        <h1>Grundstücks-Steckbrief</h1>
        {!f && punkt && <Punkt d={punkt} />}
        {!f && !punkt && <p className="hinweis">Adresse suchen oder ab Zoomstufe 14 auf ein Flurstück in einem geladenen Land (blau umrandet) klicken. Bei gestrichelt
          umrandeten Ländern zeigt ein Klick nur Pläne und Gebäude.</p>}
        {laedt && <p className="hinweis">Lade …</p>}
        {f && (
          <>
            <h2>Flurstück</h2>
            <table>
              <tbody>
                <tr><td>Kennzeichen</td><td>{f.kennzeichen.replace(/_+$/, "")}</td></tr>
                <tr><td>Gemarkung / Flur</td><td>{f.gemarkung ?? "–"} / {f.flur ?? "–"}</td></tr>
                <tr><td>Flurstück</td><td>{f.zaehler}{f.nenner ? `/${f.nenner}` : ""}</td></tr>
                <tr><td>Gemeinde</td><td>{f.gemeinde ?? "–"}</td></tr>
                {f.lage && <tr><td>Lage</td><td>{f.lage}</td></tr>}
                <tr><td>Amtliche Fläche</td><td>{zahl(f.amtliche_flaeche)} m²</td></tr>
                {f.nutzung_text && (
                  <tr><td>Tatsächliche Nutzung</td><td>{f.nutzung_text.split("|").filter((n) => !n.endsWith(";0")).map((n) => n.replace(";", ": ") + " m²").join(", ")}</td></tr>
                )}
              </tbody>
            </table>

            <h2>Bodenwert</h2>
            {b?.brw != null ? (
              <>
                {daten.alternativen.length > 0 ? (
                  <>
                    {/* Mehrere Bodenrichtwerte auf derselben Fläche: keiner wird automatisch gewählt */}
                    <div className="gross">
                      {euro(Math.min(...daten.alternativen.map((a) => a.bodenwert)))} bis{" "}
                      {euro(Math.max(...daten.alternativen.map((a) => a.bodenwert)))}
                    </div>
                    <div className="klein">
                      Für {zahl(daten.alternativen[0].flaeche_m2)} m² gelten mehrere Bodenrichtwerte nebeneinander.
                      Welcher passt, hängt von der Bebauung bzw. Nutzung ab:
                    </div>
                    <table className="alternativen">
                      <tbody>
                        {daten.alternativen.map((a) => (
                          <tr key={a.zonen_nr + a.ersetzt_zone}>
                            <td>{euro(a.brw, 2)}/m²</td>
                            <td>
                              {a.nutzung ?? "–"}{a.gfz != null && `, GFZ ${zahl(a.gfz, 2)}`}
                              <div className="klein">Zone {a.zonen_nr}{a.zonen_name ? ` (${a.zonen_name})` : ""}</div>
                            </td>
                            <td><strong>{euro(a.bodenwert)}</strong></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <div className="klein">Stichtag {datum(b.stichtag)}</div>
                  </>
                ) : (
                  <>
                    <div className="gross">{euro(b.bodenwert)}</div>
                    <div className="klein">
                      {zahl(f.amtliche_flaeche)} m² × {euro(b.brw, 2)}/m² · Stichtag {datum(b.stichtag)}
                      {b.abdeckung != null && b.abdeckung < 0.98 && ` · nur ${zahl(b.abdeckung * 100)} % in BRW-Zonen`}
                    </div>
                  </>
                )}
                <p className="klein">Grob: Fläche × Bodenrichtwert, ohne Umrechnung nach GFZ oder Tiefe.</p>
              </>
            ) : f.land === "RP" ? (
              <p className="hinweis">Die Werte gibt das Land nur als Karte frei, deshalb wird hier nichts gerechnet.{" "}
                <a href={brwRpAuskunft(f.lon, f.lat)} target="_blank" rel="noreferrer">Bodenrichtwert an dieser Stelle</a></p>
            ) : f.land === "SN" ? (
              <p className="hinweis">Kein Bodenrichtwert gefunden. Offene Werte gibt es in Sachsen nur für Leipzig und Chemnitz.</p>
            ) : (
              <p className="hinweis">Kein Bodenrichtwert gefunden.</p>
            )}

            {daten.zonen.length > 0 && (
              <>
                <h2>Bodenrichtwertzonen{b?.ueberlagert ? " (überlagert)" : ""}</h2>
                {daten.zonen.map((z) => (
                  <div key={z.zonen_nr + z.brw} className={"zone" + (z.flaeche_wirksam_m2 < 1 && !alt(z.zonen_nr) ? " inaktiv" : "")}>
                    <strong>{euro(z.brw, 2)}/m²</strong> · {z.entwicklungszustand} · {z.nutzung ?? "–"}
                    {z.gfz != null && ` · GFZ ${zahl(z.gfz, 2)}`}
                    <div className="klein">
                      Zone {z.zonen_nr}{z.zonen_name ? ` (${z.zonen_name})` : ""} ·{" "}
                      {alt(z.zonen_nr)
                        ? `einer von mehreren Werten für ${zahl(alt(z.zonen_nr)!.flaeche_m2)} m², siehe Bodenwert`
                        : z.flaeche_wirksam_m2 >= 1
                        ? `angesetzt für ${zahl(z.flaeche_wirksam_m2)} m²`
                        : "überdeckt, nicht angesetzt"}
                      {z.regel && <div>{z.regel} (Hoffläche: Gebäude mit 10 m Umgriff)</div>}
                    </div>
                  </div>
                ))}
              </>
            )}

            <h2>Bebauungsplan</h2>
            {daten.plaene.length > 0 ? (
              daten.plaene.map((p) => (
                <div key={p.plan_id} className={"zone" + (p.stand !== "festgesetzt" ? " inaktiv" : "")}>
                  <strong>{p.name}</strong>
                  {" · "}{p.stand === "festgesetzt" ? "festgesetzt" : p.stand === "im_verfahren" ? "im Verfahren" : "außer Kraft"}
                  {p.festgesetzt_am && ` seit ${datum(p.festgesetzt_am)}`}
                  {p.grz != null && ` · GRZ ${zahl(p.grz, 2)}`}{p.gfz != null && ` · GFZ ${zahl(p.gfz, 2)}`}
                  <div className="klein">
                    {p.lizenz && <span className="marke-offen">Daten {p.lizenz} nutzbar</span>} 
                    {[p.art, p.lizenz ? null : p.inhalt].filter(Boolean).join(" · ")}
                    {p.anteil < 0.98 && ` · deckt ${zahl(p.anteil * 100)} % des Flurstücks`}
                    {p.dokument_url && <> · <a href={p.dokument_url} target="_blank" rel="noreferrer">Planurkunde</a></>}
                  </div>
                  {p.stand === "festgesetzt" && (
                    <div className="klein">
                      Zulässige GRZ laut Plan:{" "}
                      <input
                        key={p.plan_id + (p.grz ?? "")} className="grz-eingabe" defaultValue={p.grz != null ? String(p.grz).replace(".", ",") : ""}
                        placeholder="z. B. 0,4" inputMode="decimal"
                        onKeyDown={(e) => { if (e.key === "Enter") grzSpeichern(f.land, p.plan_id, e.currentTarget.value); }}
                        onBlur={(e) => { if (e.currentTarget.value !== (p.grz != null ? String(p.grz).replace(".", ",") : "")) grzSpeichern(f.land, p.plan_id, e.currentTarget.value); }}
                      />
                    </div>
                  )}
                </div>
              ))
            ) : (
              daten.bplan_geladen
                ? <p className="hinweis">Kein Bebauungsplan bekannt. Ohne Plan gilt meist § 34 BauGB (Einfügen in die Umgebung).</p>
                : <p className="hinweis">Für diese Gemeinde liegen keine B-Plan-Daten vor (Land noch nicht eingebaut oder keine offenen Daten für diese Gemeinde). Ob ein Plan gilt, ist deshalb offen.</p>
            )}
            {f.land === "SN" && <p className="klein">
              <a href={rapisAuskunft(f.lon, f.lat)} target="_blank" rel="noreferrer">Auskunft der Landesdirektion zu dieser Stelle</a>
              {" "}(RAPIS, landesweit nach deren Kenntnisstand)</p>}
            {daten.plaene.some((p) => p.stand === "festgesetzt" && p.grz == null) && (
              <p className="klein">Für dieses Flurstück liegt keine zulässige GRZ in maschinenlesbarer Form vor. Sie steht in der Planurkunde.</p>
            )}

            {daten.bebauung && (
              <>
                <h2>Bebauung (Bestand)</h2>
                {daten.bebauung.anzahl > 0 ? (
                  <>
                    <div className="gross">GRZ {zahl(daten.bebauung.grz_haupt, 2)}</div>
                    {(() => {
                      const zul = daten.plaene.find((p) => p.stand === "festgesetzt" && p.grz != null && p.anteil >= 0.5)?.grz;
                      const a = ampel(daten.bebauung.grz_haupt, zul);
                      if (!a || zul == null) return null;
                      const reserve = zul * (f.amtliche_flaeche ?? 0) - daten.bebauung.ueberbaut_haupt;
                      const grz2 = Math.min(zul * 1.5, 0.8);
                      return (
                        <div className="ampel" style={{ borderColor: AMPEL[a].farbe }}>
                          <span className="punkt" style={{ background: AMPEL[a].farbe }} />
                          <strong>{AMPEL[a].text}</strong>: zulässig GRZ {zahl(zul, 2)}, ausgeschöpft{" "}
                          {zahl(((daten.bebauung.grz_haupt ?? 0) / zul) * 100)} %
                          <div className="klein">
                            {reserve >= 0 ? `noch etwa ${zahl(reserve)} m² Grundfläche frei` : `etwa ${zahl(-reserve)} m² über der zulässigen Grundfläche`}
                            {daten.bebauung.grz_gesamt != null && ` · mit Nebengebäuden GRZ ${zahl(daten.bebauung.grz_gesamt, 2)}, erlaubt bis ${zahl(grz2, 2)} (§ 19 Abs. 4 BauNVO)`}
                          </div>
                          <div className="klein">Nur ein Hinweis: Befreiungen, Bestandsschutz und nicht erfasste Flächen (Zufahrten, Terrassen) sind nicht berücksichtigt.</div>
                        </div>
                      );
                    })()}
                    <div className="klein">
                      Hauptgebäude {zahl(daten.bebauung.ueberbaut_haupt)} m² von {zahl(f.amtliche_flaeche)} m²
                      {daten.bebauung.ueberbaut_gesamt > daten.bebauung.ueberbaut_haupt + 0.5 &&
                        ` · mit Nebengebäuden ${zahl(daten.bebauung.ueberbaut_gesamt)} m² (GRZ ${zahl(daten.bebauung.grz_gesamt, 2)})`}
                      {daten.bebauung.hoehe_max != null && ` · bis ${zahl(daten.bebauung.hoehe_max, 1)} m hoch`}
                    </div>
                    {daten.bebauung.gebaeude.slice(0, 8).map((g) => (
                      <div key={g.id} className="zone">
                        <strong>{g.funktion ?? "Gebäude"}</strong>{g.klasse === "neben" ? " (Nebengebäude)" : ""}
                        <div className="klein">
                          {zahl(g.auf_flurstueck)} m² auf dem Flurstück
                          {g.grundflaeche > g.auf_flurstueck + 1 && ` (von ${zahl(g.grundflaeche)} m²)`}
                          {g.hoehe != null && ` · ${zahl(g.hoehe, 1)} m`}{g.dachform ? ` · ${g.dachform}` : ""}
                        </div>
                      </div>
                    ))}
                    <p className="klein">Aus 3D-Gebäudegrundrissen (LoD2). Zufahrten, Stellplätze und Terrassen fehlen, die GRZ nach § 19 Abs. 4 BauNVO liegt also höher.</p>
                  </>
                ) : (
                  <p className="hinweis">Keine Gebäude auf dem Flurstück.</p>
                )}
              </>
            )}

            <div className="quellen">
              Quellen: {daten.quellen.join(" · ")}
              <br />Stand Flurstück: {datum(f.gueltig_von)}
            </div>
          </>
        )}
      </aside>
    </div>
  );
}

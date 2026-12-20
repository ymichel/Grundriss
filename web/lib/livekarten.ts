// Karten, die live von Diensten kommen, weil es die Daten nicht (oder nicht zur Bearbeitung) als Download gibt.
// Nichts davon wird gespeichert, die Bilder werden unverändert gezeigt.

// Länder ohne offene Flurstücke: dort gibt es keinen Steckbrief, aber Auskunft zu Plänen und Gebäuden an einem Punkt
export const OHNE_FLURSTUECKE = new Set(["BY"]);

const BAYERN: [number, number, number, number] = [8.97, 47.26, 13.85, 50.57];
const wms = (url: string, layer: string) =>
  `${url}?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=${layer}&STYLES=&FORMAT=image/png&TRANSPARENT=true`
  + "&CRS=EPSG:3857&WIDTH=512&HEIGHT=512&BBOX={bbox-epsg-3857}";
const DIPLAN = "https://gdiserv.bayern.de/bauleitplanung-diplan/wms";
const DIPLAN_LAYER = "diplan_mirror_bayern_wirksam";
const RAPIS = "https://rapis.ipm-gis.de/arcgis/services/WMS_BPLAN/MapServer/WMSServer";
const RAPIS_LAYER = "1,3,4"; // Geltungsbereiche in Planung und in Kraft, Satzungsbereiche

const BRW_RP = "https://geo5.service24.rlp.de/wms/RLP_VBORISFREE2026.fcgi"; // je Stichtag ein eigener Dienst
const BRW_RP_LAYER = "RLP_1";

export const LIVEKARTEN = {
  parzellen: {
    land: "BY", titel: "Parzellarkarte", bounds: BAYERN, ab: 15, // der Dienst zeichnet erst ab diesem Maßstab
    tiles: wms("https://geoservices.bayern.de/od/wms/alkis/v1/parzellarkarte", "by_alkis_parzellarkarte_umr_schwarz"),
    quelle: "Bayerische Vermessungsverwaltung – www.geodaten.bayern.de, CC BY 4.0",
    hinweis: "Flurstücksgrenzen als Bild, ohne Flurstücksnummern und Flächen",
  },
  diplan: {
    land: "BY", titel: "Bebauungspläne (Karte)", bounds: BAYERN, ab: 10,
    tiles: wms(DIPLAN, DIPLAN_LAYER),
    quelle: "Bauleitplanung Bayern (DiPlanPortal Bayern), CC BY-ND 4.0",
    hinweis: "rechtskräftige Pläne, soweit die Gemeinden sie schon eingestellt haben",
  },
  rapis: {
    land: "SN", titel: "Bebauungspläne (Karte)", bounds: [11.87, 50.17, 15.04, 51.69] as [number, number, number, number], ab: 10,
    tiles: wms(RAPIS, RAPIS_LAYER),
    quelle: "Bebauungspläne Sachsen: Landesdirektion Sachsen, RAPIS",
    hinweis: "Geltungsbereiche aller Kommunen nach Kenntnisstand der Landesdirektion",
  },
  brwRp: {
    land: "RP", titel: "Bodenrichtwerte (Karte)", bounds: [6.11, 48.96, 8.51, 50.95] as [number, number, number, number], ab: 13,
    tiles: wms(BRW_RP, BRW_RP_LAYER),
    quelle: "© GeoBasis-DE / LVermGeoRP 2026, dl-de/by-2-0, www.lvermgeo.rlp.de",
    hinweis: "Zonen mit Wert und Nutzung zum 01.01.2026, ohne GFZ und Grundstücksgröße (nur im kostenpflichtigen Dienst)",
  },
} as const;

const auskunft = (url: string, layer: string, lon: number, lat: number) => {
  const x = (lon * 20037508.342789244) / 180;
  const y = (Math.log(Math.tan(((90 + lat) * Math.PI) / 360)) / Math.PI) * 20037508.342789244;
  const r = 50;
  return `${url}?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetFeatureInfo&LAYERS=${layer}&QUERY_LAYERS=${layer}&STYLES=`
    + `&INFO_FORMAT=text/html&CRS=EPSG:3857&WIDTH=101&HEIGHT=101&I=50&J=50&FEATURE_COUNT=10&BBOX=${[x - r, y - r, x + r, y + r].join(",")}`;
};

// Auskunftsseiten der Kartendienste zu einer Stelle: Pläne mit Name, Stand und Datum bzw. Bodenrichtwert
export const diplanAuskunft = (lon: number, lat: number) => auskunft(DIPLAN, DIPLAN_LAYER, lon, lat);
export const rapisAuskunft = (lon: number, lat: number) => auskunft(RAPIS, RAPIS_LAYER, lon, lat);
export const brwRpAuskunft = (lon: number, lat: number) => auskunft(BRW_RP, BRW_RP_LAYER, lon, lat);

// Luftbilder (DOP) live aus den WMS der Länder, nichts davon wird gespeichert.
// Die Karte fragt Kacheln über das Protokoll luftbild://z/x/y an; hier wird entschieden, welche Landesdienste eine Kachel
// bekommen. An Landesgrenzen werden die Bilder zusammengesetzt (außerhalb ihres Landes liefern alle Dienste reines Weiß).

type Dienst = { url: string; layer: string; weitere?: string; ueberServer?: boolean; anbieter: string; quelle: string };
export const LUFTBILDER: Record<string, Dienst> = {
  BB: { url: "https://isk.geobasis-bb.de/mapproxy/dop20c/service/wms", layer: "bebb_dop20c", anbieter: "LGB", quelle: "© GeoBasis-DE/LGB, dl-de/by-2.0" },
  BW: { url: "https://owsproxy.lgl-bw.de/owsproxy/ows/WMS_LGL-BW_ATKIS_DOP_20_C", layer: "IMAGES_DOP_20_RGB", anbieter: "LGL",
        quelle: "Datenquelle: LGL, www.lgl-bw.de, dl-de/by-2-0" },
  BY: { url: "https://geoservices.bayern.de/od/wms/dop/v1/dop20", layer: "by_dop20c", anbieter: "LDBV",
        quelle: "Bayerische Vermessungsverwaltung – www.geodaten.bayern.de, CC BY 4.0" },
  // Berlin über den eigenen Dienst, damit Berlin auch geht, wenn der LGB-Server ausfällt
  BE: { url: "https://gdi.berlin.de/services/wms/dop_2025_fruehjahr", layer: "dop_2025", anbieter: "Geoportal Berlin", quelle: "DOP 2025, Geoportal Berlin, dl-de/zero-2.0" },
  HE: { url: "https://www.gds-srv.hessen.de/cgi-bin/lika-services/ogc-free-images.ows", layer: "he_dop_rgb", anbieter: "HVBG", quelle: "HVBG, frei nach § 18 HVGG" },
  HB: { url: "https://geodienste.bremen.de/wms_dop20_2023", layer: "DOP20_2023_HB,DOP20_2023_BHV", anbieter: "GeoInformation Bremen",
        quelle: "DOP20 2023, Landesamt GeoInformation Bremen, CC BY" },
  // Jahrgang fest: einzelne andere Jahrgänge dieses Dienstes sind Satellitenbilder unter geschlossener Lizenz
  HH: { url: "https://geodienste.hamburg.de/wms_dop_zeitreihe_unbelaubt", layer: "dop_zeitreihe_unbelaubt", weitere: "&TIME=2026", anbieter: "LGV Hamburg",
        quelle: "DOP 2026, Freie und Hansestadt Hamburg, Landesbetrieb Geoinformation und Vermessung (LGV), dl-de/by-2.0" },
  MV: { url: "https://www.geodaten-mv.de/dienste/adv_dop", layer: "mv_dop", anbieter: "LAiV", quelle: "© GeoBasis-DE/M-V 2026, CC BY 4.0" },
  NI: { url: "https://opendata.lgln.niedersachsen.de/doorman/noauth/dop_wms", layer: "ni_dop20", anbieter: "LGLN", quelle: "LGLN (2026), CC BY 4.0" },
  NW: { url: "https://www.wms.nrw.de/geobasis/wms_nw_dop", layer: "nw_dop_rgb", anbieter: "Geobasis NRW", quelle: "Geobasis NRW, dl-de/zero-2.0" },
  RP: { url: "https://geo4.service24.rlp.de/wms/rp_dop20.fcgi", layer: "rp_dop20", anbieter: "LVermGeo", quelle: "©GeoBasis-DE / LVermGeoRP (2026), dl-de/by-2.0, www.lvermgeo.rlp.de" },
  // Dieser Dienst erlaubt Browsern den Abruf nur von https-Seiten, deshalb über /api/luftbild
  SH: { ueberServer: true, url: "https://service.gdi-sh.de/WMS_SH_DOP20col_OpenGBD", layer: "sh_dop20_rgb", anbieter: "LVermGeo SH",
        quelle: "© GeoBasis-DE/LVermGeo SH/CC BY 4.0" },
  SL: { url: "https://geoportal.saarland.de/freewms/dop2023", layer: "sl_dop20_rgb", anbieter: "LVGL",
        quelle: "DOP20 2023, © GeoBasis DE/LVGL-SL, dl-de/by-2.0" },
  SN: { url: "https://geodienste.sachsen.de/wms_geosn_dop-rgb/guest", layer: "sn_dop_020", anbieter: "GeoSN", quelle: "GeoSN, dl-de/by-2.0" },
  ST: { url: "https://www.geodatenportal.sachsen-anhalt.de/wss/service/ST_LVermGeo_DOP_WMS_OpenData/guest", layer: "lsa_lvermgeo_dop20_2",
        anbieter: "LVermGeo", quelle: "© GeoBasis-DE / LVermGeo ST, dl-de/by-2.0" },
  TH: { url: "https://www.geoproxy.geoportal-th.de/geoproxy/services/DOP", layer: "th_dop", anbieter: "GDI-Th", quelle: "© GDI-Th, CC BY 4.0" },
};

type Punkt = [number, number];
type Rechteck = [number, number, number, number]; // West, Süd, Ost, Nord
type Land = { kuerzel: string; umriss: Rechteck; ringe: Punkt[][] };

const KACHEL = 256;
const WELT = 20037508.342789244;

const abrufUrl = (land: string, z: number, x: number, y: number) =>
  LUFTBILDER[land].ueberServer ? `/api/luftbild/${land}/${z}/${x}/${y}` : kachelUrl(LUFTBILDER[land], z, x, y);

export function kachelUrl(d: Dienst, z: number, x: number, y: number): string {
  const s = (2 * WELT) / 2 ** z;
  const bbox = [-WELT + x * s, WELT - (y + 1) * s, -WELT + (x + 1) * s, WELT - y * s].join(",");
  return `${d.url}?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=${d.layer}&STYLES=&FORMAT=image/jpeg&CRS=EPSG:3857`
    + `&WIDTH=${KACHEL}&HEIGHT=${KACHEL}&BBOX=${bbox}${d.weitere ?? ""}`;
}

function kachelRechteck(z: number, x: number, y: number): Rechteck {
  const n = 2 ** z;
  const laenge = (i: number) => (i / n) * 360 - 180;
  const breite = (i: number) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * i) / n))) * 180) / Math.PI;
  const rand = 0.005; // rund 400 m: die Landesgrenzen sind vereinfacht
  return [laenge(x) - rand, breite(y + 1) - rand, laenge(x + 1) + rand, breite(y) + rand];
}

// Liang-Barsky: berührt die Strecke a–b das Rechteck?
function streckeTrifft([ax, ay]: Punkt, [bx, by]: Punkt, [w, s, o, n]: Rechteck): boolean {
  let t0 = 0, t1 = 1;
  for (const [p, q] of [[ax - bx, ax - w], [bx - ax, o - ax], [ay - by, ay - s], [by - ay, n - ay]]) {
    if (p === 0) { if (q < 0) return false; continue; }
    if (p < 0) t0 = Math.max(t0, q / p); else t1 = Math.min(t1, q / p);
    if (t0 > t1) return false;
  }
  return true;
}

export function trifft(land: Land, r: Rechteck): boolean {
  const u = land.umriss;
  if (u[0] > r[2] || u[2] < r[0] || u[1] > r[3] || u[3] < r[1]) return false;
  let innen = false; // liegt die Südwestecke im Land? (Löcher wie Berlin in Brandenburg zählen mit)
  for (const ring of land.ringe)
    for (let i = 1; i < ring.length; i++) {
      const a = ring[i - 1], b = ring[i];
      if (streckeTrifft(a, b, r)) return true;
      if (a[1] > r[1] !== b[1] > r[1] && r[0] < ((b[0] - a[0]) * (r[1] - a[1])) / (b[1] - a[1]) + a[0]) innen = !innen;
    }
  return innen;
}

let laender: Promise<Land[]> | undefined;
async function laenderLaden(): Promise<Land[]> {
  const r = await fetch("/api/laender");
  if (!r.ok) throw new Error("Landesgrenzen nicht erreichbar");
  const { features } = await r.json() as {
    features: { properties: { kuerzel: string }; geometry: { type: string; coordinates: Punkt[][] | Punkt[][][] } }[];
  };
  return features.map((f) => {
    const ringe = (f.geometry.type === "Polygon" ? f.geometry.coordinates : f.geometry.coordinates.flat()) as Punkt[][];
    const umriss: Rechteck = [Infinity, Infinity, -Infinity, -Infinity];
    for (const ring of ringe) for (const [x, y] of ring) {
      umriss[0] = Math.min(umriss[0], x); umriss[1] = Math.min(umriss[1], y);
      umriss[2] = Math.max(umriss[2], x); umriss[3] = Math.max(umriss[3], y);
    }
    return { kuerzel: f.properties.kuerzel, umriss, ringe };
  });
}

async function holen(url: string, signal: AbortSignal): Promise<ArrayBuffer> {
  const r = await fetch(url, { signal });
  if (!r.ok || !r.headers.get("content-type")?.startsWith("image/")) throw new Error(`Luftbild-Dienst: ${r.status}`);
  return r.arrayBuffer();
}

// Für maplibregl.addProtocol("luftbild", …)
export async function luftbildKachel({ url }: { url: string }, abbruch: AbortController): Promise<{ data: ArrayBuffer | ImageBitmap }> {
  const [z, x, y] = url.replace("luftbild://", "").split("/").map(Number);
  laender ??= laenderLaden().catch((e) => { laender = undefined; throw e; });
  const r = kachelRechteck(z, x, y);
  const treffer = (await laender).filter((l) => trifft(l, r)).map((l) => l.kuerzel);
  const dienste = treffer.filter((k) => LUFTBILDER[k]);
  if (treffer.length === 1 && dienste.length === 1) return { data: await holen(abrufUrl(dienste[0], z, x, y), abbruch.signal) };

  const flaeche = new OffscreenCanvas(KACHEL, KACHEL);
  const stift = flaeche.getContext("2d", { willReadFrequently: true })!;
  const bilder = await Promise.allSettled(dienste.map(async (d) =>
    createImageBitmap(new Blob([await holen(abrufUrl(d, z, x, y), abbruch.signal)]))));
  const gut = bilder.flatMap((b) => (b.status === "fulfilled" ? [b.value] : []));
  if (dienste.length && !gut.length) throw (bilder[0] as PromiseRejectedResult).reason;
  const ziel = stift.createImageData(KACHEL, KACHEL);
  for (const bild of gut) {
    stift.drawImage(bild, 0, 0);
    const p = stift.getImageData(0, 0, KACHEL, KACHEL).data;
    for (let i = 0; i < p.length; i += 4) {
      // Weiß heißt „außerhalb des Landes“; knapp darunter liegen die JPEG-Ränder
      if (ziel.data[i + 3] || (p[i] > 250 && p[i + 1] > 250 && p[i + 2] > 250)) continue;
      ziel.data.set(p.subarray(i, i + 3), i);
      ziel.data[i + 3] = 255;
    }
  }
  return { data: await createImageBitmap(ziel) };
}

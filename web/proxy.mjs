// Startet Next.js intern auf 127.0.0.1:3002 und davor einen kleinen Proxy auf einem einzigen Port:
//  - /tiles/* geht an Martin (127.0.0.1:3100), damit nur ein Port offen ist
//  - Pipeline-Aktionen (/api/pipeline) nur von vertrauenswürdigen Absendern: der Proxy setzt x-grundriss-lokal
//    anhand der echten Absenderadresse; ein vom Client mitgeschickter Wert wird verworfen
//
// Umgebungsvariablen:
//  PORT                 Port des Proxys (Standard 3000, im Container 8380)
//  GRUNDRISS_HOST       Adresse, auf der der Proxy lauscht (Standard 127.0.0.1, im Container 0.0.0.0)
//  GRUNDRISS_AKTIONEN   wer Laden/Aktualisieren/Entfernen auslösen darf:
//                       lokal (Standard) = dieser Rechner; im Container auch der Docker-Host (Gateway)
//                       alle  = jeder, der die Seite erreicht
//                       aus   = niemand
//  NODE_ENV=production  startet `next start` statt `next dev`
import http from "node:http";
import net from "node:net";
import { readFileSync } from "node:fs";
import { spawn } from "node:child_process";

const PORT = Number(process.env.PORT ?? 3000);
const HOST = process.env.GRUNDRISS_HOST ?? "127.0.0.1";
const AKTIONEN = (process.env.GRUNDRISS_AKTIONEN ?? "lokal").toLowerCase();
const NEXT = { host: "127.0.0.1", port: 3002 };
const MARTIN = { host: "127.0.0.1", port: Number(process.env.MARTIN_PORT ?? 3100) };
const PROD = process.env.NODE_ENV === "production";

const next = spawn("npx", ["next", PROD ? "start" : "dev", "--hostname", NEXT.host, "--port", String(NEXT.port)], { stdio: "inherit" });
for (const s of ["SIGINT", "SIGTERM"]) process.on(s, () => { next.kill(s); process.exit(0); });
next.on("exit", (c) => process.exit(c ?? 1));

// Standard-Gateway (Linux): im Container ist das der Docker-Host. Anfragen über den veröffentlichten Port
// und vom Host direkt an die Container-IP kommen von dort.
function gateway() {
  try {
    for (const zeile of readFileSync("/proc/net/route", "utf8").split("\n").slice(1)) {
      const [, ziel, gw] = zeile.trim().split(/\s+/);
      if (ziel === "00000000" && gw) return gw.match(/../g).reverse().map((h) => parseInt(h, 16)).join(".");
    }
  } catch {
    // kein Linux: nur Loopback gilt als lokal
  }
  return null;
}
const GATEWAY = gateway();
const VERTRAUT = new Set(["127.0.0.1", "::1", "::ffff:127.0.0.1", ...(GATEWAY ? [GATEWAY, `::ffff:${GATEWAY}`] : [])]);

function vertraut(adr) {
  if (AKTIONEN === "alle") return true;
  if (AKTIONEN === "aus") return false;
  return VERTRAUT.has(adr ?? "");
}

function ziel(req) {
  const headers = { ...req.headers };
  delete headers["x-grundriss-lokal"];
  if (vertraut(req.socket.remoteAddress)) headers["x-grundriss-lokal"] = "1";
  if (req.url.startsWith("/tiles/") || req.url === "/tiles") {
    // Martin baut die Kachel-URLs im TileJSON aus Host und X-Rewrite-URL
    headers["x-rewrite-url"] = req.url;
    return { ...MARTIN, path: req.url.slice("/tiles".length) || "/", headers };
  }
  return { ...NEXT, path: req.url, headers };
}

const server = http.createServer((req, res) => {
  const z = ziel(req);
  const p = http.request({ ...z, method: req.method }, (r) => {
    res.writeHead(r.statusCode ?? 502, r.headers);
    r.pipe(res);
  });
  p.on("error", () => { if (!res.headersSent) res.writeHead(502); res.end("Server startet noch …"); });
  req.pipe(p);
});

// WebSockets (Hot Reload von Next) durchreichen
server.on("upgrade", (req, socket, kopf) => {
  const z = ziel(req);
  const s = net.connect(z.port, z.host, () => {
    s.write(`${req.method} ${z.path} HTTP/1.1\r\n` +
      Object.entries(z.headers).map(([k, v]) => `${k}: ${v}`).join("\r\n") + "\r\n\r\n");
    if (kopf?.length) s.write(kopf);
    s.pipe(socket); socket.pipe(s);
  });
  s.on("error", () => socket.destroy());
  socket.on("error", () => s.destroy());
});

server.listen(PORT, HOST, () =>
  console.log(`Grundriss auf http://${HOST}:${PORT} (Next intern auf ${NEXT.port}, Kacheln unter /tiles, Aktionen: ${AKTIONEN}${GATEWAY ? `, Host ${GATEWAY}` : ""})`));

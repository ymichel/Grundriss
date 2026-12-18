import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // pg ist ein Node-Modul und wird nicht gebündelt
  serverExternalPackages: ["pg"],
  // Entwicklung aus dem lokalen Netz über den Proxy (proxy.mjs): Hot Reload für weitere Hosts erlauben,
  // z. B. GRUNDRISS_DEV_ORIGINS="*.local,meinrechner.lan"
  allowedDevOrigins: (process.env.GRUNDRISS_DEV_ORIGINS ?? "").split(",").map((s) => s.trim()).filter(Boolean),
};

export default nextConfig;

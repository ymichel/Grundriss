// Beim Start des Webservers: offene Aufträge der Warteschlange weiterlaufen lassen (etwa nach einem Neustart des Rechners)
export async function register() {
  if (process.env.NEXT_RUNTIME !== "nodejs") return;
  const { arbeiterSicherstellen } = await import("./lib/auftraege");
  await arbeiterSicherstellen().catch((e) => console.error("Warteschlange nicht erreichbar:", e.message));
}

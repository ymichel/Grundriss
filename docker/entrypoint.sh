#!/bin/sh
# Start des Grundriss-Containers.
#
#   init   legt beim ersten Start ./config mit Standardwerten und einem zufälligen DB-Passwort an.
#          Bei bestehender Config werden nur fehlende Einstellungen ergänzt, nichts überschrieben.
#          Danach gehören ./config und ./data dem Benutzer PUID:PGID.
#   start  (Standard) prüft die Config, wartet auf die Datenbank, sichert bei einem Versionswechsel
#          die Config, wendet Datenbank-Migrationen an und startet Kachelserver und Weboberfläche.
#   sonst  führt den Befehl mit geladener Config aus, z. B. `grundriss pruefen --land BE`.
set -eu

CONFIG=/config
DEFAULTS=/etc/grundriss/defaults
VERSION="${GRUNDRISS_VERSION:-dev}"

log() { echo "[grundriss] $*"; }

# Datenbank und App laufen mit PUID:PGID aus .env statt als root. Nur `init` ist dafür kurz root: Es legt die Ordner an
# und gibt Dateien, die noch jemand anderem gehören (etwa aus Versionen vor 1.1.0), an diesen Benutzer weiter.
# Ohne PUID (Compose-Datei vor 1.1.0) bleibt alles wie bisher.
fremd() { find "$@" \( ! -uid "$PUID" -o ! -gid "$PGID" \) -print 2>/dev/null; }

besitzer_setzen() {
  [ -n "${PUID:-}" ] && [ "$(id -u)" = 0 ] || return 0
  PGID="${PGID:-$PUID}"
  case "$PUID:$PGID" in
    *[!0-9:]*|0*) log "FEHLER: PUID und PGID in .env müssen Zahlen sein, PUID nicht 0 (angegeben: $PUID:$PGID)"; exit 1 ;;
  esac
  mkdir -p /data/postgres /data/raw /data/logs
  # Solange die Datenbank läuft, dürfen ihre Dateien den Besitzer nicht wechseln
  if [ -n "$(fremd /data/postgres | head -n 1)" ] && datenbank_laeuft; then
    log "FEHLER: Die Datenbank läuft noch mit den alten Rechten. Es wurde nichts geändert."
    log "Bitte einmal ganz anhalten und neu starten: docker compose down && docker compose up -d"
    exit 1
  fi
  for ordner in "$CONFIG" /data/postgres /data/raw /data/logs; do
    [ -n "$(fremd "$ordner" | head -n 1)" ] || continue
    log "Gebe $ordner an $PUID:$PGID weiter"
    find "$ordner" \( ! -uid "$PUID" -o ! -gid "$PGID" \) -exec chown -h "$PUID:$PGID" {} + \
      || log "WARNUNG: Der Besitzer ließ sich nicht überall ändern. Der Benutzer $PUID:$PGID muss in $ordner schreiben dürfen."
  done
  # /data selbst: nur der Ordner, nicht was sonst noch darin liegt
  chown "$PUID:$PGID" /data 2>/dev/null || true
}

datenbank_laeuft() {
  python3 -c 'import os, socket; socket.create_connection((os.environ.get("POSTGRES_HOST", "db"), 5432), 3).close()' 2>/dev/null
}

# Neue Dateien in ./config sollen dem Besitzer des Ordners gehören, nicht root
besitzer() { stat -c %u:%g "$CONFIG"; }

config_einrichten() {
  mkdir -p "$CONFIG"
  if [ ! -f "$CONFIG/grundriss.env" ]; then
    log "Neuinstallation: lege $CONFIG/grundriss.env mit Standardwerten an"
    cp "$DEFAULTS/grundriss.env" "$CONFIG/grundriss.env"
    chown "$(besitzer)" "$CONFIG/grundriss.env" 2>/dev/null || true
  else
    einstellungen_ergaenzen
  fi

  if [ ! -s "$CONFIG/secrets.env" ]; then
    if [ -f /data/postgres/PG_VERSION ]; then
      log "FEHLER: $CONFIG/secrets.env fehlt, aber es gibt schon eine Datenbank."
      log "Bitte die alte secrets.env zurückspielen (Sicherungen unter $CONFIG/backups/)."
      exit 1
    fi
    log "Erzeuge zufälliges Datenbank-Passwort in $CONFIG/secrets.env"
    passwort=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
    ( umask 077
      { echo "# Von Grundriss erzeugt. Nicht weitergeben. Ändern nur zusammen mit dem Passwort in der Datenbank."
        echo "POSTGRES_PASSWORD=$passwort"; } > "$CONFIG/secrets.env" )
    chown "$(besitzer)" "$CONFIG/secrets.env" 2>/dev/null || true
  fi
  chmod 600 "$CONFIG/secrets.env"
}

# Fehlende Schlüssel aus den Standardwerten ans Ende der Config hängen, samt Kommentar darüber
einstellungen_ergaenzen() {
  neu=$(awk -v cfg="$CONFIG/grundriss.env" '
    BEGIN { while ((getline z < cfg) > 0) if (match(z, /^[A-Za-z_][A-Za-z0-9_]*=/)) da[substr(z, 1, RLENGTH - 1)] = 1 }
    /^[ \t]*$/ { kommentar = ""; next }
    /^#/       { kommentar = kommentar $0 "\n"; next }
    match($0, /^[A-Za-z_][A-Za-z0-9_]*=/) {
      k = substr($0, 1, RLENGTH - 1)
      if (!(k in da)) aus = aus "\n" kommentar $0 "\n"
      kommentar = ""
    }
    END { printf "%s", aus }' "$DEFAULTS/grundriss.env")
  if [ -n "$neu" ]; then
    log "Ergänze neue Einstellungen in $CONFIG/grundriss.env"
    printf '\n# --- ergänzt von Version %s am %s ---%s\n' "$VERSION" "$(date +%Y-%m-%d)" "$neu" >> "$CONFIG/grundriss.env"
  fi
}

config_laden() {
  set -a
  . "$CONFIG/grundriss.env"
  . "$CONFIG/secrets.env"
  set +a
  export DATABASE_URL="postgres://${POSTGRES_USER}:${POSTGRES_PASSWORD}@${POSTGRES_HOST}:5432/${POSTGRES_DB}"
}

config_sichern() {
  mkdir -p "$CONFIG/backups"
  ziel="$CONFIG/backups/config-$1-$(date +%Y%m%d-%H%M%S).tar.gz"
  tar -czf "$ziel" -C "$CONFIG" --exclude=./backups .
  chmod 600 "$ziel"
  chown "$(besitzer)" "$CONFIG/backups" "$ziel" 2>/dev/null || true
  log "Config gesichert: $ziel"
}

auf_datenbank_warten() {
  log "Warte auf die Datenbank …"
  python3 - <<'EOF'
import os, sys, time
import psycopg
for _ in range(120):
    try:
        psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3).close()
        sys.exit(0)
    except Exception:
        time.sleep(2)
sys.exit("Datenbank nicht erreichbar")
EOF
}

starten() {
  config_einrichten
  config_laden
  mkdir -p /data/raw /data/logs

  auf_datenbank_warten
  vorher=$(cat "$CONFIG/.version" 2>/dev/null || true)
  if [ -n "$vorher" ] && [ "$vorher" != "$VERSION" ]; then
    log "Update von $vorher auf $VERSION"
    config_sichern "$vorher"
  fi
  log "Datenbank-Migrationen anwenden"
  grundriss migrate
  echo "$VERSION" > "$CONFIG/.version"
  # Neuinstallation: Landesgrenzen für die Übersichtskarte laden (klein; ohne Netz später erneut versuchen)
  if [ "$(python3 -c 'import os, psycopg; print(psycopg.connect(os.environ["DATABASE_URL"]).execute("SELECT count(*) FROM meta.land_grenze").fetchone()[0])' 2>/dev/null || echo 0)" = "0" ]; then
    log "Lade Landesgrenzen (BKG VG250)"
    grundriss laendergrenzen || log "Landesgrenzen konnten nicht geladen werden, nächster Versuch beim nächsten Start"
  fi
  chown "$(besitzer)" "$CONFIG/.version" 2>/dev/null || true

  # Kachelserver, bei einem Absturz neu starten
  # (Kacheln sind kleine Abfragen: parallele Arbeiter kosten dort mehr Zeit, als sie sparen)
  ( export DATABASE_URL="$DATABASE_URL?options=-c%20max_parallel_workers_per_gather%3D0"
    while true; do
      martin --config /etc/grundriss/martin.yaml --listen-addresses "${MARTIN_LISTEN:-127.0.0.1:3100}" || true
      log "Martin beendet, Neustart in 5 s"; sleep 5
    done ) &

  log "Version $VERSION startet auf Port ${PORT}"
  cd /app/web
  exec node proxy.mjs
}

case "${1:-start}" in
  init)  config_einrichten; besitzer_setzen; log "Config bereit" ;;
  start) starten ;;
  *)     config_laden; exec "$@" ;;
esac

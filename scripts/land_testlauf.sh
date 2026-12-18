#!/usr/bin/env bash
# Testlauf je Land: komplett laden, Kennzahlen sichern, Daten wieder entfernen.
# Aufruf: scripts/land_testlauf.sh MV SN ST ...   (Länder nacheinander, nie parallel)
# Bericht: $DATEN/testlaeufe/<LAND>.txt. Die Rohdaten bleiben liegen, bis der Bericht geprüft ist.
# Entwicklerwerkzeug für neue Landes-Pipelines; in der Oberfläche erscheinen Testläufe nicht.
set -uo pipefail
cd "$(dirname "$0")/.."
DATEN="${GRUNDRISS_DATA_DIR:-$HOME/grundriss-data}"
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$DATEN/venv}"
A="uv run --project importer grundriss"
mkdir -p "$DATEN/testlaeufe" "$DATEN/logs"

for LAND in "$@"; do
  lc=$(echo "$LAND" | tr '[:upper:]' '[:lower:]')
  log="$DATEN/logs/test_${lc}.log"
  bericht="$DATEN/testlaeufe/$LAND.txt"
  start=$(date +%s)
  echo "== $LAND $(date '+%H:%M')" | tee -a "$log"
  if ! $A flurstuecke --land "$LAND" >>"$log" 2>&1; then
    echo "$LAND: Flurstücke FEHLGESCHLAGEN, siehe $log" | tee "$bericht"; continue
  fi
  $A adressen --land "$LAND" >>"$log" 2>&1 || echo "Adressen fehlgeschlagen" >>"$bericht"
  if [ "$LAND" = "NI" ]; then
    $A bodenrichtwerte --land NI >>"$log" 2>&1 || echo "Bodenrichtwerte fehlgeschlagen" >>"$bericht"
  fi
  {
    echo "Land $LAND, Testlauf $(date '+%d.%m.%Y %H:%M'), Dauer $(( ($(date +%s) - start) / 60 )) min"
    grep -E "^Fertig|Objekte in der Quelle" "$log" | tail -4
    $A pruefen --land "$LAND"
    du -sh "$DATEN/raw/$LAND" 2>/dev/null
  } >>"$bericht" 2>&1
  $A entfernen --land "$LAND" --ja >>"$bericht" 2>&1
  echo "$LAND fertig $(date '+%H:%M')" | tee -a "$log"
done

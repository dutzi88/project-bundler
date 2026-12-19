#!/usr/bin/env bash
# Offline-Installation fuer: __PROJECT__
#
# Reihenfolge:
#   1. Bringt das Projekt ein eigenes repo/install.sh mit, wird dieses ausgefuehrt
#      (Umgebungsvariablen SNAPSHOT_ROOT und SNAPSHOT_DEPS_DIR zeigen auf das Paket bzw. deps/).
#   2. Sonst: Python-Pakete aus deps/python in repo/.venv, npm-Pakete aus deps/npm-cache.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$ROOT/repo"
DEPS="$ROOT/deps"
export SNAPSHOT_ROOT="$ROOT"
export SNAPSHOT_DEPS_DIR="$DEPS"

PROJECT=__PROJECT_LITERAL__
printf '==> Offline-Installation: %s\n' "$PROJECT"

if [ -f "$REPO/install.sh" ]; then
  echo "==> Projekteigenes install.sh gefunden, fuehre es in repo/ aus"
  cd "$REPO"
  exec bash ./install.sh "$@"
fi

did_something=0

if [ -d "$DEPS/python" ] && [ -n "$(ls -A "$DEPS/python")" ]; then
  PY="${PYTHON:-python3}"
  command -v "$PY" >/dev/null || { echo "FEHLER: $PY nicht gefunden (Variable PYTHON setzen)"; exit 1; }
  echo "==> Erzeuge virtuelle Umgebung repo/.venv"
  "$PY" -m venv "$REPO/.venv"
  PIP="$REPO/.venv/bin/pip"
  if [ -f "$REPO/requirements.txt" ]; then
    "$PIP" install --no-index --find-links "$DEPS/python" -r "$REPO/requirements.txt"
  else
    "$PIP" install --no-index --find-links "$DEPS/python" "$REPO"
  fi
  echo "    Aktivieren mit: source \"$REPO/.venv/bin/activate\""
  did_something=1
fi

if [ -d "$DEPS/npm-cache" ]; then
  command -v npm >/dev/null || { echo "FEHLER: npm nicht gefunden"; exit 1; }
  echo "==> Installiere npm-Pakete offline"
  (cd "$REPO" && npm ci --offline --no-audit --no-fund --cache "$DEPS/npm-cache")
  did_something=1
fi

if [ "$did_something" = 0 ]; then
  echo "Keine Offline-Abhaengigkeiten vorhanden. Siehe deps/LIESMICH.txt und README in repo/."
fi
echo "==> Fertig. Projektdateien: $REPO"

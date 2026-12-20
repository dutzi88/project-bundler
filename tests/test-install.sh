#!/usr/bin/env bash
# Fuehrt install.sh der Fixture-Snapshots ohne erreichbaren Index aus.  Aufruf: tests/test-install.sh <zielordner>
set -euo pipefail
cd "$1"
export PIP_INDEX_URL=http://127.0.0.1:9/simple PIP_RETRIES=0 NPM_CONFIG_REGISTRY=http://127.0.0.1:9/ NPM_CONFIG_FETCH_RETRIES=0
for p in python pyproject npm; do
  out="$(cd "$p-snapshot" && ./install.sh)" || { echo "$out"; exit 1; }
  echo "$out"
  title="$(sed -n '1s/^# //p' "$p-snapshot/repo/README.md")"
  grep -qF "Offline-Installation: $title" <<<"$out"
done
python-snapshot/repo/.venv/bin/python -c "import click, markupsafe._speedups"
pyproject-snapshot/repo/.venv/bin/python -c "import demo_paket; assert demo_paket.ERGEBNIS == '&lt;ok&gt;'"
(cd npm-snapshot/repo && node -e "if (!require('is-number')(5)) process.exit(1)" && node pruefe-binaerpakete.js)
echo "install.sh ok"

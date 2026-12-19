#!/usr/bin/env bash
# Baut aus allen Fixtures Snapshots (ZIP) ohne PDF.  Aufruf: tests/build-fixtures.sh <zielordner>
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for dir in "$HERE"/fixtures/*/; do
  "${PYTHON:-python3}" "$HERE/../bundler/build_snapshot.py" --repo "$dir" --name "$(basename "$dir")" \
    --version test --out "$1" --zip --no-pdf
done
if grep -rn "FEHLER" "$1"/*/deps/LIESMICH.txt; then exit 1; fi

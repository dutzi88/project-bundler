#!/usr/bin/env bash
# Buendelt mehrere Repositories zentral zu Offline-Snapshots – ohne die Projekt-Repos anzufassen.
#
# Aufruf:  ./bundle-repos.sh [repos.txt] [ausgabeordner]
#
# repos.txt – eine Zeile pro Projekt, Kommentare mit #:
#   <quelle> [ref]
#     quelle: owner/repo (GitHub), eine Git-URL oder ein lokaler Pfad
#     ref:    Tag oder Branch (optional, Default: Standard-Branch)
#
# Projektspezifische Einstellungen ohne Commit im Projekt-Repo:
#   configs/<repo-name>.snapshot.toml  (hat Vorrang vor .snapshot.toml im Repo)
#
# Umgebungsvariablen: PYTHON, PANDOC, WEASYPRINT, BUNDLER_ARGS (zusaetzliche Argumente)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIST="${1:-$HERE/repos.txt}"
OUT="$(mkdir -p "${2:-$HERE/exports}" && cd "${2:-$HERE/exports}" && pwd)"
PY="${PYTHON:-python3}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

[ -f "$LIST" ] || { echo "Liste nicht gefunden: $LIST" >&2; exit 1; }

ok=(); failed=()
while read -r src ref _rest || [ -n "${src:-}" ]; do
  [[ -z "${src:-}" || "$src" == \#* ]] && continue
  name="$(basename "${src%.git}")"
  echo
  echo "=================== $src ${ref:-} ==================="

  if [ -d "$src" ]; then
    dir="$(cd "$src" && pwd)"
    if [ -n "${ref:-}" ]; then
      dir="$WORK/$name"
      git clone -q "$src" "$dir" && git -C "$dir" checkout -q "$ref"
    fi
  else
    dir="$WORK/$name"
    if [[ "$src" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
      if command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
        gh repo clone "$src" "$dir" -- -q ${ref:+--branch "$ref"}
      else
        git clone -q ${ref:+--branch "$ref"} "https://github.com/$src.git" "$dir"
      fi
    else
      git clone -q ${ref:+--branch "$ref"} "$src" "$dir"
    fi || { echo "Klonen fehlgeschlagen: $src" >&2; failed+=("$src"); continue; }
  fi

  args=(--repo "$dir" --out "$OUT" --zip --force)
  [ -n "${ref:-}" ] && args+=(--version "$ref")
  [ -f "$HERE/configs/$name.snapshot.toml" ] && args+=(--config "$HERE/configs/$name.snapshot.toml")
  # shellcheck disable=SC2206
  [ -n "${BUNDLER_ARGS:-}" ] && args+=($BUNDLER_ARGS)

  if "$PY" "$HERE/bundler/build_snapshot.py" "${args[@]}"; then
    ok+=("$src")
  else
    failed+=("$src")
  fi
done < "$LIST"

echo
echo "Erfolgreich: ${#ok[@]}  ${ok[*]:-}"
echo "Fehlgeschlagen: ${#failed[@]}  ${failed[*]:-}"
echo "Ausgabe: $OUT"
ls -1 "$OUT"/*.zip 2>/dev/null || true
[ ${#failed[@]} -eq 0 ]

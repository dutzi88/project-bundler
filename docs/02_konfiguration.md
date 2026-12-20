# Konfiguration

Ohne Konfiguration funktioniert alles mit sinnvollen Vorgaben. Anpassungen stehen in einer
TOML-Datei, die an einem von zwei Orten liegt:

| Ort | Wann |
| --- | --- |
| `.snapshot.toml` im Projekt-Repo | wenn das Projekt-Repo ohnehin angepasst wird (Variante B) |
| `configs/<repo-name>.snapshot.toml` in diesem Repo | Projekt-Repo bleibt unberührt (Variante A); hat Vorrang |
| `--config pfad.toml` | beliebige Datei, lokal |

Vollständiges Beispiel: [`configs/example.snapshot.toml`](../configs/example.snapshot.toml).

## Schlüssel

| Schlüssel | Vorgabe | Bedeutung |
| --- | --- | --- |
| `title` | erstes H1 der README | Titel in HTML und PDF |
| `description` | leer | Untertitel auf Titelseite und Übersicht |
| `name` | Repo-Name | Paketname `<name>-snapshot` |
| `snapshot.exclude` | `[".github/", ".agents/"]` | nicht übernehmen |
| `snapshot.allow` | `[]` | Secret-ähnliche Dateien trotzdem übernehmen |
| `docs.order` | `["README.md", "docs/"]` | Reihenfolge der Dokumente, übrige folgen |
| `docs.exclude` | `[]` | `.md`-Dateien, die nicht als Dokument erscheinen (bleiben in `repo/`) |
| `pdf.enabled` | `true` | PDF erzeugen |
| `pdf.appendix_include` | `["**"]` | Textdateien im Quellcode-Anhang |
| `pdf.appendix_exclude` | Lockfiles, `*.svg`, `*.min.js`, `*.map` | nicht abdrucken |
| `pdf.appendix_max_bytes` | `150000` | grössere Dateien nur auflisten |
| `html.max_file_bytes` | `1000000` | grössere Textdateien in START.html nur verlinken |
| `html.highlight_max_bytes` | `300000` | Syntax-Hervorhebung bis zu dieser Grösse |
| `deps.enabled` | `true` | Abhängigkeiten laden |
| `deps.python` | `true` | `requirements.txt`, sonst `pyproject.toml`/`setup.py` |
| `deps.python_platforms` | `[]` | zusätzliche Wheel-Plattformen, z. B. `["win_amd64", "macosx_11_0_arm64"]` |
| `deps.python_version` | leer | Python-Zielversion für die Zusatzplattformen, z. B. `"3.12"` |
| `deps.npm` | `true` | `npm ci` in `deps/npm-cache` (nur mit `package-lock.json`) |
| `deps.npm_platforms` | `["win32-x64"]` | zusätzliche Plattformen für npm-Binärpakete (`<os>-<cpu>`), z. B. `"win32-arm64"`, `"darwin-arm64"` |
| `deps.commands` | `[]` | eigene Shell-Befehle; `$SNAPSHOT_DEPS_DIR` zeigt auf `deps/` |

## Muster

Die Muster funktionieren wie `.gitignore`:

- `*.log` passt in jedem Verzeichnis
- `docs/archiv/` passt auf das Verzeichnis samt Inhalt
- `src/**/*.py` passt auf Python-Dateien unter `src/` in beliebiger Tiefe
- ein Muster mit `/` ist ab der Repo-Wurzel verankert

## Kommandozeile

```text
python3 bundler/build_snapshot.py [--repo PFAD] [--out DIR] [--config DATEI]
    [--name NAME] [--title TITEL] [--version VERSION] [--source-url URL]
    [--pandoc PFAD] [--weasyprint PFAD] [--python PFAD]
    [--no-pdf] [--no-deps] [--require-pdf] [--zip] [--force]
```

Statt `--pandoc`/`--weasyprint` gehen auch die Umgebungsvariablen `PANDOC` und `WEASYPRINT`.

## Eigene Installationslogik

Bringt ein Projekt ein eigenes `install.sh` bzw. `install.ps1` im Wurzelverzeichnis mit, rufen die
erzeugten Skripte dieses in `repo/` auf. Zwei Umgebungsvariablen stehen bereit:

- `SNAPSHOT_ROOT`: Paket-Hauptordner
- `SNAPSHOT_DEPS_DIR`: Ordner `deps/`

Ein projekteigenes Skript sollte damit offline installieren, zum Beispiel
`pip install --no-index --find-links "$SNAPSHOT_DEPS_DIR/python" -r requirements.txt`.

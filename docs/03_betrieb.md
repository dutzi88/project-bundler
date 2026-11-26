# Betrieb

## GitHub Action (im Projekt-Repo)

Das Repository ist zugleich eine Composite Action. Einbinden mit
[`examples/offline-snapshot.yml`](../examples/offline-snapshot.yml):

```yaml
- uses: actions/checkout@v4
  with:
    fetch-depth: 0
- uses: dutzi88/project-bundler@v1
```

| Eingabe | Vorgabe | Bedeutung |
| --- | --- | --- |
| `repo-path` | `.` | Pfad zum ausgecheckten Repo |
| `output-dir` | `snapshot-dist` | Zielverzeichnis |
| `name`, `title`, `version`, `config` | leer | wie die gleichnamigen CLI-Optionen |
| `pdf` | `true` | PDF erzeugen; schlägt fehl, wenn das nicht klappt |
| `deps` | `true` | Offline-Abhängigkeiten laden |
| `upload-artifact` | `true` | ZIP als Workflow-Artefakt |
| `retention-days` | `90` | Aufbewahrung des Artefakts |
| `attach-to-release` | `auto` | `auto` hängt nur bei `release`-Events an, `true` immer, `false` nie |

Ausgaben: `package-name`, `package-dir`, `zip-path`.

Für den Release-Upload braucht der Job `permissions: contents: write`. `@v1` zeigt auf den
gleichnamigen Tag in `dutzi88/project-bundler`; nach Änderungen den Tag nachziehen
(`git tag -f v1 && git push -f origin v1`) oder `@main` verwenden.

Das Repo ist privat. Damit andere eigene Repos die Action nutzen dürfen, ist unter
*Settings → Actions → General → Access* „Accessible from repositories owned by the user“ gesetzt.
Repos anderer Accounts oder Organisationen (z. B. beim Arbeitgeber) können eine private Action nicht
verwenden; dort den zentralen Export nutzen oder das Repo dorthin kopieren.

## Zentraler Export (mehrere Repos)

`bundle-repos.sh` liest [`repos.txt`](../repos.txt):

```text
# quelle                       ref (optional)
acme/foerdersteuerung          v1.4.0
acme/messdaten-auswertung
https://git.example.com/x.git  main
/projects/lokales-projekt
```

- `owner/repo` wird mit `gh repo clone` geholt, wenn `gh` angemeldet ist (private Repos), sonst per HTTPS.
- Mit `ref` wird genau dieser Tag/Branch exportiert; er erscheint als Version im Paket.
- Ein Fehler bei einem Repo bricht die anderen nicht ab; am Ende steht eine Zusammenfassung.
- `BUNDLER_ARGS="--no-deps"` reicht Optionen an alle Builds durch.

Auf GitHub erledigt der Workflow `bundle-selected.yml` dasselbe. Für private Repos ein Fine-grained
Personal Access Token mit **Contents: read** auf die betreffenden Repos als Secret `BUNDLER_TOKEN`
hinterlegen.

## Lokale Werkzeuge

| Werkzeug | Zweck | Installation (Debian/Ubuntu) |
| --- | --- | --- |
| Python ≥ 3.11 | Build-Skript | `apt install python3 python3-pip` |
| git | Dateiliste, Metadaten | `apt install git` |
| pandoc | Markdown → HTML | `apt install pandoc` |
| WeasyPrint | HTML → PDF | `apt install weasyprint` oder `pip install weasyprint` |
| npm | nur für npm-Projekte | Node.js |

Fehlt pandoc, zeigt `START.html` Markdown als Rohtext und es entsteht kein PDF. Fehlt WeasyPrint,
entsteht kein PDF. Mit `--require-pdf` bricht der Build in beiden Fällen ab.

Unter Windows ist WSL der einfachste Weg; alternativ den GitHub-Workflow nutzen.

## Prüfen eines Pakets

```bash
cd projekt-snapshot
sha256sum -c MANIFEST.sha256        # Linux
shasum -a 256 -c MANIFEST.sha256    # macOS
```

## Fehlerbehebung

| Symptom | Ursache / Lösung |
| --- | --- |
| `WARNUNG: Moegliches Secret ausgeschlossen` | gewollt; falls die Datei harmlos ist: `[snapshot] allow = ["pfad"]` |
| Windows-Installation: `No matching distribution` | Wheels nur für Linux geladen → `deps.python_platforms = ["win_amd64"]` und `python_version` setzen |
| npm-Pakete fehlen | kein `package-lock.json` im Repo; einmal `npm install` ausführen und den Lockfile committen |
| Mermaid-Diagramme als Code | Diagramme werden derzeit als Quelltext dargestellt |
| Bild fehlt im PDF | Pfad muss relativ zum Dokument sein und auf eine Datei im Repo zeigen |
| `… existiert und ist kein Snapshot-Ordner` | Zielordner enthält fremde Dateien; anderen `--out` wählen oder `--force` |

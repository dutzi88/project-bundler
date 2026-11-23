<img src="assets/icon.svg" width="64" height="64" alt="">

# Project Bundler

Exportiert abgeschlossene Projekte aus Git-Repositories als **autarke Offline-Pakete**: dokumentiert,
ohne Git-Historie und mit allem, was man für spätere Weiterarbeit braucht.

```text
projektname-snapshot/
├── START.html               Interaktive Oberfläche: gerendertes Markdown, Code-Explorer, Suche
├── Gesamtdokumentation.pdf  Lineares Handbuch mit Inhaltsverzeichnis und Anhang
├── install.sh / install.ps1 Offline-Installation (Linux/macOS bzw. Windows)
├── MANIFEST.sha256          Prüfsummen aller Projektdateien
├── snapshot.json            Metadaten: Commit, Version, Quelle, Erstellzeit
├── repo/                    1:1-Snapshot der versionierten Dateien (ohne .git)
└── deps/                    Vorab geladene Pakete (Python-Wheels, npm-Cache, eigene Downloads)
```

Das Paket bedient drei Arten von Nutzern:

| Zugang | Für wen | Inhalt |
| --- | --- | --- |
| **Lesen**: `Gesamtdokumentation.pdf` | Einlesen von vorne nach hinten, Drucken | Titelseite, Inhaltsverzeichnis mit Seitenzahlen, alle Dokumente, Verzeichnisbaum, Quellcode-Anhang |
| **Erkunden**: `START.html` | gezielt navigieren, suchen, Code kopieren | läuft ohne Server und ohne Internet direkt per Doppelklick |
| **Ausführen**: `repo/` + `install.*` | Implementierer | Originaldateien plus Abhängigkeiten aus `deps/` |

## Schnellstart

### Variante A: zentral exportieren (empfohlen für abgeschlossene Projekte)

Die Projekt-Repos bleiben unverändert. Repos in [`repos.txt`](repos.txt) eintragen und ausführen:

```bash
./bundle-repos.sh                 # liest repos.txt, schreibt nach exports/
./bundle-repos.sh liste.txt out/  # eigene Liste und eigenes Zielverzeichnis
```

Benötigt lokal `python3` (ab 3.11), `git`, `pandoc` und `weasyprint`; für private GitHub-Repos ein
angemeldetes `gh`. Projektspezifische Einstellungen liegen als `configs/<repo>.snapshot.toml` in diesem Repo.

Ohne lokale Werkzeuge geht es auch über GitHub: Workflow **„Ausgewaehlte Repos buendeln“**
([`.github/workflows/bundle-selected.yml`](.github/workflows/bundle-selected.yml)) manuell starten.
Die ZIPs kommen dann als Workflow-Artefakt.

### Variante B: im Projekt-Repo bei jedem Release

[`examples/offline-snapshot.yml`](examples/offline-snapshot.yml) nach `.github/workflows/` des Projekts
kopieren und `OWNER` ersetzen. Bei jedem veröffentlichten Release hängt die Action
`<repo>-snapshot.zip` an das Release.

### Variante C: einzelnes Repo lokal

```bash
python3 bundler/build_snapshot.py --repo ../mein-projekt --out dist --zip
```

## Weiterführend

- [Konzept und Aufbau](docs/01_konzept.md): was in welchem Teil des Pakets landet und warum
- [Konfiguration](docs/02_konfiguration.md): `.snapshot.toml`, Reihenfolge, Anhang, Abhängigkeiten
- [Betrieb](docs/03_betrieb.md): GitHub Action, Batch-Export, lokale Werkzeuge, Fehlerbehebung

## Gut zu wissen

- **Nur versionierte Dateien** (`git ls-files`) landen in `repo/`. Build-Artefakte, `node_modules` und
  lokale Dateien bleiben draussen; `.github/` wird standardmässig ausgeschlossen.
- **Secrets-Schutz:** Dateien wie `.env`, `*.key`, `*.pem`, `id_rsa*`, `.npmrc` werden nicht übernommen
  (Ausnahme: `*.example`, `*.sample`, `*.template`). Ausgeschlossene Dateien werden im Build-Log und
  in `START.html` aufgeführt. Freigabe über `[snapshot] allow`. Ein vollständiger Secret-Scan ist das
  nicht, die Repos sollten vorher sauber sein.
- **Zugangsdaten in Remote-URLs** werden entfernt, bevor die Quelle in Paket und PDF erscheint.

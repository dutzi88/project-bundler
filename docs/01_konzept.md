# Konzept und Aufbau

Abgeschlossene Projekte sollen für später verfügbar, nachvollziehbar dokumentiert und als Basis für
darauf aufbauende Arbeiten nutzbar sein, auch ohne Zugriff auf GitHub. Ohne Git-Historie reduziert
sich ein Projekt auf einen sauberen, identisch strukturierten Dateischnappschuss (`repo/`). Um ihn
herum stellt das Paket drei Zugangswege bereit.

```mermaid
flowchart TD
    GH[GitHub Repository] --> B[build_snapshot.py]
    B --> Snap[repo/: 1:1-Datei-Snapshot]
    B --> Deps[deps/: Offline-Pakete]
    B --> HTML[START.html: Markdown + Code-Explorer + Suche]
    B --> PDF[Gesamtdokumentation.pdf mit ToC]
    Snap & Deps & HTML & PDF --> ZIP[projektname-snapshot.zip]
    ZIP --> U1[Leser: PDF]
    ZIP --> U2[Explorer: START.html]
    ZIP --> U3[Implementierer: repo/ + install.sh/.ps1]
```

## Ablauf im Build

1. **Dateien sammeln:** `git ls-files` (inklusive Submodule). Ausschlüsse und Secret-Muster werden
   angewendet; Text und Binär werden per Inhalt unterschieden (UTF-8, Fallback Windows-1252).
2. **`repo/`:** Kopie der Dateien inklusive Ausführungsrechten. Symlinks werden aufgelöst, damit das
   ZIP auch unter Windows funktioniert.
3. **`deps/`:** `pip download` für `requirements.txt` bzw. `pyproject.toml`, optional zusätzlich für
   Windows; `npm ci` in einen Paket-Cache, wenn ein `package-lock.json` vorhanden ist
   (Binärpakete auch für Windows x64); eigene Befehle.
4. **`install.sh` / `install.ps1`:** Ruft ein projekteigenes `install.sh`/`install.ps1` auf, sofern
   vorhanden, und installiert sonst aus `deps/` (Python in `repo/.venv`, npm offline).
5. **`Gesamtdokumentation.pdf`:** pandoc wandelt jedes Dokument einzeln in HTML um, das Skript
   setzt daraus ein Buch zusammen und WeasyPrint rendert es zum PDF.
6. **`START.html`:** Eine einzige HTML-Datei. Markdown ist schon beim Build mit pandoc gerendert
   (Tabellen, Aufgabenlisten, Fussnoten, Überschriften-Anker), Quellcode ist hervorgehoben. Rohtext
   für Suche und Kopieren ist als JSON eingebettet, externe Abhängigkeiten gibt es keine.
7. **`MANIFEST.sha256`, `snapshot.json`, ZIP.**

## Aufbau des PDFs

| Teil | Inhalt |
| --- | --- |
| Titelseite | Titel, Version, Commit, Commit-Datum, Quelle, Erstellzeit |
| Inhaltsverzeichnis | Teile, Kapitel und Abschnitte mit Seitenzahlen; PDF-Lesezeichen |
| Teil 1: Dokumentation | `README.md`, dann `docs/` (natürlich sortiert), dann übrige `.md`. Jedes Dokument ist ein Kapitel, sein erstes H1 wird zum Kapiteltitel |
| Teil 2: Verzeichnisstruktur | Baum aller Dateien in `repo/` |
| Teil 3: Quellcode und Konfiguration | Textdateien mit Syntax-Hervorhebung; Lockfiles, Minifiziertes und übergrosse Dateien landen in einer Liste „Nicht abgedruckt“ |

Relative Links zwischen Dokumenten werden zu Sprüngen innerhalb des PDFs; Bilder werden aus `repo/`
eingebunden.

## START.html

- Navigation mit Übersicht, Dokumentation (in Lesereihenfolge, mit Weiter/Zurück) und Dateibaum
- Volltextsuche über Dateinamen und Inhalte mit Trefferzahl und Textausschnitt; Treffer werden markiert
- Code-Ansicht mit Zeilennummern, Umbruch-Schalter, Direktlink auf Zeilen (`#/pfad/datei.py#L42`)
- Kopierknöpfe für ganze Dateien und einzelne Codeblöcke
- Relative Links in Dokumenten führen zur jeweiligen Datei, Bilder und Binärdateien kommen aus `repo/`
- Hell/Dunkel automatisch oder umschaltbar, druckbar, funktioniert auch auf dem Handy

## Didaktische Reihenfolge

Die Reihenfolge der Dokumente folgt den Dateinamen. Eine Nummerierung im `docs/`-Ordner sorgt dafür,
dass Navigation und PDF-Kapitel stimmen:

```text
docs/
├── 01_uebersicht.md
├── 02_architektur.md
├── 03_installation.md
└── 10_betrieb.md
```

Die Sortierung ist natürlich (`2` vor `10`). Andere Reihenfolgen lassen sich über `[docs] order`
festlegen, siehe [Konfiguration](02_konfiguration.md).

#!/usr/bin/env python3
"""Offline-Snapshot-Bundler.

Erzeugt aus einem Git-Repository ein autarkes Offline-Paket:

    <name>-snapshot/
    ├── START.html               interaktive Oberflaeche (gerendertes Markdown, Code-Explorer, Suche)
    ├── Gesamtdokumentation.pdf  lineares Handbuch mit Inhaltsverzeichnis und Anhang
    ├── install.sh / install.ps1 Installation aus deps/ (oder Wrapper um repo/install.*)
    ├── MANIFEST.sha256          Pruefsummen aller Dateien in repo/
    ├── snapshot.json            Metadaten (Commit, Version, Quelle, Erstellzeit)
    ├── repo/                    1:1-Snapshot der versionierten Dateien (ohne .git)
    └── deps/                    vorab geladene Abhaengigkeiten fuer Offline-Setup

Benoetigt Python >= 3.11, fuer HTML-Rendering und PDF zusaetzlich `pandoc`,
fuer das PDF `weasyprint`. Fehlen diese, wird degradiert (siehe --require-pdf).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
GENERATOR = "project-bundler 1.0"

LOCKFILES = [
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
    "poetry.lock", "uv.lock", "Pipfile.lock", "Cargo.lock", "composer.lock",
    "Gemfile.lock", "go.sum", "packages.lock.json",
]

DEFAULT_CONFIG: dict = {
    "name": "",
    "title": "",
    "description": "",
    "snapshot": {
        "exclude": [".github/", ".agents/"],
        # Dateien, die wie Secrets aussehen, werden ausgeschlossen – ausser sie stehen hier.
        "allow": [],
    },
    "docs": {
        "order": ["README.md", "docs/"],
        "exclude": [],
    },
    "html": {
        "max_file_bytes": 1_000_000,
        "highlight_max_bytes": 300_000,
    },
    "pdf": {
        "enabled": True,
        "appendix_include": ["**"],
        "appendix_exclude": LOCKFILES + ["*.svg", "*.min.js", "*.min.css", "*.map"],
        "appendix_max_bytes": 150_000,
    },
    "deps": {
        "enabled": True,
        "python": True,
        "python_platforms": [],
        "python_version": "",
        "npm": True,
        "npm_platforms": ["win32-x64"],
        "commands": [],
    },
}

SECRET_PATTERNS = [
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.kdbx",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", ".npmrc", ".pypirc", ".netrc",
    "secrets.yaml", "secrets.yml", "secrets.json", "credentials.json", "*.tfstate",
]
SECRET_SAFE_SUFFIXES = (".example", ".sample", ".template", ".dist", ".pub")

IGNORE_DIRS_NO_GIT = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".tox", ".mypy_cache"}

MD_EXTS = {".md", ".markdown", ".mdown"}

LANG_BY_EXT = {
    ".py": "python", ".pyw": "python", ".sh": "bash", ".bash": "bash", ".zsh": "zsh",
    ".ps1": "powershell", ".psm1": "powershell", ".bat": "dosbat", ".cmd": "dosbat",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".json": "json", ".jsonc": "json",
    ".yml": "yaml", ".yaml": "yaml", ".toml": "toml", ".ini": "ini", ".cfg": "ini",
    ".conf": "ini", ".properties": "ini", ".xml": "xml", ".svg": "xml", ".html": "html",
    ".htm": "html", ".css": "css", ".scss": "scss", ".c": "c", ".h": "c", ".cpp": "cpp",
    ".cc": "cpp", ".hpp": "cpp", ".cs": "cs", ".java": "java", ".kt": "kotlin", ".go": "go",
    ".rs": "rust", ".rb": "ruby", ".php": "php", ".sql": "sql", ".lua": "lua", ".r": "r",
    ".pl": "perl", ".swift": "swift", ".scala": "scala", ".dart": "dart", ".tex": "latex",
    ".md": "markdown", ".markdown": "markdown", ".dockerfile": "dockerfile", ".mk": "makefile",
    ".cmake": "cmake", ".st": "pascal", ".scl": "pascal", ".vb": "vbnet", ".bas": "vbnet",
    ".csv": "", ".txt": "", ".diff": "diff", ".patch": "diff", ".nix": "nix", ".tf": "hcl",
    ".hcl": "hcl", ".graphql": "graphql", ".proto": "protobuf", ".vue": "html",
}
LANG_BY_NAME = {
    "dockerfile": "dockerfile", "containerfile": "dockerfile", "makefile": "makefile",
    "gnumakefile": "makefile", "cmakelists.txt": "cmake", "jenkinsfile": "groovy",
    ".bashrc": "bash", ".gitignore": "", ".dockerignore": "",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".ico"}


# --------------------------------------------------------------------------- helpers

def log(msg: str) -> None:
    print(f"[bundler] {msg}", file=sys.stderr, flush=True)


def warn(msg: str) -> None:
    print(f"[bundler] WARNUNG: {msg}", file=sys.stderr, flush=True)


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


_glob_cache: dict[str, re.Pattern] = {}


def glob_re(pattern: str) -> re.Pattern:
    """Gitignore-aehnliche Glob-Muster: `*`, `?`, `**`; ohne `/` wird ueberall per Name gematcht,
    ein abschliessender `/` meint ein Verzeichnis samt Inhalt."""
    if pattern in _glob_cache:
        return _glob_cache[pattern]
    pat = pattern.strip()
    if pat.endswith("/"):
        pat += "**"
    anchored = "/" in pat.rstrip("*").rstrip("/") or pat.startswith("/")
    pat = pat.lstrip("/")
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pat.startswith("**", i):
            out += ".*"
            i += 2
        elif pat[i] == "*":
            out += "[^/]*"
            i += 1
        elif pat[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pat[i])
            i += 1
    if not anchored:
        out = "(?:.*/)?" + out
    rx = re.compile(out, re.IGNORECASE)
    _glob_cache[pattern] = rx
    return rx


def path_matches(path: str, patterns: list[str]) -> bool:
    """True, wenn der Pfad oder eines seiner Elternverzeichnisse auf ein Muster passt."""
    parts = path.split("/")
    candidates = [path] + ["/".join(parts[:i]) for i in range(1, len(parts))]
    return any(glob_re(p).fullmatch(c) for p in patterns for c in candidates)


def natural_key(path: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", path)]


def human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def run(cmd: list[str], cwd: Path | None = None, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, check=True, **kw)


def git(repo: Path, *args: str) -> str | None:
    try:
        res = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
        return res.stdout.strip() or None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def sanitize_remote(url: str | None) -> str:
    """Entfernt Zugangsdaten aus Remote-URLs und macht SSH-URLs zu https-Links."""
    if not url:
        return ""
    m = re.match(r"^git@([^:]+):(.+?)(?:\.git)?$", url)
    if m:
        return f"https://{m.group(1)}/{m.group(2)}"
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme in ("http", "https"):
        netloc = parsed.hostname or ""
        if parsed.port:
            netloc += f":{parsed.port}"
        path = re.sub(r"\.git$", "", parsed.path)
        return urllib.parse.urlunsplit((parsed.scheme, netloc, path, "", ""))
    return ""


def detect_lang(rel: str) -> str:
    name = rel.rsplit("/", 1)[-1].lower()
    if name in LANG_BY_NAME:
        return LANG_BY_NAME[name]
    if name.startswith("dockerfile"):
        return "dockerfile"
    ext = os.path.splitext(name)[1]
    return LANG_BY_EXT.get(ext, "")


# --------------------------------------------------------------------------- model

@dataclass
class RepoFile:
    rel: str
    size: int
    is_text: bool
    content: str = ""
    lang: str = ""
    is_doc: bool = False


@dataclass
class Snapshot:
    repo: Path
    cfg: dict
    files: list[RepoFile] = field(default_factory=list)
    excluded_secrets: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    @property
    def by_path(self) -> dict[str, RepoFile]:
        return {f.rel: f for f in self.files}


# --------------------------------------------------------------------------- collect

def list_repo_files(repo: Path) -> list[str]:
    out = None
    if (repo / ".git").exists():
        try:
            res = subprocess.run(
                ["git", "-C", str(repo), "ls-files", "-z", "--cached", "--recurse-submodules"],
                capture_output=True, check=True,
            )
            out = [p for p in res.stdout.decode("utf-8", "surrogateescape").split("\0") if p]
        except (subprocess.CalledProcessError, FileNotFoundError):
            warn("git ls-files fehlgeschlagen – falle auf Verzeichnis-Scan zurueck.")
    if out is None:
        out = []
        for root, dirs, names in os.walk(repo):
            dirs[:] = sorted(d for d in dirs if d not in IGNORE_DIRS_NO_GIT)
            for n in names:
                out.append(Path(root, n).relative_to(repo).as_posix())
    result = []
    for rel in sorted(set(out), key=natural_key):
        p = repo / rel
        if p.is_file():  # folgt Symlinks; geloeschte/kaputte Eintraege fallen raus
            result.append(rel)
    return result


def is_secret_like(rel: str, allow: list[str]) -> bool:
    name = rel.rsplit("/", 1)[-1].lower()
    if name.endswith(SECRET_SAFE_SUFFIXES) or path_matches(rel, allow):
        return False
    return path_matches(rel, SECRET_PATTERNS)


def collect(repo: Path, cfg: dict) -> Snapshot:
    snap = Snapshot(repo=repo, cfg=cfg)
    excl = cfg["snapshot"]["exclude"]
    allow = cfg["snapshot"]["allow"]
    doc_excl = cfg["docs"]["exclude"]
    for rel in list_repo_files(repo):
        if path_matches(rel, excl):
            continue
        if is_secret_like(rel, allow):
            snap.excluded_secrets.append(rel)
            continue
        p = repo / rel
        data = p.read_bytes()
        is_text = b"\0" not in data[:8192]
        content = ""
        if is_text:
            try:
                content = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                try:
                    content = data.decode("cp1252")
                except UnicodeDecodeError:
                    is_text = False
        content = content.replace("\r\n", "\n").replace("\r", "\n")
        ext = os.path.splitext(rel)[1].lower()
        snap.files.append(RepoFile(
            rel=rel, size=len(data), is_text=is_text, content=content if is_text else "",
            lang=detect_lang(rel) if is_text else "",
            is_doc=is_text and ext in MD_EXTS and not path_matches(rel, doc_excl),
        ))
    for s in snap.excluded_secrets:
        warn(f"Moegliches Secret ausgeschlossen: {s} (freigeben ueber [snapshot] allow)")
    return snap


def order_docs(snap: Snapshot) -> list[RepoFile]:
    docs = [f for f in snap.files if f.is_doc]
    placed: list[RepoFile] = []
    seen: set[str] = set()
    for pat in snap.cfg["docs"]["order"]:
        for f in sorted(docs, key=lambda d: natural_key(d.rel)):
            if f.rel not in seen and path_matches(f.rel, [pat]) and ("/" in pat or "/" not in f.rel or pat.endswith("/")):
                placed.append(f)
                seen.add(f.rel)
    rest = sorted((f for f in docs if f.rel not in seen), key=lambda d: (d.rel.count("/"), natural_key(d.rel)))
    return placed + rest


def gather_meta(repo: Path, cfg: dict, args: argparse.Namespace, docs: list[RepoFile]) -> dict:
    gh_repo = os.environ.get("GITHUB_REPOSITORY", "")
    source = args.source_url or ""
    if not source and gh_repo:
        source = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{gh_repo}"
    if not source:
        source = sanitize_remote(git(repo, "remote", "get-url", "origin"))
    name = args.name or cfg.get("name") or (gh_repo.split("/")[-1] if gh_repo else "") \
        or (source.rstrip("/").split("/")[-1] if source else "") or repo.resolve().name
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "projekt"

    version = args.version
    if not version and os.environ.get("GITHUB_REF_TYPE") == "tag":
        version = os.environ.get("GITHUB_REF_NAME", "")
    if not version:
        version = git(repo, "describe", "--tags", "--always", "--dirty") or ""

    readme_title = ""
    for d in docs:
        t, _ = split_title(d.content)
        if t:
            readme_title = t
            break
    title = args.title or cfg.get("title") or readme_title or name

    commit = git(repo, "rev-parse", "HEAD") or os.environ.get("GITHUB_SHA", "")
    return {
        "name": name,
        "title": title,
        "description": cfg.get("description", ""),
        "version": version,
        "commit": commit,
        "commit_short": commit[:10],
        "commit_date": git(repo, "log", "-1", "--format=%cI") or "",
        "branch": os.environ.get("GITHUB_REF_NAME", "") or git(repo, "rev-parse", "--abbrev-ref", "HEAD") or "",
        "source_url": source,
        "created": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
        "generator": GENERATOR,
    }


# --------------------------------------------------------------------------- markdown helpers

H1_RE = re.compile(r"^#\s+(.+?)\s*#*\s*$")
FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


def split_title(md: str) -> tuple[str, str]:
    """Liefert (Titel, Markdown ohne Titelzeile), wenn die erste Ueberschrift ein H1 ist."""
    lines = md.split("\n")
    fence = None
    for i, line in enumerate(lines):
        m = FENCE_RE.match(line)
        if m:
            tok = m.group(1)
            if fence is None:
                fence = tok
            elif tok[0] == fence[0] and len(tok) >= len(fence):
                fence = None
            continue
        if fence:
            continue
        if line.startswith("#"):
            h = H1_RE.match(line)
            if h:
                return h.group(1).strip(), "\n".join(lines[:i] + lines[i + 1:])
            return "", md
        if i + 1 < len(lines) and line.strip() and re.match(r"^=+\s*$", lines[i + 1]) and not line.startswith(("<", "!", "[")):
            return line.strip(), "\n".join(lines[:i] + lines[i + 2:])
    return "", md


def fence_for(text: str) -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


TAG_RE = re.compile(r"<[^>]+>")


def strip_tags(s: str) -> str:
    return html.unescape(TAG_RE.sub("", s)).strip()


# --------------------------------------------------------------------------- pandoc

class Pandoc:
    def __init__(self, exe: str | None):
        self.exe = exe

    @property
    def ok(self) -> bool:
        return bool(self.exe)

    def convert(self, text: str, args: list[str]) -> str:
        res = subprocess.run(
            [self.exe, "--wrap=none", *args], input=text.encode("utf-8"),
            capture_output=True, check=True,
        )
        return res.stdout.decode("utf-8")

    def md_to_html(self, md: str, extra: list[str] | None = None) -> str:
        return self.convert(md, ["-f", "gfm", "-t", "html5", *(extra or [])])

    def highlight_many(self, items: list[tuple[str, str]], id_prefix: str) -> list[str | None]:
        """Hebt viele Codebloecke in wenigen pandoc-Aufrufen hervor. Liefert None bei Fehlern."""
        results: list[str | None] = [None] * len(items)
        chunk = 40
        for start in range(0, len(items), chunk):
            part = items[start:start + chunk]
            buf = []
            for i, (lang, code) in enumerate(part):
                f = fence_for(code)
                cls = f"{{.{lang}}}" if lang else ""
                buf.append(f"<!--SNAP:{start + i}-->\n\n{f} {cls}\n{code.rstrip(chr(10))}\n{f}\n")
            buf.append(f"<!--SNAP:END-->\n")
            try:
                out = self.convert("\n".join(buf), [
                    "-f", "markdown-raw_tex", "-t", "html5", "--preserve-tabs",
                    f"--id-prefix={id_prefix}{start}-",
                ])
            except subprocess.CalledProcessError as e:
                warn(f"Syntax-Highlighting fuer Block {start}.. fehlgeschlagen: {e.stderr.decode(errors='replace')[:200]}")
                continue
            pieces = re.split(r"<!--SNAP:(\d+|END)-->", out)
            for j in range(1, len(pieces) - 1, 2):
                if pieces[j] != "END":
                    results[int(pieces[j])] = pieces[j + 1].strip()
        return results


def find_exe(explicit: str | None, env: str, names: list[str]) -> str | None:
    cand = explicit or os.environ.get(env)
    if cand:
        return cand if (shutil.which(cand) or Path(cand).exists()) else None
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


def plain_code_html(code: str) -> str:
    lines = code.rstrip("\n").split("\n")
    body = "\n".join(f"<span>{html.escape(l)}</span>" for l in lines)
    return f'<div class="sourceCode"><pre class="plain"><code>{body}</code></pre></div>'


ATTR_RE = re.compile(r'(<(?:a|img|source|video|audio|iframe)\b[^>]*?\s(href|src)=")([^"]*)(")', re.IGNORECASE)
SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def rewrite_links(fragment: str, doc_rel: str, resolver) -> str:
    base = posixpath.dirname(doc_rel)

    def fix(m: re.Match) -> str:
        url = html.unescape(m.group(3))
        if not url or url.startswith(("#", "/", "//")) or SCHEME_RE.match(url):
            return m.group(0)
        path, _, frag = url.partition("#")
        path = urllib.parse.unquote(path.split("?", 1)[0])
        target = posixpath.normpath(posixpath.join(base, path)) if path else doc_rel
        if target.startswith("../") or target == "..":
            return m.group(0)
        new = resolver(target, frag, m.group(2).lower())
        if new is None:
            return m.group(0)
        return m.group(1) + html.escape(new, quote=True) + m.group(4)

    return ATTR_RE.sub(fix, fragment)


IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
CHECKBOX_RE = re.compile(r'<input\b[^>]*type="checkbox"[^>]*>', re.IGNORECASE)


def print_fixups(fragment: str) -> str:
    """Druckanpassungen: width/height-Attribute von Bildern als CSS (WeasyPrint ignoriert sie z. T.
    bei SVG), Task-Listen-Checkboxen als Symbole."""
    def img(m: re.Match) -> str:
        tag = m.group(0)
        styles = []
        for attr in ("width", "height"):
            a = re.search(rf'\s{attr}="?(\d+)(px|%)?"?', tag)
            if a:
                styles.append(f"{attr}:{a.group(1)}{a.group(2) or 'px'}")
        if not styles or "style=" in tag:
            return tag
        return tag[:4] + f' style="{";".join(styles)}"' + tag[4:]

    fragment = IMG_TAG_RE.sub(img, fragment)
    return CHECKBOX_RE.sub(lambda m: "☑ " if "checked" in m.group(0) else "☐ ", fragment)


# --------------------------------------------------------------------------- tree

def build_tree_text(name: str, paths: list[str]) -> str:
    tree: dict = {}
    for p in paths:
        node = tree
        for part in p.split("/"):
            node = node.setdefault(part, {})
    lines = [f"{name}/"]

    def walk(node: dict, prefix: str) -> None:
        keys = sorted(node, key=lambda k: (not node[k], natural_key(k)))
        for i, k in enumerate(keys):
            last = i == len(keys) - 1
            lines.append(f"{prefix}{'└── ' if last else '├── '}{k}{'/' if node[k] else ''}")
            if node[k]:
                walk(node[k], prefix + ("    " if last else "│   "))

    walk(tree, "")
    return "\n".join(lines)


# --------------------------------------------------------------------------- output: repo/ + deps/

def copy_snapshot(snap: Snapshot, dest: Path) -> None:
    for f in snap.files:
        src = snap.repo / f.rel
        dst = dest / f.rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst, follow_symlinks=True)


def build_requirements(repo: Path) -> list[str]:
    """Build-Abhaengigkeiten aus pyproject.toml (Vorgabe nach PEP 518: setuptools)."""
    try:
        data = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    return list(data.get("build-system", {}).get("requires", ["setuptools>=40.8.0", "wheel"]))


def collect_deps(snap: Snapshot, deps_dir: Path, args: argparse.Namespace) -> list[str]:
    cfg = snap.cfg["deps"]
    notes: list[str] = []
    repo = snap.repo
    deps_dir.mkdir(parents=True, exist_ok=True)
    if not cfg.get("enabled", True) or args.no_deps:
        notes.append("Offline-Abhaengigkeiten wurden fuer diesen Snapshot nicht erzeugt.")
        return notes

    # Python
    if cfg.get("python", True):
        target = deps_dir / "python"
        python = args.python or sys.executable
        download = ["download", "--disable-pip-version-check", "-d", str(target)]
        sources: list[list[str]] = []
        if (repo / "requirements.txt").is_file():
            sources.append(["-r", str(repo / "requirements.txt")])
        elif (repo / "pyproject.toml").is_file() or (repo / "setup.py").is_file():
            # Build-Backend mitnehmen: pip baut das Projekt beim Installieren, auch das muss offline gehen
            sources.append([str(repo), *build_requirements(repo)])
        platforms = [None] + list(cfg.get("python_platforms") or [])
        for src in sources:
            for plat in platforms:
                cmd = [python, "-m", "pip", *download, *src]
                label = "aktuelle Plattform"
                if plat:
                    version = str(cfg.get("python_version") or "")
                    cmd = [python, str(HERE / "pip_for_platform.py"), plat, version, *download, *src,
                           "--platform", plat, "--only-binary=:all:"]
                    if version:
                        cmd += ["--python-version", version]
                    label = plat
                log(f"pip download ({label}) …")
                try:
                    run(cmd, cwd=repo, stdout=sys.stderr)
                    notes.append(f"Python-Pakete ({label}) in deps/python/")
                except (subprocess.CalledProcessError, FileNotFoundError) as e:
                    warn(f"pip download ({label}) fehlgeschlagen: {e}")
                    notes.append(f"FEHLER: Python-Pakete ({label}) konnten nicht geladen werden.")

    # npm
    if cfg.get("npm", True) and (repo / "package.json").is_file():
        lock = next((l for l in ("package-lock.json", "npm-shrinkwrap.json") if (repo / l).is_file()), None)
        npm = shutil.which("npm")
        if not lock:
            notes.append("package.json ohne package-lock.json – npm-Abhaengigkeiten nicht beigelegt.")
        elif not npm:
            warn("npm nicht gefunden – npm-Abhaengigkeiten nicht beigelegt.")
            notes.append("FEHLER: npm nicht verfuegbar, keine npm-Abhaengigkeiten beigelegt.")
        else:
            cache = deps_dir / "npm-cache"
            with tempfile.TemporaryDirectory() as tmp:
                shutil.copy2(repo / "package.json", tmp)
                shutil.copy2(repo / lock, tmp)
                # npm laedt Binaerpakete (esbuild, rollup, …) nur fuer die angegebene Plattform und
                # ueberspringt fehlende beim Offline-Installieren teils ohne Fehler: je Zielplattform ein Lauf
                for plat in [None, *(cfg.get("npm_platforms") or [])]:
                    label = plat or "aktuelle Plattform"
                    cmd = [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--cache", str(cache)]
                    if plat:
                        os_name, _, cpu = plat.partition("-")
                        cmd += [f"--os={os_name}", f"--cpu={cpu or 'x64'}"]
                    log(f"npm ci ({label}, Cache befuellen) …")
                    try:
                        run(cmd, cwd=Path(tmp), stdout=sys.stderr)
                        notes.append(f"npm-Pakete ({label}) in deps/npm-cache/ (Installation: npm ci --offline)")
                    except (subprocess.CalledProcessError, FileNotFoundError) as e:
                        warn(f"npm ci ({label}) fehlgeschlagen: {e}")
                        notes.append(f"FEHLER: npm-Pakete ({label}) konnten nicht geladen werden.")
                shutil.rmtree(cache / "_logs", ignore_errors=True)

    # Eigene Befehle
    for cmd in cfg.get("commands") or []:
        log(f"Eigener deps-Befehl: {cmd}")
        env = dict(os.environ, SNAPSHOT_DEPS_DIR=str(deps_dir.resolve()))
        try:
            subprocess.run(cmd, shell=True, cwd=repo, env=env, check=True, stdout=sys.stderr)
            notes.append(f"Eigener Befehl ausgefuehrt: {cmd}")
        except subprocess.CalledProcessError as e:
            warn(f"deps-Befehl fehlgeschlagen ({e.returncode}): {cmd}")
            notes.append(f"FEHLER: Befehl fehlgeschlagen: {cmd}")

    if not notes:
        notes.append("Keine bekannten Paketmanager-Dateien gefunden – keine Offline-Abhaengigkeiten noetig.")
    (deps_dir / "LIESMICH.txt").write_text(
        "Offline-Abhaengigkeiten fuer dieses Projekt\n"
        "===========================================\n\n"
        + "\n".join(f"- {n}" for n in notes)
        + "\n\nInstallation: install.sh (Linux/macOS) bzw. install.ps1 (Windows) im Paket-Hauptordner.\n",
        encoding="utf-8",
    )
    return notes


def write_installers(snap: Snapshot, pkg: Path) -> None:
    title = " ".join(snap.meta["title"].split())
    # Der Titel stammt aus der README und darf $, Backticks und Anfuehrungszeichen enthalten.
    # PowerShell behandelt auch typografische einfache Anfuehrungszeichen als String-Ende.
    literals = {
        "install.sh": "'" + title.replace("'", "'\\''") + "'",
        "install.ps1": "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", title) + "'",
    }
    for name, literal in literals.items():
        text = (ASSETS / name).read_text(encoding="utf-8")
        text = text.replace("__PROJECT_LITERAL__", literal).replace("__PROJECT__", title)
        out = pkg / name
        # Windows PowerShell 5.1 liest Skripte ohne BOM als ANSI und verstuemmelt Umlaute
        out.write_text(text, encoding="utf-8" if name.endswith(".sh") else "utf-8-sig",
                       newline="\n" if name.endswith(".sh") else "\r\n")
        if name.endswith(".sh"):
            out.chmod(0o755)


# --------------------------------------------------------------------------- START.html

def build_start_html(snap: Snapshot, docs: list[RepoFile], pandoc: Pandoc, pkg: Path, has_pdf: bool, deps_notes: list[str]) -> None:
    hcfg = snap.cfg["html"]
    text_paths = {f.rel for f in snap.files if f.is_text}

    def resolve(target: str, frag: str, attr: str) -> str:
        if attr == "href" and target in text_paths:
            return "#/" + urllib.parse.quote(target) + (f"#{frag}" if frag else "")
        return "repo/" + urllib.parse.quote(target) + (f"#{frag}" if frag else "")

    doc_entries = []
    for d in docs:
        title, _ = split_title(d.content)
        if pandoc.ok:
            try:
                frag = pandoc.md_to_html(d.content)
            except subprocess.CalledProcessError as e:
                warn(f"pandoc konnte {d.rel} nicht rendern: {e.stderr.decode(errors='replace')[:200]}")
                frag = f"<pre>{html.escape(d.content)}</pre>"
        else:
            frag = f"<pre>{html.escape(d.content)}</pre>"
        doc_entries.append({
            "p": d.rel,
            "t": title or d.rel.rsplit("/", 1)[-1],
            "h": rewrite_links(frag, d.rel, resolve),
        })

    # Quellcode hervorheben
    code_files = [f for f in snap.files if f.is_text and f.size <= hcfg["max_file_bytes"]]
    hl_targets = [f for f in code_files if f.size <= hcfg["highlight_max_bytes"] and f.lang]
    highlighted: dict[str, str] = {}
    if pandoc.ok and hl_targets:
        log(f"Syntax-Highlighting fuer {len(hl_targets)} Dateien …")
        res = pandoc.highlight_many([(f.lang, f.content) for f in hl_targets], "h")
        for f, h in zip(hl_targets, res):
            if h and "sourceCode" in h:
                highlighted[f.rel] = h

    files_payload = []
    for f in snap.files:
        e = {"p": f.rel, "s": f.size, "k": "doc" if f.is_doc else ("text" if f.is_text else "bin")}
        if f.is_text and f.size <= hcfg["max_file_bytes"]:
            e["r"] = f.content
            e["h"] = highlighted.get(f.rel) or plain_code_html(f.content)
            e["l"] = f.lang
        elif f.is_text:
            e["big"] = True
        files_payload.append(e)

    payload = {
        "meta": snap.meta,
        "docs": doc_entries,
        "files": files_payload,
        "tree": build_tree_text(snap.meta["name"], [f.rel for f in snap.files]),
        "pdf": has_pdf,
        "deps": deps_notes,
        "excluded": snap.excluded_secrets,
        "pandoc": pandoc.ok,
    }
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    data = data.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    tpl = (ASSETS / "start.html").read_text(encoding="utf-8")
    out = tpl.replace("__TITLE__", html.escape(snap.meta["title"])).replace("__SNAPSHOT_DATA__", data)
    (pkg / "START.html").write_text(out, encoding="utf-8")
    log(f"START.html geschrieben ({human_size(len(out.encode()))})")


# --------------------------------------------------------------------------- PDF

def build_pdf(snap: Snapshot, docs: list[RepoFile], pandoc: Pandoc, weasyprint: str, pkg: Path) -> bool:
    pcfg = snap.cfg["pdf"]
    meta = snap.meta
    doc_anchor = {d.rel: f"doc-{i}" for i, d in enumerate(docs)}
    text_paths = {f.rel for f in snap.files if f.is_text}
    appendix = [
        f for f in snap.files
        if f.is_text and not f.is_doc
        and path_matches(f.rel, pcfg["appendix_include"])
        and not path_matches(f.rel, pcfg["appendix_exclude"])
    ]
    file_anchor = {f.rel: f"file-{i}" for i, f in enumerate(appendix)}

    def resolve(target: str, frag: str, attr: str) -> str | None:
        if attr == "src":
            return urllib.parse.quote(target)
        if target in doc_anchor:
            return "#" + (f"d{doc_anchor[target][4:]}-{frag}" if frag else doc_anchor[target])
        if target in file_anchor:
            return "#" + file_anchor[target]
        if target in text_paths or (snap.repo / target).exists():
            return "repo/" + urllib.parse.quote(target)
        return None

    body: list[str] = []
    e = html.escape
    meta_rows = [
        ("Projekt", meta["name"]), ("Version", meta["version"]), ("Commit", meta["commit"]),
        ("Commit-Datum", meta["commit_date"]), ("Quelle", meta["source_url"]),
        ("Erstellt", meta["created"]), ("Dateien", str(len(snap.files))),
    ]
    body.append(
        '<section class="cover">'
        f'<div class="cover-kicker">Projekt-Snapshot &amp; Gesamtdokumentation</div>'
        f'<h1 class="cover-title">{e(meta["title"])}</h1>'
        + (f'<p class="cover-desc">{e(meta["description"])}</p>' if meta["description"] else "")
        + '<table class="cover-meta">'
        + "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in meta_rows if v)
        + "</table>"
        '<div class="cover-howto"><p>Dieses Dokument ist Teil eines Offline-Pakets. Neben diesem PDF enthaelt es '
        '<code>START.html</code> (interaktive Ansicht im Browser), den Ordner <code>repo/</code> '
        '(vollstaendiger Datei-Snapshot) sowie <code>install.sh</code>/<code>install.ps1</code> '
        'mit Offline-Abhaengigkeiten in <code>deps/</code>.</p></div>'
        "</section>"
    )
    body.append("__TOC__")

    # Teil 1
    body.append('<h1 class="part" id="part-docs">Teil 1: Dokumentation</h1>')
    if not docs:
        body.append("<p>Dieses Repository enthaelt keine Markdown-Dokumentation.</p>")
    for i, d in enumerate(docs):
        title, rest = split_title(d.content)
        title = title or d.rel.rsplit("/", 1)[-1]
        try:
            frag = pandoc.md_to_html(rest, ["--shift-heading-level-by=1", f"--id-prefix=d{i}-"])
        except subprocess.CalledProcessError:
            frag = f"<pre>{e(rest)}</pre>"
        frag = print_fixups(rewrite_links(frag, d.rel, resolve))
        body.append(
            f'<section class="chapter"><h2 id="{doc_anchor[d.rel]}">{e(title)}</h2>'
            f'<p class="src-path">Quelle: <code>{e(d.rel)}</code></p>{frag}</section>'
        )

    # Teil 2
    body.append('<h1 class="part" id="part-tree">Teil 2: Verzeichnisstruktur</h1>')
    body.append(
        f"<p>Vollstaendige Struktur des Snapshots im Ordner <code>repo/</code> "
        f"({len(snap.files)} Dateien, {human_size(sum(f.size for f in snap.files))}).</p>"
    )
    body.append(f'<pre class="tree">{e(build_tree_text(meta["name"], [f.rel for f in snap.files]))}</pre>')

    # Teil 3
    body.append('<h1 class="part" id="part-files">Teil 3: Quellcode- und Konfigurationsdateien</h1>')
    printable = [f for f in appendix if f.size <= pcfg["appendix_max_bytes"]]
    skipped = [f for f in appendix if f.size > pcfg["appendix_max_bytes"]]
    not_printed = [f for f in snap.files if not f.is_doc and f not in appendix]
    if printable:
        res = pandoc.highlight_many([(f.lang, f.content) for f in printable], "p")
        for f, h in zip(printable, res):
            code = h or plain_code_html(f.content)
            body.append(
                f'<section class="file"><h2 id="{file_anchor[f.rel]}">{e(f.rel)}</h2>'
                f'<p class="src-path">{human_size(f.size)} · {f.content.count(chr(10)) + 1} Zeilen</p>{code}</section>'
            )
    if skipped or not_printed:
        body.append('<section class="file"><h2 id="file-skipped">Nicht abgedruckte Dateien</h2>'
                    '<p>Folgende Dateien liegen im Ordner <code>repo/</code>, sind aber wegen Groesse, '
                    'Dateityp oder Konfiguration nicht im Anhang abgedruckt:</p><table class="skipped">'
                    "<tr><th>Datei</th><th>Groesse</th><th>Grund</th></tr>")
        for f in skipped:
            body.append(f"<tr><td><code>{e(f.rel)}</code></td><td>{human_size(f.size)}</td><td>zu gross</td></tr>")
        for f in not_printed:
            reason = "Binaerdatei" if not f.is_text else "ausgeschlossen (Konfiguration)"
            body.append(f"<tr><td><code>{e(f.rel)}</code></td><td>{human_size(f.size)}</td><td>{reason}</td></tr>")
        body.append("</table></section>")

    html_body = "\n".join(body)

    # Inhaltsverzeichnis aus h1-h3
    toc = ['<nav class="toc"><h1 class="toc-title">Inhaltsverzeichnis</h1><ul>']
    for m in re.finditer(r'<h([1-3])\b[^>]*?\sid="([^"]+)"[^>]*>(.*?)</h\1>', html_body, re.S):
        level, hid, text = int(m.group(1)), m.group(2), strip_tags(m.group(3))
        if not text:
            continue
        cls = f"toc-l{level}" + (" toc-file" if re.fullmatch(r"file-\d+", hid) else "")
        toc.append(f'<li class="{cls}"><a href="#{e(hid)}">{e(text)}</a></li>')
    toc.append("</ul></nav>")
    html_body = html_body.replace("__TOC__", "\n".join(toc), 1)

    doc_html = (
        '<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">'
        f"<title>{e(meta['title'])} – Gesamtdokumentation</title>"
        f'<meta name="author" content="{e(meta["name"])}">'
        f'<meta name="generator" content="{GENERATOR}">'
        f'<meta name="dcterms.created" content="{e(meta["created"])}">'
        f"</head><body>{html_body}</body></html>"
    )
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "book.html"
        src.write_text(doc_html, encoding="utf-8")
        base = (pkg / "repo").resolve().as_uri() + "/"
        cmd = [weasyprint, "-s", str(ASSETS / "pdf.css"), "-u", base, str(src), str(pkg / "Gesamtdokumentation.pdf")]
        log("Rendere Gesamtdokumentation.pdf …")
        res = subprocess.run(cmd, capture_output=True, text=True)
        noisy = [l for l in res.stderr.splitlines() if l.strip() and "Ignored" not in l]
        for l in noisy[:20]:
            log(f"weasyprint: {l}")
        if res.returncode != 0:
            warn("weasyprint ist fehlgeschlagen.")
            return False
    return True


# --------------------------------------------------------------------------- manifest + zip

def write_manifest(snap: Snapshot, pkg: Path, deps_notes: list[str], has_pdf: bool) -> None:
    lines = []
    for f in snap.files:
        digest = hashlib.sha256((pkg / "repo" / f.rel).read_bytes()).hexdigest()
        lines.append(f"{digest}  repo/{f.rel}")
    (pkg / "MANIFEST.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
    info = dict(snap.meta)
    info.update({
        "files": len(snap.files),
        "bytes": sum(f.size for f in snap.files),
        "pdf": has_pdf,
        "deps": deps_notes,
        "excluded_secret_like": snap.excluded_secrets,
    })
    (pkg / "snapshot.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def make_zip(pkg: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(pkg.rglob("*")):
            arc = f"{pkg.name}/{p.relative_to(pkg).as_posix()}"
            if p.is_dir():
                continue
            zi = zipfile.ZipInfo.from_file(p, arc)
            zi.compress_type = zipfile.ZIP_DEFLATED
            with p.open("rb") as fh:
                zf.writestr(zi, fh.read())
    log(f"ZIP geschrieben: {zip_path} ({human_size(zip_path.stat().st_size)})")


# --------------------------------------------------------------------------- main

def load_config(repo: Path, explicit: str | None) -> dict:
    cfg = DEFAULT_CONFIG
    path = Path(explicit) if explicit else repo / ".snapshot.toml"
    if path.is_file():
        with path.open("rb") as fh:
            user = tomllib.load(fh)
        cfg = deep_merge(DEFAULT_CONFIG, user)
        log(f"Konfiguration geladen: {path}")
    elif explicit:
        raise SystemExit(f"Konfigurationsdatei nicht gefunden: {explicit}")
    return cfg


def prepare_pkg(pkg: Path, force: bool) -> None:
    if pkg.exists():
        if not ((pkg / "snapshot.json").exists() or not any(pkg.iterdir()) or force):
            raise SystemExit(f"{pkg} existiert und ist kein Snapshot-Ordner – Abbruch (oder --force).")
        shutil.rmtree(pkg)
    pkg.mkdir(parents=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Offline-Snapshot eines Repositories erzeugen.")
    ap.add_argument("--repo", default=".", help="Pfad zum Repository (Default: .)")
    ap.add_argument("--out", default="dist", help="Zielverzeichnis (Default: dist)")
    ap.add_argument("--config", help="Konfigurationsdatei (Default: <repo>/.snapshot.toml)")
    ap.add_argument("--name", help="Paketname (Default: Repo-Name)")
    ap.add_argument("--title", help="Titel in HTML/PDF (Default: erstes H1 der README)")
    ap.add_argument("--version", help="Versionsbezeichnung (Default: Tag bzw. git describe)")
    ap.add_argument("--source-url", help="Link zur Quelle (Default: GitHub/Remote-URL ohne Zugangsdaten)")
    ap.add_argument("--pandoc", help="Pfad zu pandoc (oder Env PANDOC)")
    ap.add_argument("--weasyprint", help="Pfad zu weasyprint (oder Env WEASYPRINT)")
    ap.add_argument("--python", help="Python fuer 'pip download' (Default: dieses Python)")
    ap.add_argument("--no-pdf", action="store_true", help="kein PDF erzeugen")
    ap.add_argument("--no-deps", action="store_true", help="keine Offline-Abhaengigkeiten laden")
    ap.add_argument("--require-pdf", action="store_true", help="Fehler, wenn das PDF nicht erzeugt werden kann")
    ap.add_argument("--zip", action="store_true", help="zusaetzlich <name>-snapshot.zip erzeugen")
    ap.add_argument("--force", action="store_true", help="bestehenden Zielordner ueberschreiben")
    args = ap.parse_args(argv)

    repo = Path(args.repo).resolve()
    if not repo.is_dir():
        raise SystemExit(f"Repository nicht gefunden: {repo}")
    cfg = load_config(repo, args.config)

    log(f"Sammle Dateien aus {repo} …")
    snap = collect(repo, cfg)
    docs = order_docs(snap)
    snap.meta = gather_meta(repo, cfg, args, docs)
    log(f"{len(snap.files)} Dateien, {len(docs)} Dokumente – Paket '{snap.meta['name']}-snapshot'")

    out = Path(args.out).resolve()
    pkg = out / f"{snap.meta['name']}-snapshot"
    prepare_pkg(pkg, args.force)

    copy_snapshot(snap, pkg / "repo")
    deps_notes = collect_deps(snap, pkg / "deps", args)
    write_installers(snap, pkg)

    pandoc = Pandoc(find_exe(args.pandoc, "PANDOC", ["pandoc"]))
    if not pandoc.ok:
        warn("pandoc nicht gefunden – Markdown wird in START.html nur als Text angezeigt, kein PDF.")

    has_pdf = False
    want_pdf = cfg["pdf"].get("enabled", True) and not args.no_pdf
    if want_pdf:
        wp = find_exe(args.weasyprint, "WEASYPRINT", ["weasyprint"])
        if not pandoc.ok or not wp:
            msg = "PDF uebersprungen: " + ("pandoc" if not pandoc.ok else "weasyprint") + " fehlt."
            if args.require_pdf:
                raise SystemExit(msg)
            warn(msg)
        else:
            has_pdf = build_pdf(snap, docs, pandoc, wp, pkg)
            if not has_pdf and args.require_pdf:
                raise SystemExit("PDF konnte nicht erzeugt werden.")

    build_start_html(snap, docs, pandoc, pkg, has_pdf, deps_notes)
    write_manifest(snap, pkg, deps_notes, has_pdf)

    if args.zip:
        make_zip(pkg, out / f"{pkg.name}.zip")
    log(f"Fertig: {pkg}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"package-dir={pkg}\n")
            fh.write(f"package-name={pkg.name}\n")
            if args.zip:
                fh.write(f"zip-path={out / (pkg.name + '.zip')}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# Offline-Installation fuer: __PROJECT__
#
# Reihenfolge:
#   1. Bringt das Projekt ein eigenes repo\install.ps1 mit, wird dieses ausgefuehrt
#      (Umgebungsvariablen SNAPSHOT_ROOT und SNAPSHOT_DEPS_DIR zeigen auf das Paket bzw. deps\).
#   2. Sonst: Python-Pakete aus deps\python in repo\.venv, npm-Pakete aus deps\npm-cache.
#
# Aufruf:  powershell -ExecutionPolicy Bypass -File .\install.ps1
$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Join-Path $Root 'repo'
$Deps = Join-Path $Root 'deps'
$env:SNAPSHOT_ROOT = $Root
$env:SNAPSHOT_DEPS_DIR = $Deps

$Project = __PROJECT_LITERAL__
Write-Host "==> Offline-Installation: $Project"

$ownInstaller = Join-Path $Repo 'install.ps1'
if (Test-Path $ownInstaller) {
    Write-Host "==> Projekteigenes install.ps1 gefunden, fuehre es in repo\ aus"
    Push-Location $Repo
    try { & $ownInstaller @args } finally { Pop-Location }
    exit $LASTEXITCODE
}

$didSomething = $false

$pyDeps = Join-Path $Deps 'python'
if ((Test-Path $pyDeps) -and (Get-ChildItem $pyDeps | Select-Object -First 1)) {
    $py = if ($env:PYTHON) { $env:PYTHON } elseif (Get-Command py -ErrorAction SilentlyContinue) { 'py' } else { 'python' }
    Write-Host "==> Erzeuge virtuelle Umgebung repo\.venv"
    & $py -m venv (Join-Path $Repo '.venv')
    if ($LASTEXITCODE -ne 0) { throw "venv konnte nicht erzeugt werden ($py)" }
    $pip = Join-Path $Repo '.venv\Scripts\pip.exe'
    $req = Join-Path $Repo 'requirements.txt'
    if (Test-Path $req) {
        & $pip install --no-index --find-links $pyDeps -r $req
    } else {
        & $pip install --no-index --find-links $pyDeps $Repo
    }
    if ($LASTEXITCODE -ne 0) {
        throw "pip install fehlgeschlagen. Fehlen Windows-Pakete? deps\LIESMICH.txt pruefen (python_platforms)."
    }
    Write-Host "    Aktivieren mit: $Repo\.venv\Scripts\Activate.ps1"
    $didSomething = $true
}

$npmCache = Join-Path $Deps 'npm-cache'
if (Test-Path $npmCache) {
    Write-Host "==> Installiere npm-Pakete offline"
    Push-Location $Repo
    try {
        npm ci --offline --no-audit --no-fund --cache $npmCache
        if ($LASTEXITCODE -ne 0) { throw "npm ci fehlgeschlagen" }
    } finally { Pop-Location }
    $didSomething = $true
}

if (-not $didSomething) {
    Write-Host "Keine Offline-Abhaengigkeiten vorhanden. Siehe deps\LIESMICH.txt und README in repo\."
}
Write-Host "==> Fertig. Projektdateien: $Repo"

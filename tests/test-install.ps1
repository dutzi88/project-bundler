# Testet install.ps1 der Fixture-Snapshots unter Windows PowerShell 5.1, ohne erreichbaren Paketindex.
# Aufruf: powershell -File tests\test-install.ps1 -Zips <ordner mit *-snapshot.zip>
# Datei bewusst nur ASCII: Umlaute entstehen ueber [char].
param([Parameter(Mandatory)][string]$Zips)
$ErrorActionPreference = 'Stop'
$failures = @()

function Check([string]$What, [bool]$Ok) {
    if ($Ok) { Write-Host "  ok      $What" } else { Write-Host "  FEHLER  $What"; $script:failures += $What }
}

# Leerzeichen und Umlaut im Pfad, wie in echten Benutzerordnern
$work = Join-Path ([IO.Path]::GetTempPath()) ("Snapshot Pr" + [char]0xFC + "fung " + [Guid]::NewGuid().ToString('N').Substring(0, 6))
New-Item -ItemType Directory $work | Out-Null

function Expand-Package([string]$Name, [string]$Target) {
    $dest = Join-Path $work $Target
    Expand-Archive -LiteralPath (Join-Path $Zips "$Name-snapshot.zip") -DestinationPath $dest
    Join-Path $dest "$Name-snapshot"
}

# Fuehrt install.ps1 genau wie dokumentiert aus, liefert Exitcode und Ausgabe
function Invoke-Installer([string]$Package, [string]$Arguments = '') {
    $log = Join-Path $work 'install.log'
    Push-Location -LiteralPath $Package
    try {
        cmd /c "powershell -ExecutionPolicy Bypass -File .\install.ps1 $Arguments > `"$log`" 2>&1"
        $code = $LASTEXITCODE
    } finally { Pop-Location }
    $text = [IO.File]::ReadAllText($log, [Console]::OutputEncoding)
    Write-Host $text
    [pscustomobject]@{ Code = $code; Text = $text }
}

function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { & $Exe @Arguments | Out-Host; return $LASTEXITCODE } finally { $ErrorActionPreference = $old }
}

Write-Host "PowerShell $($PSVersionTable.PSVersion)"
Check 'laeuft unter Windows PowerShell 5.1' ($PSVersionTable.PSVersion.Major -eq 5)

# --- Offline erzwingen und nachweisen, dass Index und Registry wirklich unerreichbar sind
$dead = 'http://127.0.0.1:9/'
$env:PIP_INDEX_URL = $dead + 'simple'; $env:PIP_RETRIES = '0'; $env:PIP_CONFIG_FILE = 'nul'
$env:NPM_CONFIG_REGISTRY = $dead; $env:NPM_CONFIG_FETCH_RETRIES = '0'
$env:HTTP_PROXY = $dead; $env:HTTPS_PROXY = $dead
$python = if ($env:PYTHON) { $env:PYTHON } else { 'python' }
Check 'Kontrolle: pip erreicht keinen Index' ((Invoke-Native $python @('-m', 'pip', 'download', '--no-cache-dir', '-d', (Join-Path $work 'pip'), 'six')) -ne 0)
Check 'Kontrolle: npm erreicht keine Registry' ((Invoke-Native 'npm.cmd' @('view', 'is-odd', 'version', '--cache', (Join-Path $work 'npm'))) -ne 0)

Write-Host "`n=== Python mit requirements.txt"
$pkg = Expand-Package 'python' 'a'
$r = Invoke-Installer $pkg
Check 'Exitcode 0' ($r.Code -eq 0)
Check 'Titel mit Umlaut und Sonderzeichen unveraendert' ($r.Text.Contains("Pr$([char]0xFC)fprojekt") -and $r.Text.Contains('`$HOME`') -and $r.Text.Contains("Apostroph's"))
$venvPython = Join-Path $pkg 'repo\.venv\Scripts\python.exe'
Check '.venv vorhanden' (Test-Path -LiteralPath $venvPython)
if (Test-Path -LiteralPath $venvPython) {
    $code = "import sys, click, colorama, markupsafe._speedups as s; print(s.__file__); sys.exit(not (s.__file__.endswith('win_amd64.pyd') and '.venv' in s.__file__))"
    Check 'Binaerpaket und Windows-Abhaengigkeit importierbar' ((Invoke-Native $venvPython @('-c', $code)) -eq 0)
}

Write-Host "`n=== Python mit pyproject.toml"
$pkg = Expand-Package 'pyproject' 'b'
$r = Invoke-Installer $pkg
Check 'Exitcode 0' ($r.Code -eq 0)
$venvPython = Join-Path $pkg 'repo\.venv\Scripts\python.exe'
if (Test-Path -LiteralPath $venvPython) {
    Check 'Projektpaket importierbar' ((Invoke-Native $venvPython @('-c', "import sys, demo_paket; sys.exit(demo_paket.ERGEBNIS != '&lt;ok&gt;')")) -eq 0)
} else { Check 'Projektpaket importierbar' $false }

Write-Host "`n=== npm"
$pkg = Expand-Package 'npm' 'c'
$r = Invoke-Installer $pkg
Check 'Exitcode 0' ($r.Code -eq 0)
Push-Location -LiteralPath (Join-Path $pkg 'repo')
$code = "const p = require.resolve('is-number'); console.log(p); process.exit(p.startsWith(process.cwd()) && require('is-number')(5) ? 0 : 1)"
Check 'Paket per require ladbar' ((Invoke-Native 'node' @('-e', $code)) -eq 0)
Check 'Windows-Binaerpakete (esbuild, rollup) lauffaehig' ((Invoke-Native 'node' @('pruefe-binaerpakete.js')) -eq 0)
Pop-Location

Write-Host "`n=== Projekteigenes install.ps1"
$pkg = Expand-Package 'eigener-installer' 'd'
$r = Invoke-Installer $pkg
Check 'Exitcode 0' ($r.Code -eq 0)
$marker = Join-Path $pkg 'aufruf.txt'
$expected = "$pkg\repo|$pkg|$pkg\deps"
$actual = if (Test-Path -LiteralPath $marker) { (Get-Content -LiteralPath $marker -Encoding UTF8 -Raw).Trim() } else { '' }
Write-Host "  erwartet $expected`n  erhalten $actual"
Check 'laeuft in repo\ mit SNAPSHOT_ROOT und SNAPSHOT_DEPS_DIR' ($actual -eq $expected)
$r = Invoke-Installer $pkg '-Code 7'
Check 'Argumente und Exitcode werden durchgereicht' ($r.Code -eq 7)

Write-Host "`n=== Fehlerfall: Windows-Wheel fehlt"
$pkg = Expand-Package 'python' 'e'
$wheels = @(Get-ChildItem -LiteralPath (Join-Path $pkg 'deps\python') -Filter 'markupsafe*win_amd64.whl')
Check 'Wheel war beigelegt' ($wheels.Count -eq 1)
$wheels | ForEach-Object { Remove-Item -LiteralPath $_.FullName }
$r = Invoke-Installer $pkg
Check 'Exitcode ungleich 0' ($r.Code -ne 0)
Check 'Meldung nennt python_platforms' (($r.Text -replace '\s', '').Contains('python_platforms'))

Write-Host "`n=== Fehlerfall: npm-Cache leer"
$pkg = Expand-Package 'npm' 'f'
Remove-Item -Recurse -Force -LiteralPath (Join-Path $pkg 'deps\npm-cache\_cacache')
$r = Invoke-Installer $pkg
Check 'Exitcode ungleich 0' ($r.Code -ne 0)

if ($failures.Count) {
    Write-Host "`n$($failures.Count) Pruefung(en) fehlgeschlagen:"; $failures | ForEach-Object { Write-Host " - $_" }
    exit 1
}
Write-Host "`nAlle Pruefungen bestanden."

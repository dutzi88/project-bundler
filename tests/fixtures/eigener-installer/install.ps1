param([int]$Code = 0)
"$((Get-Location).Path)|$env:SNAPSHOT_ROOT|$env:SNAPSHOT_DEPS_DIR" | Set-Content -Encoding UTF8 (Join-Path $env:SNAPSHOT_ROOT 'aufruf.txt')
exit $Code

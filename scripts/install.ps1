param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
if (!(Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    & $Python -m venv .venv
    if ($LASTEXITCODE) { throw 'Pembuatan Python venv gagal' }
}
& '.venv/Scripts/python.exe' -m pip install -r apps/api/requirements.txt
if ($LASTEXITCODE) { throw 'Install dependency Python gagal' }
& npm.cmd ci --prefix apps/web
if ($LASTEXITCODE) { throw 'Install dependency frontend gagal' }
& node.exe apps/web/build.mjs
if ($LASTEXITCODE) { throw 'Build frontend gagal' }
if (!(Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
Write-Host 'Dependency siap. Siapkan PostgreSQL dan .env; lalu jalankan start-local.cmd.'

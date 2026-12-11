param([string]$PgBin)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (!$PgBin) { throw 'Tentukan -PgBin direktori bin PostgreSQL 16 yang sudah terpasang.' }
$pgData = Join-Path $projectRoot 'outputs/postgres'
if (!(Test-Path -LiteralPath (Join-Path $PgBin 'initdb.exe'))) { throw 'initdb.exe tidak ditemukan.' }
if (Test-Path -LiteralPath (Join-Path $pgData 'PG_VERSION')) { throw 'Cluster project sudah ada. Tidak diinisialisasi ulang.' }
New-Item -ItemType Directory -Force -Path $pgData | Out-Null
& (Join-Path $PgBin 'initdb.exe') -D $pgData -U mtmonitor --encoding=UTF8 --locale=C --auth=trust
if ($LASTEXITCODE) { throw 'initdb gagal' }
Add-Content -LiteralPath (Join-Path $pgData 'postgresql.conf') -Value "`nport = 5434`nlisten_addresses = '127.0.0.1'`n"
& (Join-Path $PgBin 'pg_ctl.exe') -D $pgData -l (Join-Path $projectRoot 'outputs/postgres.log') -w start
if ($LASTEXITCODE) { throw 'PostgreSQL gagal start; periksa port 5434.' }
& (Join-Path $PgBin 'createdb.exe') -h 127.0.0.1 -p 5434 -U mtmonitor mtmonitor
if ($LASTEXITCODE) { throw 'createdb gagal' }
& (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p 5434 -U mtmonitor -d mtmonitor -c 'CREATE EXTENSION IF NOT EXISTS postgis;'
if ($LASTEXITCODE) { Write-Warning 'PostGIS belum tersedia; geometri aplikasi menggunakan validasi Python. Instal extension sebelum UAT produksi.' }
Write-Host 'Cluster MT Monitoring terpisah siap di 127.0.0.1:5434.'

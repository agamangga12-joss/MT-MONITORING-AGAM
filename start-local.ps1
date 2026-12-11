$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
& "$PSScriptRoot\.venv\Scripts\python.exe" "$PSScriptRoot\scripts\runtime.py" start
if ($LASTEXITCODE) { throw 'Startup gagal. Lihat pesan dan outputs/runtime.' }

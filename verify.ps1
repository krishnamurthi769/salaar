# One real call per Sarvam capability. No make required on Windows.
# Usage: .\verify.ps1
#        .\verify.ps1 -only chat tts
param([switch]$Json, [string[]]$only)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$python = if (Test-Path ".\.venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } else { "python" }

$args = @("manage.py", "verify_sarvam")
if ($Json) { $args += "--json" }
if ($only) { $args += @("--only") + $only }

& $python @args
exit $LASTEXITCODE

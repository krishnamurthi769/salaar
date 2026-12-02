#Requires -Version 5.1
<#
    SALAAR - run everything, one command.

    This is the one you use every day. It applies migrations, runs the gate, then
    starts BOTH services: the interface in the background and the API in the
    foreground. Press Ctrl+C to stop.

        .\run.ps1

    First time on a machine? Run .\start.ps1 once instead - it creates the virtual
    environment and the .env. After that, this is all you need.

    If you re-extract the zip, extract it OVER this folder (do not make a new one) so
    .venv and .env survive. Then this command still just works.
#>
[CmdletBinding()]
param(
    [int]$ApiPort = 8000,
    [int]$WebPort = 3000,
    [switch]$NoWeb
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Say  ($m) { Write-Host "  $m"      -ForegroundColor DarkGray }
function Ok   ($m) { Write-Host "  [ok] $m" -ForegroundColor Green }
function Warn ($m) { Write-Host "  [!!] $m" -ForegroundColor Yellow }

Write-Host "`nSALAAR`n" -ForegroundColor Cyan

# ---------------------------------------------------------------- the venv
$activate = Join-Path $root ".venv\Scripts\Activate.ps1"
if (Test-Path $activate) {
    & $activate
    Ok "environment ready"
} elseif ($env:VIRTUAL_ENV) {
    # An environment is already active - it may be from another folder. That works, but
    # a local one is tidier, so say so without blocking.
    Ok "using the environment already active: $env:VIRTUAL_ENV"
    Warn "this project has no .venv of its own - run .\start.bat once to create one"
} else {
    Warn "No virtual environment here yet."
    Write-Host ""
    Write-Host "  Run this once first:  .\start.bat" -ForegroundColor Yellow
    Write-Host "  (it creates .venv and installs the dependencies)"
    Write-Host ""
    exit 1
}

if (-not (Test-Path (Join-Path $root ".env"))) {
    Warn "No .env found. Run .\start.ps1 once to create one."
    exit 1
}

# ---------------------------------------------------------------- database + gate
python manage.py migrate --settings=config.settings.dev | Out-Null
if ($LASTEXITCODE -ne 0) { Warn "migrations failed"; exit 1 }
Ok "database ready"

python manage.py preflight --settings=config.settings.dev
if ($LASTEXITCODE -ne 0) { Warn "preflight failed - fix the checks above"; exit 1 }

# ---------------------------------------------------------------- the interface
$web = $null
if (-not $NoWeb) {
    # UI-SERVE-01: never a stale or half-updated page (see scripts/serve_web.py)
    $web = Start-Process -FilePath "python" `
        -ArgumentList (Join-Path $root "scripts\serve_web.py"), "$WebPort" `
        -WorkingDirectory (Join-Path $root "frontend") `
        -PassThru -WindowStyle Hidden
    Ok "interface starting on http://localhost:$WebPort"
}

# ---------------------------------------------------------------- the API
Write-Host ""
Write-Host "  interface  http://localhost:$WebPort" -ForegroundColor Cyan
Write-Host "  API        http://localhost:$ApiPort/v1/health" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Press Ctrl+C to stop." -ForegroundColor DarkGray
Write-Host ""

try {
    python manage.py runserver $ApiPort --settings=config.settings.dev
}
finally {
    if ($web -and -not $web.HasExited) {
        Stop-Process -Id $web.Id -Force -ErrorAction SilentlyContinue
        Write-Host "`n  interface stopped" -ForegroundColor DarkGray
    }
}

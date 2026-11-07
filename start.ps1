#Requires -Version 5.1
<#
    SALAAR — start the API.

    One command, every time. It creates the virtual environment if it is missing,
    installs dependencies, writes a working .env on first run, applies migrations,
    runs the deployment gate, and serves the API.

    Run it from anywhere:

        .\start.ps1

    Then in a SECOND terminal:

        .\web.ps1

    Safe to re-run. It never overwrites an .env you have already edited.
#>
[CmdletBinding()]
param(
    [switch]$SkipInstall,
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Say  ($m) { Write-Host "  $m"          -ForegroundColor DarkGray }
function Ok   ($m) { Write-Host "  [ok] $m"     -ForegroundColor Green }
function Warn ($m) { Write-Host "  [!!] $m"     -ForegroundColor Yellow }
function Head ($m) { Write-Host "`n$m"          -ForegroundColor Cyan }

Head "SALAAR - starting up"

# ---------------------------------------------------------------- 1. Python
$python = $null
foreach ($candidate in @("py", "python", "python3")) {
    try {
        $version = & $candidate --version 2>&1
        if ($LASTEXITCODE -eq 0 -or $version -match "Python") { $python = $candidate; break }
    } catch { }
}
if (-not $python) {
    Warn "Python was not found. Install Python 3.12 from python.org, then run this again."
    exit 1
}
Ok "python: $(& $python --version 2>&1)"

# ---------------------------------------------------------------- 2. venv
$venv      = Join-Path $root ".venv"
$activate  = Join-Path $venv "Scripts\Activate.ps1"
if (-not (Test-Path $activate)) {
    Say "creating a virtual environment (one time, about a minute)"
    & $python -m venv $venv
    Ok "virtual environment created at .venv"
} else {
    Ok "virtual environment found"
}
& $activate

# ---------------------------------------------------------------- 3. deps
if (-not $SkipInstall) {
    Say "installing dependencies (skip next time with -SkipInstall)"
    # PIP_USER=0 because a machine with it set globally refuses a --user install
    # inside a virtual environment, and the failure reads like a broken script.
    $env:PIP_USER = "0"
    python -m pip install --upgrade pip --quiet
    python -m pip install -r requirements/dev.txt --quiet
    if ($LASTEXITCODE -ne 0) { Warn "dependency install failed - see the errors above"; exit 1 }
    Ok "dependencies installed"
} else {
    Say "skipping dependency install (-SkipInstall)"
}

# ---------------------------------------------------------------- 4. .env
$envFile = Join-Path $root ".env"
if (-not (Test-Path $envFile)) {
    # The template's signing key is a public placeholder, so each install gets its own.
    # Generated first, so a failure here can't leave a placeholder .env behind.
    $signingKey = python -c "import secrets; print(secrets.token_urlsafe(64))"
    if ($LASTEXITCODE -ne 0 -or -not $signingKey) {
        Warn "could not generate a signing key - run this script again"
        exit 1
    }
    Copy-Item ".env.example" ".env"
    # Leave DATABASE_URL commented out so a first run needs no PostgreSQL.
    (Get-Content ".env") -replace '^\s*#?\s*DATABASE_URL\s*=.*$',
        '# DATABASE_URL=postgres://salaar:salaar@localhost:5432/salaar' | Set-Content ".env"
    (Get-Content ".env") -replace '^\s*DJANGO_SECRET_KEY\s*=.*$',
        "DJANGO_SECRET_KEY=$signingKey" | Set-Content ".env"
    Ok ".env created with a unique signing key - running on SQLite"
    Warn "to get real answers, add your model key to .env (see the note below)"
} else {
    Ok ".env already exists - leaving it untouched"
}

# ---------------------------------------------------------------- 5. database
Say "applying migrations"
python manage.py migrate --settings=config.settings.dev
if ($LASTEXITCODE -ne 0) { Warn "migrations failed - see the errors above"; exit 1 }
Ok "database ready"

# ---------------------------------------------------------------- 6. the gate
Say "preflight"
python manage.py preflight --settings=config.settings.dev
if ($LASTEXITCODE -ne 0) {
    Warn "preflight failed - fix the checks above before serving traffic"
    exit 1
}

# ---------------------------------------------------------------- 7. serve
Head "API   http://localhost:$Port"
Write-Host "web   http://localhost:3000   - run .\web.ps1 in a second terminal" -ForegroundColor Cyan
Write-Host ""
python manage.py runserver $Port --settings=config.settings.dev

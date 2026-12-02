#Requires -Version 5.1
<#
    SALAAR - start the interface.

    A second terminal, alongside start.ps1. The interface is a static app, so it needs
    no virtual environment - any Python will serve it.

        .\web.ps1
#>
[CmdletBinding()]
param([int]$Port = 3000)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location (Join-Path $root "frontend")

Write-Host ""
Write-Host "web   http://localhost:$Port" -ForegroundColor Cyan
Write-Host "      sign in or create an account, then try the Wall tab" -ForegroundColor DarkGray
Write-Host ""
# UI-SERVE-01: never a stale or half-updated page (see scripts/serve_web.py)
python (Join-Path $root "scripts\serve_web.py") $Port

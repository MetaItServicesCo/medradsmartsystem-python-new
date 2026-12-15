<#
Build the MedRad desktop agent into one Windows .exe. Run on Windows from desktop-agent\:

    .\build-agent.ps1 -ServerUrl "https://your-medrad-site"

The app needs no server address built in: MedRad shows its address beside the
pairing code, and the one-click link carries it. -ServerUrl only pre-fills it.

Output: dist\MedRad Agent.exe, copied to ..\frontend\public\downloads\MedRad-Agent.exe
(served by MedRad at /downloads/MedRad-Agent.exe). -NoPublish skips the copy.
#>
param(
    [string]$ServerUrl = "",
    [switch]$NoPublish,
    [string]$Python = ".\.venv\Scripts\python.exe"
)
$ErrorActionPreference = "Stop"

if (-not (Test-Path $Python)) {
    Write-Host "Creating .venv..."
    py -3.12 -m venv .venv
}

$buildPy = "medrad_agent\_build.py"
try {
    $baked = if ($ServerUrl) { $ServerUrl.TrimEnd('/') } else { "" }
    Set-Content -Path $buildPy -Value ("# Written by build-agent.ps1 - do not commit.`r`nDEFAULT_SERVER_URL = `"$baked`"`r`n") -Encoding ascii -NoNewline
    if ($baked) { Write-Host "MedRad address pre-filled: $baked" }

    & $Python -m pip install --quiet --upgrade pip pyinstaller
    & $Python -m pip install --quiet -r requirements.txt
    & $Python -m PyInstaller --noconfirm --clean medrad-agent.spec

    $exe = "dist\MedRad Agent.exe"
    if (-not (Test-Path $exe)) { throw "Build finished but '$exe' is missing - check the output above." }
    Write-Host "Built: $exe" -ForegroundColor Green
    if (-not $NoPublish) {
        # MedRad serves it at /downloads/MedRad-Agent.exe once the frontend is rebuilt.
        $published = "..\frontend\public\downloads\MedRad-Agent.exe"
        New-Item -ItemType Directory -Force -Path (Split-Path $published) | Out-Null
        Copy-Item $exe $published -Force
        Write-Host "Published: frontend\public\downloads\MedRad-Agent.exe (commit it, then rebuild the frontend)" -ForegroundColor Green
    }
}
finally {
    if (Test-Path $buildPy) { Remove-Item $buildPy -Force }
}

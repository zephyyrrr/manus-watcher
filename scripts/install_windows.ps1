param(
    [string]$ProjectRoot = "C:\Users\jlear\dev\manus-watcher"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $ProjectRoot)) {
    throw "Project root not found: $ProjectRoot"
}

Set-Location $ProjectRoot

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    throw "Python launcher 'py' was not found. Install Python 3.11+ first."
}

if (-not (Test-Path ".venv")) {
    py -3.11 -m venv .venv
}

& "$ProjectRoot\.venv\Scripts\python.exe" -m pip install --upgrade pip
& "$ProjectRoot\.venv\Scripts\python.exe" -m pip install -e .

if (-not (Get-Module -ListAvailable -Name BurntToast)) {
    Install-Module BurntToast -Scope CurrentUser -Force
}

if (-not (Test-Path ".env")) {
    Copy-Item "$ProjectRoot\.env.example" "$ProjectRoot\.env"
}

if (-not (Test-Path "config\manus-watcher.toml")) {
    New-Item -ItemType Directory -Force -Path "config" | Out-Null
    Copy-Item "$ProjectRoot\config.example.toml" "$ProjectRoot\config\manus-watcher.toml"
}

Write-Host "Installation complete. Edit .env and config\manus-watcher.toml before validation." -ForegroundColor Green

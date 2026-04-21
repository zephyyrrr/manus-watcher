param(
    [string]$ProjectRoot = "C:\Users\jlear\dev\manus-watcher",
    [string]$ConfigPath = "C:\Users\jlear\dev\manus-watcher\config\manus-watcher.toml",
    [string]$EnvPath = "C:\Users\jlear\dev\manus-watcher\.env"
)

$ErrorActionPreference = "Stop"
Set-Location $ProjectRoot

& "$ProjectRoot\.venv\Scripts\python.exe" -m manus_watcher.cli --config "$ConfigPath" --env-file "$EnvPath" run

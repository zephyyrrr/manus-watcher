param(
    [string]$ProjectRoot = "C:\Users\jlear\dev\manus-watcher",
    [string]$TaskName = "manus-watcher"
)

$ErrorActionPreference = "Stop"

$pythonPath = "$ProjectRoot\.venv\Scripts\python.exe"
$scriptPath = "$ProjectRoot\src\manus_watcher\cli.py"
$configPath = "$ProjectRoot\config\manus-watcher.toml"
$envPath = "$ProjectRoot\.env"
$workingDir = $ProjectRoot

$action = New-ScheduledTaskAction `
    -Execute $pythonPath `
    -Argument "-m manus_watcher.cli --config \"$configPath\" --env-file \"$envPath\" run" `
    -WorkingDirectory $workingDir

$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Description "Local watcher for Manus task and GitHub branch events" -Force

Write-Host "Scheduled task '$TaskName' registered." -ForegroundColor Green

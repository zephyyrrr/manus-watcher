param(
    [string]$ProjectRoot = "C:\Users\jlear\dev\manus-watcher",
    [string]$TaskName = "manus-watcher"
)

$ErrorActionPreference = "Stop"

$runScriptPath = Join-Path $ProjectRoot "scripts\run_windows.ps1"
$configPath = Join-Path $ProjectRoot "config\manus-watcher.toml"
$envPath = Join-Path $ProjectRoot ".env"
$workingDir = $ProjectRoot
$powershellPath = "powershell.exe"

if (-not (Test-Path $ProjectRoot)) {
    throw "Project root not found: $ProjectRoot"
}

if (-not (Test-Path $runScriptPath)) {
    throw "Run script not found: $runScriptPath"
}

$actionArgs = @(
    "-NoProfile"
    "-ExecutionPolicy", "Bypass"
    "-File", ('"{0}"' -f $runScriptPath)
    "-ProjectRoot", ('"{0}"' -f $ProjectRoot)
    "-ConfigPath", ('"{0}"' -f $configPath)
    "-EnvPath", ('"{0}"' -f $envPath)
) -join ' '

$action = New-ScheduledTaskAction -Execute $powershellPath -Argument $actionArgs -WorkingDirectory $workingDir
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Local watcher for Manus task and GitHub branch events" `
    -Force

Write-Host "Scheduled task '$TaskName' registered." -ForegroundColor Green

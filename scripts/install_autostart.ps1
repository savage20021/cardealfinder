<#
    Registers Car Deal Finder to start automatically when you log in.

    Behaviour this gives you:
      * PC on and logged in  -> the app is running and scanning on schedule
      * PC shut down/asleep  -> nothing runs (the process dies with Windows)
      * PC back on           -> starts again automatically at log on

    It runs under YOUR user account, needs no admin rights, and uses
    pythonw.exe so there's no console window. Logs go to
    data\cardealfinder.log.

    Install:    powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
    Remove:     powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1 -Uninstall
#>

param(
    [switch]$Uninstall,
    [string]$TaskName = "CarDealFinder"
)

$ErrorActionPreference = "Stop"

$projectDir = Split-Path -Parent $PSScriptRoot

if ($Uninstall) {
    try {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Output "Removed scheduled task '$TaskName'."
        Write-Output "The app will no longer start automatically."
    } catch {
        Write-Output "No scheduled task named '$TaskName' was found."
    }
    return
}

$pythonw = Join-Path $projectDir ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) {
    throw "Could not find $pythonw. Create the venv first: python -m venv .venv"
}

$runPy = Join-Path $projectDir "run.py"
if (-not (Test-Path $runPy)) { throw "Could not find $runPy" }

$action = New-ScheduledTaskAction -Execute $pythonw `
    -Argument "run.py" -WorkingDirectory $projectDir

$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME

# StartWhenAvailable catches a missed logon; the battery flags stop Windows
# from killing a long-running task on a laptop; no execution time limit so
# it keeps running all day.
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 5) `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName `
    -Action $action -Trigger $trigger -Settings $settings `
    -Description "Car Deal Finder - scans Australian car sites on a schedule." `
    -Force | Out-Null

Write-Output "Registered scheduled task '$TaskName'."
Write-Output "  Runs:      $pythonw run.py"
Write-Output "  Where:     $projectDir"
Write-Output "  Trigger:   at log on for $env:USERNAME"
Write-Output "  Logs:      $(Join-Path $projectDir 'data\cardealfinder.log')"
Write-Output ""
Write-Output "Start it now with:  Start-ScheduledTask -TaskName $TaskName"

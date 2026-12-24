<#
.SYNOPSIS
    Register a daily Windows Task Scheduler job that runs pull-backups.ps1.

.DESCRIPTION
    Runs every day at -At, and also at logon, so a missed day (computer off) is caught up.
    "Run only when the user is logged on" is used, so the warning notification can be shown.

.EXAMPLE
    .\install-backup-task.ps1 -Server deploy@203.0.113.10 -AgeKey "$HOME\.age\polish-exam-backup.txt"
#>
param(
    [Parameter(Mandatory = $true)] [string] $Server,
    [string] $AgeKey = "",
    [string] $At = "10:00",
    [string] $TaskName = "PolishExamTrainer-Backups"
)

$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "pull-backups.ps1"
$arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -Server $Server"
if ($AgeKey) { $arguments += " -AgeKey `"$AgeKey`"" }

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arguments
$triggers = @(
    (New-ScheduledTaskTrigger -Daily -At $At),
    (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME)
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers `
    -Settings $settings -Principal $principal -Force | Out-Null
Write-Output "Task '$TaskName' registered: daily at $At and at logon."
Write-Output "Run it now to test:  Start-ScheduledTask -TaskName $TaskName"
Write-Output "Log:                 $env:USERPROFILE\PolishExamBackups\pull.log"

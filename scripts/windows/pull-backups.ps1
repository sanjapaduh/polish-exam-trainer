<#
.SYNOPSIS
    Download new encrypted database backups from the server to this Windows computer.

.DESCRIPTION
    Run daily by Windows Task Scheduler (see install-backup-task.ps1 and docs/deploy.md).
    1. Lists *.dump.age files and deletion marks (deletions-*.jsonl.age) on the server over SSH
       and downloads the ones not here yet.
    2. If an age key is given, checks that each new file decrypts (the content is discarded).
    3. Tells the server the time of the newest copy that is safely here
       (backups/OFFSITE_PULLED_AT): the bot uses it to allow presale and to warn admins.
    4. Deletes local copies older than KeepDays.
    5. Shows a Windows notification if the newest copy here is older than StaleDays.
    Works without the server too: if the server is gone, step 5 still warns you.

.EXAMPLE
    .\pull-backups.ps1 -Server deploy@203.0.113.10 -AgeKey "$HOME\.age\polish-exam-backup.txt"
#>
param(
    [Parameter(Mandatory = $true)] [string] $Server,
    [string] $RemoteDir = "polish-exam-trainer/backups",
    [string] $LocalDir = (Join-Path $env:USERPROFILE "PolishExamBackups"),
    [string] $SshKey = (Join-Path $env:USERPROFILE ".ssh\id_ed25519"),
    [string] $AgeKey = "",
    [int] $KeepDays = 14,
    [int] $StaleDays = 3,
    [switch] $CheckOnly,
    # Do not show the notification (for testing); the warning still goes to the log.
    [switch] $Quiet
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $LocalDir | Out-Null
$logFile = Join-Path $LocalDir "pull.log"

function Write-Log([string] $message) {
    $line = "{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $message
    Add-Content -Path $logFile -Value $line -Encoding utf8
    Write-Output $line
}

function Get-BackupTime([string] $name) {
    # bot-20261224-031500.dump.age -> 2026-12-24 03:15:00 UTC
    if ($name -match '^bot-(\d{8})-(\d{6})\.dump\.age$') {
        return [datetime]::ParseExact($Matches[1] + $Matches[2], "yyyyMMddHHmmss",
            [Globalization.CultureInfo]::InvariantCulture,
            [Globalization.DateTimeStyles]::AssumeUniversal -bor [Globalization.DateTimeStyles]::AdjustToUniversal)
    }
    return $null
}

function Show-Warning([string] $text) {
    # A Windows toast; if that is not possible, a message box.
    try {
        [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
        $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(
            [Windows.UI.Notifications.ToastTemplateType]::ToastText02)
        $lines = $template.GetElementsByTagName("text")
        $lines.Item(0).AppendChild($template.CreateTextNode("Polish exam bot: backups")) | Out-Null
        $lines.Item(1).AppendChild($template.CreateTextNode($text)) | Out-Null
        $appId = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
        [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show(
            [Windows.UI.Notifications.ToastNotification]::new($template))
    } catch {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show($text, "Polish exam bot: backups", "OK", "Warning") | Out-Null
    }
}

$sshArgs = @("-i", $SshKey, "-o", "BatchMode=yes", "-o", "ConnectTimeout=20")

# --- 1-3. Download new copies -------------------------------------------------------------
if (-not $CheckOnly) {
    try {
        $remote = & ssh @sshArgs $Server "ls -1 $RemoteDir 2>/dev/null | grep -E '^(bot-[0-9]{8}-[0-9]{6}\.dump|deletions-[0-9]{8}-[0-9]{6}\.jsonl)\.age$' || true"
        if ($LASTEXITCODE -ne 0) { throw "ssh exited with $LASTEXITCODE" }
        $age = Get-Command age -ErrorAction SilentlyContinue
        $newestSafe = $null
        foreach ($name in @($remote | Where-Object { $_ })) {
            $target = Join-Path $LocalDir $name
            if (-not (Test-Path $target)) {
              try {
                $part = "$target.part"
                & scp @sshArgs "${Server}:$RemoteDir/$name" $part
                if ($LASTEXITCODE -ne 0 -or (Get-Item $part).Length -eq 0) {
                    Remove-Item $part -ErrorAction SilentlyContinue
                    throw "download of $name failed"
                }
                if ($AgeKey -and $age) {
                    $probe = Join-Path $env:TEMP ("age-check-" + [guid]::NewGuid() + ".tmp")
                    & $age.Source --decrypt --identity $AgeKey --output $probe $part
                    $ok = $LASTEXITCODE -eq 0
                    Remove-Item $probe -ErrorAction SilentlyContinue  # never keep decrypted data
                    if (-not $ok) {
                        Remove-Item $part
                        throw "$name does not decrypt with $AgeKey"
                    }
                }
                Move-Item $part $target
                Write-Log "downloaded $name"
              } catch {
                # Deletion marks are secondary: a failed one must not hold back the mark of the
                # database copies (only bot-*.dump.age count for OFFSITE_PULLED_AT).
                if ($name -notlike "deletions-*") { throw }
                Write-Log "WARNING: $($_.Exception.Message), will retry next run"
                continue
              }
            }
            $time = Get-BackupTime $name
            if ($time -and (-not $newestSafe -or $time -gt $newestSafe)) { $newestSafe = $time }
        }
        if ($newestSafe) {
            # The mark carries the time of the newest copy that is here, not "now": if the server
            # stops making backups, the mark ages and the bot warns admins.
            $stamp = $newestSafe.ToString("yyyy-MM-ddTHH:mm:ssZ")
            & ssh @sshArgs $Server "echo $stamp > $RemoteDir/OFFSITE_PULLED_AT"
            Write-Log "server marked: newest offsite copy $stamp"
        } else {
            Write-Log "no encrypted backups on the server yet"
        }
    } catch {
        Write-Log "ERROR: $($_.Exception.Message)"
    }
}

# --- 4. Old local copies ---------------------------------------------------------------------
Get-ChildItem -Path (Join-Path $LocalDir "*") -Include "bot-*.dump.age", "deletions-*.jsonl.age" |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$KeepDays) } |
    ForEach-Object { Remove-Item $_.FullName; Write-Log "deleted old $($_.Name)" }

# --- 5. Is the newest copy here fresh? -------------------------------------------------------
$newest = Get-ChildItem $LocalDir -Filter "bot-*.dump.age" |
    ForEach-Object { Get-BackupTime $_.Name } | Where-Object { $_ } |
    Sort-Object -Descending | Select-Object -First 1
$limit = (Get-Date).ToUniversalTime().AddDays(-$StaleDays)
if (-not $newest -or $newest -lt $limit) {
    $when = if ($newest) { $newest.ToLocalTime().ToString("dd.MM.yyyy HH:mm") } else { "never" }
    $text = "No fresh database copy for $StaleDays days (last: $when). Check the server and $logFile"
    Write-Log "WARNING: $text"
    if (-not $Quiet) { Show-Warning $text }
    exit 2
}
Write-Log ("OK: newest copy {0:yyyy-MM-dd HH:mm} UTC" -f $newest)

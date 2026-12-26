<#
.SYNOPSIS
    Create the two secret keys of the bot on this Windows computer, outside the project.

.DESCRIPTION
    1. age key (polish-exam-backup.txt): the server encrypts database copies with its PUBLIC
       part; only this file can decrypt them.
    2. Deletion marks key (polish-exam-deletion-key.txt): DELETION_HMAC_KEY in the server's
       .env. With the same key on a new server, people who used /delete_me do not come back
       after a restore.

    Nothing secret is printed: only the PUBLIC age key (age1...), which goes to the server as
    BACKUP_AGE_RECIPIENT. Existing keys are never overwritten. Only you can read the files.

    Afterwards copy BOTH files to a USB stick kept elsewhere or to a password manager
    (docs/deploy.md, step 8a). Without them the copies and the marks are useless.

.EXAMPLE
    .\create-keys.ps1
    .\create-keys.ps1 -KeyDir "$HOME\.age"
#>
param(
    [string] $KeyDir = (Join-Path $env:USERPROFILE ".age")
)

$ErrorActionPreference = "Stop"

$project = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not [System.IO.Path]::IsPathRooted($KeyDir)) { $KeyDir = Join-Path (Get-Location).Path $KeyDir }
$KeyDir = [System.IO.Path]::GetFullPath($KeyDir)
if (($KeyDir + "\").StartsWith($project + "\", [StringComparison]::OrdinalIgnoreCase)) {
    throw "KeyDir is inside the project ($project). Keys must never be next to the code or in git."
}
New-Item -ItemType Directory -Force -Path $KeyDir | Out-Null

function Protect-File([string] $path) {
    # Only the current user may read the file (no inherited rights).
    & icacls $path /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Warning "Could not restrict access to $path" }
}

$ageKey = Join-Path $KeyDir "polish-exam-backup.txt"
$deletionKey = Join-Path $KeyDir "polish-exam-deletion-key.txt"

# --- 1. age key ------------------------------------------------------------------------------
$keygen = Get-Command age-keygen -ErrorAction SilentlyContinue
if (Test-Path $ageKey) {
    Write-Output "age key already exists, not changed: $ageKey"
} elseif (-not $keygen) {
    Write-Warning ("age-keygen not found, the age key was NOT created. Install it: " +
        "winget install FiloSottile.age, open a new PowerShell window and run this script again.")
} else {
    # age-keygen prints only the public key (to stderr); the secret goes to the file.
    # Windows PowerShell turns stderr of a program into errors, so "Stop" is lifted for this call.
    $ErrorActionPreference = "Continue"
    & $keygen.Source -o $ageKey 2>$null
    $code = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($code -ne 0 -or -not (Test-Path $ageKey)) { throw "age-keygen failed" }
    Protect-File $ageKey
    Write-Output "age key created: $ageKey"
}

# --- 2. Deletion marks key -----------------------------------------------------------------------
if (Test-Path $deletionKey) {
    Write-Output "Deletion marks key already exists, not changed: $deletionKey"
} else {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    $hex = -join ($bytes | ForEach-Object { $_.ToString("x2") })
    # No newline at the end, so copying the whole file gives exactly the key.
    [System.IO.File]::WriteAllText($deletionKey, $hex, [System.Text.Encoding]::ASCII)
    $hex = $null
    Protect-File $deletionKey
    Write-Output "Deletion marks key created: $deletionKey"
}

# --- What to do next -------------------------------------------------------------------------
$public = $null
if ($keygen) { $public = & $keygen.Source -y $ageKey }
Write-Output ""
if ($public) {
    Write-Output "PUBLIC age key (safe to show, goes to the server .env as BACKUP_AGE_RECIPIENT):"
    Write-Output "  $public"
}
Write-Output ""
Write-Output "DELETION_HMAC_KEY for the server .env: open the file in Notepad and copy its content,"
Write-Output "do not paste it into chats, mail or screenshots:"
Write-Output "  notepad `"$deletionKey`""
Write-Output ""
Write-Warning ("Now copy BOTH files to a USB stick kept elsewhere or to a password manager: " +
    "$ageKey and $deletionKey. Without them the backups and deletion marks cannot be used.")
if (-not (Test-Path $ageKey)) { exit 1 }

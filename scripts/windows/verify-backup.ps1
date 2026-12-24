<#
.SYNOPSIS
    Prove that a downloaded backup can really be restored: decrypt it, restore it into a
    throw-away PostgreSQL in Docker Desktop, count the rows, delete everything again.

.DESCRIPTION
    Needs Docker Desktop and age (winget install FiloSottile.age). Nothing touches the server.
    The decrypted file lives only in a temporary folder and is deleted at the end.

.EXAMPLE
    .\verify-backup.ps1 -AgeKey "D:\polish-exam-backup.txt"
    .\verify-backup.ps1 -AgeKey "D:\polish-exam-backup.txt" -File "$HOME\PolishExamBackups\bot-20261224-031500.dump.age"
#>
param(
    [string] $AgeKey = "",
    [string] $File = "",
    [string] $LocalDir = (Join-Path $env:USERPROFILE "PolishExamBackups"),
    # Already decrypted dump (for testing this script without age).
    [string] $DumpFile = ""
)

$ErrorActionPreference = "Stop"
$work = Join-Path $env:TEMP ("pet-restore-" + [guid]::NewGuid())
$container = "pet-restore-check-" + (Get-Random)
New-Item -ItemType Directory $work | Out-Null

try {
    if ($DumpFile) {
        Copy-Item $DumpFile (Join-Path $work "bot.dump")
    } else {
        if (-not $File) {
            $File = (Get-ChildItem $LocalDir -Filter "bot-*.dump.age" | Sort-Object Name | Select-Object -Last 1).FullName
        }
        if (-not $File) { throw "No bot-*.dump.age in $LocalDir" }
        if (-not $AgeKey) { throw "Give -AgeKey: the private age key file" }
        Write-Output "Decrypting $File"
        & age --decrypt --identity $AgeKey --output (Join-Path $work "bot.dump") $File
        if ($LASTEXITCODE -ne 0) { throw "age could not decrypt the copy with this key" }
    }

    Write-Output "Starting a temporary PostgreSQL in Docker"
    docker run -d --rm --name $container -e POSTGRES_PASSWORD=check -e POSTGRES_USER=bot `
        -e POSTGRES_DB=bot -v "${work}:/restore:ro" postgres:17-alpine | Out-Null
    $ready = $false
    for ($i = 0; $i -lt 30 -and -not $ready; $i++) {
        Start-Sleep -Seconds 2
        docker exec $container pg_isready -U bot -d bot *> $null
        $ready = $LASTEXITCODE -eq 0
    }
    if (-not $ready) { throw "PostgreSQL did not start" }
    Start-Sleep -Seconds 2

    docker exec $container pg_restore --no-owner --exit-on-error -U bot -d bot /restore/bot.dump
    if ($LASTEXITCODE -ne 0) { throw "pg_restore failed: the copy is damaged" }

    $sql = "select format('%s: %s rows', relname, n_live_tup) from pg_stat_user_tables order by relname"
    docker exec $container psql -U bot -d bot -c "analyze" *> $null
    docker exec $container psql -U bot -d bot -tAc $sql
    $version = docker exec $container psql -U bot -d bot -tAc "select version_num from alembic_version"
    Write-Output "OK: the copy restores (migration $version)"
} finally {
    docker rm -f $container *> $null
    Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue   # the decrypted copy is gone
}

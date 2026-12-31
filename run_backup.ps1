param(
    [switch]$VerifyRestore,
    [string]$Archive
)
$ErrorActionPreference = 'Stop'
$backupDirectory = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\backups\docker'))
New-Item -ItemType Directory -Path $backupDirectory -Force | Out-Null
# Archive contents include personal data; keep the directory private to this user.
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetAccessRuleProtection($true, $false)
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
$rule = [Security.AccessControl.FileSystemAccessRule]::new($sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
$acl.SetAccessRule($rule)
[IO.Directory]::SetAccessControl($backupDirectory, $acl)
$docker = (Get-Command docker.exe -ErrorAction Stop).Source
$compose = @('compose', '-f', (Join-Path $PSScriptRoot 'compose.yaml'), '-f', (Join-Path $PSScriptRoot 'compose.local.yaml'), '--profile', 'maintenance')
$lock = $null
$resumeApp = $false
$transcript = $false
function DockerReady {
    $ErrorActionPreference = 'Continue'
    & $docker info --format '{{.ServerVersion}}' 2>&1 | Out-Null
    return $LASTEXITCODE -eq 0
}
try {
    # OS file lock prevents a manual run and the scheduled task overlapping.
    $lock = [IO.File]::Open((Join-Path $backupDirectory '.backup.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    $logName = if ($VerifyRestore) { 'last-restore.log' } else { 'last-backup.log' }
    Start-Transcript -Path (Join-Path $backupDirectory $logName) -Force | Out-Null
    $transcript = $true
    if (-not (DockerReady)) {
        $desktop = Join-Path (Split-Path (Split-Path (Split-Path $docker))) 'Docker Desktop.exe'
        if (-not (Test-Path -LiteralPath $desktop)) { throw 'Open Docker Desktop and retry.' }
        Start-Process -FilePath $desktop -WindowStyle Hidden
        $deadline = (Get-Date).AddMinutes(3)
        while (-not (DockerReady)) {
            if ((Get-Date) -gt $deadline) { throw 'Docker Desktop did not become ready within 3 minutes.' }
            Start-Sleep -Seconds 3
        }
    }
    & $docker @compose up -d --wait mongo minio
    if ($LASTEXITCODE -ne 0) { throw 'MongoDB or MinIO is unavailable.' }
    if ($VerifyRestore) {
        if (-not $Archive) {
            $Archive = (Get-ChildItem -LiteralPath $backupDirectory -Filter 'teacher-observations-*.zip' |
                Sort-Object LastWriteTime -Descending | Select-Object -First 1).Name
        }
        if (-not $Archive -or [IO.Path]::GetFileName($Archive) -ne $Archive -or
            -not (Test-Path -LiteralPath (Join-Path $backupDirectory $Archive))) {
            throw 'Choose an existing ZIP filename inside backups/docker.'
        }
        & $docker @compose run --rm --no-deps -T backup python verify_restore.py ('/backups/' + $Archive)
        if ($LASTEXITCODE -ne 0) { throw 'Isolated restore verification failed.' }
    } else {
        $running = @(& $docker @compose ps --status running --services)
        if ($LASTEXITCODE -ne 0) { throw 'Could not inspect application state.' }
        if ($running -contains 'app') {
            # All application writers (including workers) must stop for the snapshot.
            $resumeApp = $true
            & $docker @compose stop -t 30 app
            if ($LASTEXITCODE -ne 0) { throw 'Could not stop application writers; backup cancelled.' }
        }
        & $docker @compose run --rm --no-deps -T backup python backup.py --retention-days 30
        if ($LASTEXITCODE -ne 0) { throw 'Docker backup failed; previous archives were retained.' }
    }
    Write-Host 'Completed successfully.'
} finally {
    try {
        if ($resumeApp) {
            & $docker @compose start app
            if ($LASTEXITCODE -ne 0) { throw 'Could not resume the application. Run docker compose up -d.' }
        }
    } finally {
        if ($transcript) { Stop-Transcript | Out-Null }
        if ($lock) { $lock.Dispose() }
    }
}

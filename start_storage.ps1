$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path (Join-Path $PSScriptRoot '..\..\work')).Path
$python = Join-Path $workspace 'teacher_backend_venv\Scripts\python.exe'
$binary = Join-Path $workspace 'minio-bin\minio.exe'
$config = Join-Path $workspace 'minio-config.json'
$data = Join-Path $workspace 'minio-data'
if ($env:MINIO_ENDPOINT) {
    & $python -c "import sys; sys.path.insert(0,sys.argv[1]); from object_storage import initialize_bucket; initialize_bucket()" $PSScriptRoot
    if ($LASTEXITCODE -ne 0) { throw 'Configured object storage is unavailable.' }
    return
}

if (-not (Test-Path -LiteralPath $binary)) {
    throw 'MinIO server is missing from work\minio-bin\minio.exe.'
}

if (-not (Test-Path -LiteralPath $config)) {
    & $python -c "import json,secrets,sys,pathlib; p=pathlib.Path(sys.argv[1]); p.open('x',encoding='utf-8').write(json.dumps(dict(endpoint='127.0.0.1:9100',accessKey='teacher-'+secrets.token_hex(8),secretKey=secrets.token_urlsafe(36),bucket='teacher-observations',secure=False)))" $config
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create MinIO configuration.' }
    $acl = Get-Acl -LiteralPath $config
    $acl.SetAccessRuleProtection($true, $false)
    $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $rule = [System.Security.AccessControl.FileSystemAccessRule]::new($sid, 'FullControl', 'Allow')
    $acl.SetAccessRule($rule)
    Set-Acl -LiteralPath $config -AclObject $acl
}

function Test-Storage {
    try {
        $response = Invoke-WebRequest 'http://127.0.0.1:9100/minio/health/live' -UseBasicParsing -TimeoutSec 3
        return $response.StatusCode -eq 200
    } catch { return $false }
}

if (-not (Test-Storage)) {
    New-Item -ItemType Directory -Path $data -Force | Out-Null
    $settings = Get-Content -LiteralPath $config -Raw | ConvertFrom-Json
    $previousUser = $env:MINIO_ROOT_USER
    $previousPassword = $env:MINIO_ROOT_PASSWORD
    try {
        $env:MINIO_ROOT_USER = $settings.accessKey
        $env:MINIO_ROOT_PASSWORD = $settings.secretKey
        $process = Start-Process -FilePath $binary -ArgumentList @('server', ('"'+$data+'"'), '--address', '127.0.0.1:9100', '--console-address', '127.0.0.1:9101') `
            -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workspace 'minio.stdout.log') -RedirectStandardError (Join-Path $workspace 'minio.stderr.log')
    } finally {
        $env:MINIO_ROOT_USER = $previousUser
        $env:MINIO_ROOT_PASSWORD = $previousPassword
    }
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if (Test-Storage) { $ready = $true; break }
        if ($process.HasExited) { break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw 'MinIO failed to start. See work\minio.stderr.log.' }
}

& $python -c "import sys; sys.path.insert(0,sys.argv[1]); from object_storage import initialize_bucket; initialize_bucket()" $PSScriptRoot
if ($LASTEXITCODE -ne 0) { throw 'MinIO bucket initialization failed.' }
Write-Host 'Object storage ready: http://127.0.0.1:9100'

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '..\..\work\teacher_backend_venv\Scripts\python.exe'
$env:OIDC_ISSUER = 'https://login.microsoftonline.com/158f15f3-83e0-4906-824c-69bdc50d9d61/v2.0'
$env:OIDC_CLIENT_ID = '5020de01-a905-4df6-9278-acfd93fd1c20'
$env:OIDC_EMAIL_DOMAIN = 'astanait.edu.kz'
$env:APP_BASE_URL = 'http://localhost:8000'
& (Join-Path $PSScriptRoot 'start_storage.ps1')
$secret = Read-Host 'Paste Microsoft Client Secret VALUE' -AsSecureString
$pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
try {
    $env:OIDC_CLIENT_SECRET = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
}
if ([string]::IsNullOrWhiteSpace($env:OIDC_CLIENT_SECRET)) { throw 'Client secret is required.' }
$env:SESSION_SECRET = & $python -c "import secrets; print(secrets.token_hex(32))"
try {
    $listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($listener) {
        $previous = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
        if ($previous.CommandLine -notmatch 'uvicorn\s+main:app' -or ($listener.OwningProcess -ne 36052 -and $previous.CommandLine -notmatch 'teacher_backend_venv')) {
            throw 'Port 8000 is occupied by a different application.'
        }
        Stop-Process -Id $listener.OwningProcess
    }
    Write-Host 'Open http://localhost:8000/app/ in your browser.'
    & $python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
} finally {
    Remove-Item Env:OIDC_CLIENT_SECRET -ErrorAction SilentlyContinue
    Remove-Item Env:SESSION_SECRET -ErrorAction SilentlyContinue
}

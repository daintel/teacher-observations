$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'run_backup.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -ExecutionPolicy Bypass -File "' + $script + '"') -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Daily -At 02:00
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName 'TeacherObservationsBackup' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Daily Docker MongoDB and all MinIO versions; verified ZIP; retention 30 days' -Force | Out-Null
Write-Host 'Daily backup scheduled at 02:00.'

$ErrorActionPreference = 'Stop'
$taskName = 'StarVoyage-AuditRadar-Daily'
$nodePath = (Get-Command node -ErrorAction Stop).Source
$crawlerPath = Join-Path $PSScriptRoot 'audit-crawler.cjs'
$old = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($old -and $old.Actions.Arguments -notcontains ('"' + $crawlerPath + '"')) { throw 'Task name is already used by another project.' }
$action = New-ScheduledTaskAction -Execute $nodePath -Argument ('"' + $crawlerPath + '"') -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Daily -At '09:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 15)
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'StarVoyage audit news: daily 09:00, public official sources, preserve history on errors.' -Force | Out-Null
Get-ScheduledTaskInfo -TaskName $taskName | Select-Object NextRunTime,LastRunTime,LastTaskResult

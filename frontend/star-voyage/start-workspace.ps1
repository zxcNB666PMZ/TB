$ErrorActionPreference = 'Stop'
$serviceUrl = 'http://127.0.0.1:8765/api/audit-status'
function Test-Workspace {
    try { $result = Invoke-RestMethod -Uri $serviceUrl -TimeoutSec 2; return ($null -ne $result.running) } catch { return $false }
}
if (Test-Workspace) { exit 0 }
$nodePath = (Get-Command node -ErrorAction Stop).Source
$serverPath = Join-Path $PSScriptRoot 'audit-server.cjs'
Start-Process -FilePath $nodePath -ArgumentList ('"' + $serverPath + '"') -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'server-output.log') -RedirectStandardError (Join-Path $PSScriptRoot 'server-error.log')
for ($attempt = 0; $attempt -lt 20; $attempt++) {
    if (Test-Workspace) { exit 0 }
    Start-Sleep -Milliseconds 250
}
throw 'Workspace did not start. Check server-error.log in the project folder.'

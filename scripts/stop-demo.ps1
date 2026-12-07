#requires -version 5.1
<#
.SYNOPSIS
  Stops the processes started by scripts/start-demo.ps1.

.PARAMETER Force
  When no recorded PIDs exist, stop whatever listens on 8010/3000.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts/stop-demo.ps1
#>
[CmdletBinding()]
param(
    [switch]$Force,
    [int]$ApiPort = 8010,
    [int]$WebPort = 3000
)

$Root    = Split-Path -Parent $PSScriptRoot
$LogDir  = Join-Path $Root "backend\logs\demo"
$PidFile = Join-Path $LogDir "pids.json"

$stopped = $false
if (Test-Path -LiteralPath $PidFile) {
    try {
        $pids = Get-Content -LiteralPath $PidFile -Raw | ConvertFrom-Json
        foreach ($name in $pids.PSObject.Properties.Name) {
            $recordedId = $pids.$name
            Write-Host "stopping $name (pid $recordedId)"
            & taskkill /T /F /PID $recordedId 2>$null | Out-Null
            $stopped = $true
        }
    } catch {
        Write-Warning "could not read ${PidFile}: $($_.Exception.Message)"
    }
    Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue
}

if (-not $stopped) {
    Write-Host "No recorded demo processes were found."
    if ($Force) {
        foreach ($port in @($ApiPort, $WebPort)) {
            try {
                $connections = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction Stop
                foreach ($connection in $connections) {
                    Write-Host "stopping listener on port $port (pid $($connection.OwningProcess))"
                    & taskkill /T /F /PID $connection.OwningProcess 2>$null | Out-Null
                }
            } catch { }
        }
    } else {
        Write-Host "Use -Force to stop whatever is listening on $ApiPort/$WebPort."
    }
}

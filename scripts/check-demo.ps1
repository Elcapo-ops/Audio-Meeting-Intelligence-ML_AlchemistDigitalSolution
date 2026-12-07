#requires -version 5.1
<#
.SYNOPSIS
  Verifies that the local demo is running and ready to be reviewed.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check-demo.ps1
#>
[CmdletBinding()]
param(
    [int]$ApiPort = 8010,
    [int]$WebPort = 3000
)

$Root   = Split-Path -Parent $PSScriptRoot
$Sample = Join-Path $Root "frontend\public\samples\strategy-sync.wav"
$script:failures = @()

function Check([string]$Name, [bool]$Ok, [string]$Detail = "") {
    if ($Ok) {
        Write-Host ("  [PASS] {0} {1}" -f $Name, $Detail) -ForegroundColor Green
    } else {
        Write-Host ("  [FAIL] {0} {1}" -f $Name, $Detail) -ForegroundColor Red
        $script:failures += $Name
    }
}

Write-Host "Smart Audio Meeting Intelligence - readiness check" -ForegroundColor White

try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$ApiPort/healthz" -TimeoutSec 10
    Check "API /healthz" ($health.status -eq "ok") ("status=" + $health.status + " version=" + $health.version)
} catch {
    Check "API /healthz" $false $_.Exception.Message
}

try {
    $meta = Invoke-RestMethod -Uri "http://127.0.0.1:$ApiPort/api/v1/meta" -TimeoutSec 10
    Check "API /api/v1/meta" $true ("queue=" + $meta.queue_backend)
} catch {
    Check "API /api/v1/meta" $false $_.Exception.Message
}

try {
    $ready = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$ApiPort/readyz" -TimeoutSec 10
    Check "API /readyz" ($ready.StatusCode -eq 200) ("HTTP " + $ready.StatusCode)
} catch {
    Write-Host ("  [i]    API /readyz not ready in local mode: " + $_.Exception.Message) -ForegroundColor DarkGray
}

try {
    $web = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$WebPort/" -TimeoutSec 10
    Check "Dashboard" ($web.StatusCode -eq 200) ("HTTP " + $web.StatusCode)
} catch {
    Check "Dashboard" $false $_.Exception.Message
}

Check "Sample recording" (Test-Path -LiteralPath $Sample) $Sample

if ($script:failures.Count -eq 0) {
    Write-Host ""
    Write-Host "All checks passed." -ForegroundColor Green
    exit 0
}

Write-Host ""
Write-Host ("Failed: " + ($script:failures -join ", ")) -ForegroundColor Red
exit 1

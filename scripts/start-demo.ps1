#requires -version 5.1
<#
.SYNOPSIS
  One-command local launcher for the Smart Audio Meeting Intelligence demo.

.DESCRIPTION
  Prepares and starts everything a reviewer needs:
    * backend virtualenv + Python dependencies (first run only)
    * backend/.env with demo-safe defaults (inline queue, local storage)
    * frontend dependencies and a production build
    * the API, the RQ worker when the queue backend is redis, the dashboard
    * a warm-up meeting through the real pipeline so models are cached

  On a fresh clone no Supabase, Redis, Hugging Face token or GPU is required:
  the generated .env uses SAMCI_QUEUE_BACKEND=inline, local JSON storage and
  diarization disabled. An existing backend/.env is left untouched.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start-demo.ps1

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start-demo.ps1 -SkipWarm
#>
[CmdletBinding()]
param(
    [switch]$SkipWarm,
    [switch]$NoBrowser,
    [switch]$NoFrontend,
    [switch]$ForceSetup,
    [int]$ApiPort = 8010,
    [int]$WebPort = 3000
)

$ErrorActionPreference = "Stop"

$Root     = Split-Path -Parent $PSScriptRoot
$Backend  = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$LogDir   = Join-Path $Backend "logs\demo"
$VenvDir  = Join-Path $Backend ".venv"
$Python   = Join-Path $VenvDir "Scripts\python.exe"
$EnvFile  = Join-Path $Backend ".env"
$PidFile  = Join-Path $LogDir "pids.json"
$Sample   = Join-Path $Frontend "public\samples\strategy-sync.wav"

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Write-Step([string]$Message) { Write-Host ""; Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message)   { Write-Host "  [ok] $Message" -ForegroundColor Green }
function Write-Note([string]$Message) { Write-Host "  [i]  $Message" -ForegroundColor DarkGray }
function Write-Warn([string]$Message) { Write-Host "  [!]  $Message" -ForegroundColor Yellow }
function Stop-Here([string]$Message)  { Write-Host ""; Write-Host "[error] $Message" -ForegroundColor Red; exit 1 }

function Test-PortInUse([int]$Port) {
    try {
        $connections = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop
        return [bool]$connections
    } catch {
        return $false
    }
}

function Wait-Http([string]$Url, [int]$TimeoutSeconds) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 5
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 400) { return $true }
        } catch { }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Get-EnvValue([string]$Path, [string]$Key) {
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $pattern = "^\s*" + [regex]::Escape($Key) + "\s*=(.*)$"
    foreach ($line in Get-Content -LiteralPath $Path) {
        if ($line -match $pattern) {
            $value = $matches[1].Trim()
            if ($value.Length -ge 2) {
                $first = $value.Substring(0, 1)
                $last = $value.Substring($value.Length - 1, 1)
                if (($first -eq '"' -and $last -eq '"') -or ($first -eq "'" -and $last -eq "'")) {
                    $value = $value.Substring(1, $value.Length - 2)
                }
            }
            return $value
        }
    }
    return $null
}

function Set-EnvValue([string]$Path, [string]$Key, [string]$Value) {
    $lines = @()
    if (Test-Path -LiteralPath $Path) { $lines = @(Get-Content -LiteralPath $Path) }
    $pattern = "^\s*" + [regex]::Escape($Key) + "\s*="
    $found = $false
    $updated = @()
    foreach ($line in $lines) {
        if ($line -match $pattern) {
            $updated += "$Key=$Value"
            $found = $true
        } else {
            $updated += $line
        }
    }
    if (-not $found) { $updated += "$Key=$Value" }
    Set-Content -LiteralPath $Path -Value $updated -Encoding ASCII
}

Write-Host "Smart Audio Meeting & Call Intelligence Engine - local demo" -ForegroundColor White
Write-Host "repository: $Root"

# ---------------------------------------------------------------- prerequisites
Write-Step "Checking prerequisites"
$pyLauncher = $null
$pyLauncherArgs = @()
foreach ($candidate in @(
    @{ Exe = "py";     Args = @("-3.14") },
    @{ Exe = "py";     Args = @("-3") },
    @{ Exe = "python"; Args = @() }
)) {
    if (-not (Get-Command $candidate.Exe -ErrorAction SilentlyContinue)) { continue }
    & $candidate.Exe @($candidate.Args + @("-c", "import sys; print('%d.%d' % sys.version_info[:2])")) 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $pyLauncher = $candidate.Exe
        $pyLauncherArgs = $candidate.Args
        break
    }
}
if (-not $pyLauncher) {
    Stop-Here "Python 3.14 was not found. Install it with: winget install Python.Python.3.14"
}
$pyVersion = (& $pyLauncher @pyLauncherArgs -c "import sys; print('%d.%d' % sys.version_info[:2])") 2>$null
Write-Ok "Python $pyVersion ($pyLauncher $($pyLauncherArgs -join ' '))"

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    Stop-Here "Node.js 20+ was not found. Install it from https://nodejs.org or: winget install OpenJS.NodeJS.LTS"
}
Write-Ok "Node $(& node -v)"

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Stop-Here "npm was not found (it ships with Node.js)."
}
Write-Ok "npm $(& npm -v)"

if (Get-Command ffmpeg -ErrorAction SilentlyContinue) {
    $ffmpegLine = (& ffmpeg -version 2>&1 | Select-Object -First 1)
    Write-Ok "FFmpeg present ($ffmpegLine)"
} else {
    Write-Warn "FFmpeg is not on PATH. Install it with: winget install Gyan.FFmpeg"
    Write-Warn "or set SAMCI_FFMPEG_DIR to the folder that contains ffmpeg.exe before running this script."
}

# ------------------------------------------------------------------- backend
Write-Step "Preparing the backend"
$needInstall = $ForceSetup -or (-not (Test-Path -LiteralPath $Python))
if (-not $needInstall) {
    & $Python -c "import fastapi, uvicorn, structlog" 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { $needInstall = $true }
}
if ($needInstall) {
    if ($ForceSetup -and (Test-Path -LiteralPath $VenvDir)) {
        Write-Note "removing the existing virtualenv"
        Remove-Item -LiteralPath $VenvDir -Recurse -Force
    }
    Write-Note "creating backend\.venv with Python $pyVersion"
    & $pyLauncher @($pyLauncherArgs + @("-m", "venv", $VenvDir))
    if ($LASTEXITCODE -ne 0) { Stop-Here "could not create the virtualenv" }
    Write-Note "installing Python dependencies (first run, several minutes)"
    & $Python -m pip install --upgrade pip | Out-Host
    & $Python -m pip install -r (Join-Path $Backend "requirements-dev.txt") -r (Join-Path $Backend "requirements-ml.txt") | Out-Host
    if ($LASTEXITCODE -ne 0) { Stop-Here "pip install failed; scroll up for the first error" }
} else {
    Write-Ok "backend\.venv is ready"
}

# ----------------------------------------------------------------------- env
Write-Step "Configuring backend\.env"
if (-not (Test-Path -LiteralPath $EnvFile)) {
    Copy-Item -LiteralPath (Join-Path $Backend ".env.example") -Destination $EnvFile
    $weights = Join-Path $Backend "artifacts\intent\v1.1.0\transformer\model.safetensors"
    if (Test-Path -LiteralPath $weights) {
        $intentBackend = "hybrid"
        $intentVersion = "v1.1.0"
    } else {
        $intentBackend = "tfidf_logreg"
        $intentVersion = "v1.0.0"
    }
    Set-EnvValue $EnvFile "SAMCI_APP_ENV" "development"
    Set-EnvValue $EnvFile "SAMCI_DEBUG" "false"
    Set-EnvValue $EnvFile "SAMCI_HOST" "127.0.0.1"
    Set-EnvValue $EnvFile "SAMCI_PORT" "$ApiPort"
    Set-EnvValue $EnvFile "SAMCI_QUEUE_BACKEND" "inline"
    Set-EnvValue $EnvFile "SAMCI_DIARIZATION_BACKEND" "none"
    Set-EnvValue $EnvFile "SAMCI_ASR_DEVICE" "cpu"
    Set-EnvValue $EnvFile "SAMCI_ASR_COMPUTE_TYPE" "int8"
    Set-EnvValue $EnvFile "SAMCI_MOM_ABSTRACTIVE" "true"
    Set-EnvValue $EnvFile "SAMCI_INTENT_BACKEND" $intentBackend
    Set-EnvValue $EnvFile "SAMCI_INTENT_MODEL_VERSION" $intentVersion
    Set-EnvValue $EnvFile "SAMCI_DATABASE_URL" ""
    Set-EnvValue $EnvFile "SAMCI_SUPABASE_URL" ""
    Set-EnvValue $EnvFile "SAMCI_SUPABASE_ANON_KEY" ""
    Set-EnvValue $EnvFile "SAMCI_SUPABASE_SERVICE_ROLE_KEY" ""
    Set-EnvValue $EnvFile "SAMCI_HF_TOKEN" ""
    Write-Ok "created backend\.env (inline queue, local storage, intent $intentBackend/$intentVersion)"
    if ($intentBackend -eq "tfidf_logreg") {
        Write-Note "the v1.1.0 transformer checkpoint is not in git; the TF-IDF fallback is used."
        Write-Note "restore it with backend\scripts\fetch_intent_model.py --url <release asset> for the hybrid model."
    }
} else {
    Write-Ok "backend\.env already exists; leaving it untouched"
}

$queueBackend = Get-EnvValue $EnvFile "SAMCI_QUEUE_BACKEND"
if (-not $queueBackend) { $queueBackend = "redis" }
Write-Note "queue backend: $queueBackend"

# ------------------------------------------------------------------- frontend
Write-Step "Preparing the frontend"
if (-not (Test-Path -LiteralPath (Join-Path $Frontend "node_modules"))) {
    Write-Note "running npm install (first run, a few minutes)"
    Push-Location $Frontend
    & npm install | Out-Host
    $npmCode = $LASTEXITCODE
    Pop-Location
    if ($npmCode -ne 0) { Stop-Here "npm install failed" }
} else {
    Write-Ok "frontend\node_modules is present"
}

$frontendEnv = Join-Path $Frontend ".env.local"
if (-not (Test-Path -LiteralPath $frontendEnv)) {
    Copy-Item -LiteralPath (Join-Path $Frontend ".env.example") -Destination $frontendEnv
    Set-EnvValue $frontendEnv "NEXT_PUBLIC_API_BASE_URL" "http://127.0.0.1:$ApiPort"
    Write-Ok "created frontend\.env.local"
} else {
    Write-Ok "frontend\.env.local already exists; leaving it untouched"
}

# ------------------------------------------------------------------------ API
Write-Step "Starting the API on http://127.0.0.1:$ApiPort"
$apiUrl = "http://127.0.0.1:$ApiPort"
$apiProcess = $null
if (Test-PortInUse $ApiPort) {
    if (Wait-Http "$apiUrl/healthz" 5) {
        Write-Warn "port $ApiPort already serves a healthy API; reusing it"
    } else {
        Stop-Here "port $ApiPort is in use by another process. Stop it or pass -ApiPort <port>."
    }
} else {
    $apiArgs = @{
        FilePath               = $Python
        ArgumentList           = @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$ApiPort")
        WorkingDirectory       = $Backend
        RedirectStandardOutput = (Join-Path $LogDir "api.out.log")
        RedirectStandardError  = (Join-Path $LogDir "api.err.log")
        WindowStyle            = "Hidden"
        PassThru               = $true
    }
    $apiProcess = Start-Process @apiArgs
    if (-not (Wait-Http "$apiUrl/healthz" 120)) {
        Write-Warn "the API did not answer /healthz. Last lines of the error log:"
        $apiErr = Join-Path $LogDir "api.err.log"
        if (Test-Path -LiteralPath $apiErr) { Get-Content -LiteralPath $apiErr -Tail 30 | Out-Host }
        if ($apiProcess -and -not $apiProcess.HasExited) {
            Stop-Process -Id $apiProcess.Id -Force -ErrorAction SilentlyContinue
        }
        Stop-Here "API failed to start"
    }
    Write-Ok "API healthy (pid $($apiProcess.Id))"
}

# --------------------------------------------------------------------- worker
$workerProcess = $null
if ($queueBackend -eq "redis") {
    Write-Step "Starting the RQ worker (queue backend is redis)"
    $workerArgs = @{
        FilePath               = $Python
        ArgumentList           = @("-m", "app.workers.worker")
        WorkingDirectory       = $Backend
        RedirectStandardOutput = (Join-Path $LogDir "worker.out.log")
        RedirectStandardError  = (Join-Path $LogDir "worker.err.log")
        WindowStyle            = "Hidden"
        PassThru               = $true
    }
    $workerProcess = Start-Process @workerArgs
    Start-Sleep -Seconds 3
    if ($workerProcess.HasExited) {
        Write-Warn "the worker exited immediately; check backend\logs\demo\worker.err.log (is Redis running at SAMCI_REDIS_URL?)"
    } else {
        Write-Ok "worker started (pid $($workerProcess.Id))"
    }
} else {
    Write-Note "inline queue: no worker or Redis needed"
}

# -------------------------------------------------------------------- warm-up
function Get-ApiHeaders {
    $key = Get-EnvValue $EnvFile "SAMCI_API_KEY"
    if ($key) { return @{ "X-API-Key" = $key } }
    return @{}
}

function Invoke-WarmUp {
    if (-not (Test-Path -LiteralPath $Sample)) {
        Write-Warn "sample recording not found at $Sample; skipping warm-up"
        return
    }
    Write-Step "Warming the models with the bundled sample"
    Write-Note "first run downloads Whisper base (~140 MB), RoBERTa sentiment (~800 MB) and DistilBART (~1.2 GB)"
    Write-Note "this can take 15-30 minutes on a first run; later runs take minutes. Skip with -SkipWarm."
    $headers = Get-ApiHeaders
    $curlArgs = @("-sS", "-X", "POST", "$apiUrl/api/meetings/analyze", "-F", "file=@$Sample", "-F", "title=Supervisor warm-up")
    if ($headers.ContainsKey("X-API-Key")) {
        $curlArgs = @("-H", ("X-API-Key: " + $headers["X-API-Key"])) + $curlArgs
    }
    $raw = & curl.exe @curlArgs 2>&1
    $created = $null
    try { $created = $raw | ConvertFrom-Json } catch { }
    if ($null -eq $created -or -not $created.meeting_id) {
        Write-Warn "the upload did not return a meeting_id. Response:"
        Write-Host $raw
        return
    }
    $meetingId = $created.meeting_id
    Write-Ok "uploaded the sample as meeting $meetingId"
    $deadline = (Get-Date).AddMinutes(60)
    $lastStage = ""
    while ((Get-Date) -lt $deadline) {
        try {
            $status = Invoke-RestMethod -Uri "$apiUrl/api/meetings/$meetingId/status" -Headers $headers -TimeoutSec 15
        } catch {
            Start-Sleep -Seconds 5
            continue
        }
        $stage = "$($status.stage)"
        $progress = "$($status.progress)"
        if ($stage -ne $lastStage) {
            Write-Host ("  {0,-14} {1,3}%" -f $stage, $progress)
            $lastStage = $stage
        }
        if ($status.status -eq "completed" -or $status.status -eq "done") {
            Write-Ok "warm-up meeting completed"
            try {
                $record = Invoke-RestMethod -Uri "$apiUrl/api/meetings/$meetingId" -Headers $headers -TimeoutSec 30
                if ($record.metrics -and $record.metrics.transcription) {
                    Write-Ok ("transcript words: {0}; speakers: {1}" -f $record.metrics.transcription.word_count, $record.metrics.counts.speaker_count)
                }
            } catch { }
            return
        }
        if ($status.status -eq "failed") {
            Write-Warn "warm-up meeting failed: $($status.error)"
            return
        }
        Start-Sleep -Seconds 5
    }
    Write-Warn "warm-up did not finish within 60 minutes; continuing anyway"
}

if ($SkipWarm) {
    Write-Note "skipping model warm-up (-SkipWarm)"
} else {
    Invoke-WarmUp
}

# ------------------------------------------------------------------ dashboard
$webProcess = $null
if (-not $NoFrontend) {
    Write-Step "Building and starting the dashboard on http://127.0.0.1:$WebPort"
    if (Test-PortInUse $WebPort) {
        if (Wait-Http "http://127.0.0.1:$WebPort" 5) {
            Write-Warn "port $WebPort already serves a page; reusing it"
        } else {
            Stop-Here "port $WebPort is in use by another process. Stop it or pass -WebPort <port>."
        }
    } else {
        Write-Note "running npm run build (production build; avoids the next dev cold-start stall)"
        Push-Location $Frontend
        & npm run build | Out-Host
        $buildCode = $LASTEXITCODE
        Pop-Location
        if ($buildCode -ne 0) { Stop-Here "npm run build failed; scroll up for the first error" }
        if ($ApiPort -ne 8010) {
            Write-Warn "the dashboard proxy targets 8010; with -ApiPort $ApiPort set NEXT_PUBLIC_API_BASE_URL in frontend\.env.local and rebuild."
        }
        $webArgs = @{
            FilePath               = "cmd.exe"
            ArgumentList           = @("/c", "npm run start")
            WorkingDirectory       = $Frontend
            RedirectStandardOutput = (Join-Path $LogDir "web.out.log")
            RedirectStandardError  = (Join-Path $LogDir "web.err.log")
            WindowStyle            = "Hidden"
            PassThru               = $true
        }
        $webProcess = Start-Process @webArgs
        if (-not (Wait-Http "http://127.0.0.1:$WebPort" 180)) {
            Write-Warn "the dashboard did not answer. Last lines of the error log:"
            $webErr = Join-Path $LogDir "web.err.log"
            if (Test-Path -LiteralPath $webErr) { Get-Content -LiteralPath $webErr -Tail 30 | Out-Host }
            Stop-Here "dashboard failed to start"
        }
        Write-Ok "dashboard healthy (pid $($webProcess.Id))"
    }
}

# --------------------------------------------------------------- ready + wait
$owned = @{}
if ($apiProcess)    { $owned["api"] = $apiProcess.Id }
if ($workerProcess) { $owned["worker"] = $workerProcess.Id }
if ($webProcess)    { $owned["web"] = $webProcess.Id }
$owned | ConvertTo-Json | Set-Content -LiteralPath $PidFile -Encoding ASCII

Write-Step "Ready"
Write-Host "  dashboard : http://127.0.0.1:$WebPort" -ForegroundColor White
Write-Host "  API docs  : $apiUrl/docs" -ForegroundColor White
Write-Host "  health    : $apiUrl/healthz" -ForegroundColor White
Write-Host "  sample    : frontend\public\samples\strategy-sync.wav (Use sample meeting on /upload)" -ForegroundColor DarkGray
Write-Host "  logs      : $LogDir" -ForegroundColor DarkGray
Write-Host ""
Write-Host "Leave this window open. Press Ctrl+C to stop the processes started here." -ForegroundColor Yellow

if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$WebPort" | Out-Null }

try {
    while ($true) {
        Start-Sleep -Seconds 5
        if ($apiProcess -and $apiProcess.HasExited) {
            Write-Warn "the API process exited"
            break
        }
        if ($webProcess -and $webProcess.HasExited) {
            Write-Warn "the dashboard process exited"
            break
        }
    }
} finally {
    Write-Host ""
    Write-Host "Stopping demo processes..." -ForegroundColor Yellow
    foreach ($process in @($apiProcess, $workerProcess, $webProcess)) {
        if ($null -ne $process) {
            & taskkill /T /F /PID $process.Id 2>$null | Out-Null
        }
    }
    Remove-Item -LiteralPath $PidFile -ErrorAction SilentlyContinue
    Write-Host "Stopped." -ForegroundColor Green
}

param(
    [switch]$NoBrowser,
    [switch]$SkipOllama
)

# One-click startup: check dependencies and start Ollama, backend, then frontend.
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackendPort = 8000
$FrontendPort = 5173
$OllamaPort = 11434
$LogsDir = Join-Path $ProjectRoot "logs"
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$FrontendDir = Join-Path $ProjectRoot "frontend"

New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null

function Test-PortListening {
    param([int]$Port)

    # Return whether a process is listening on the requested port.
    $connection = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return $null -ne $connection
}

function Get-ListeningProcess {
    param([int]$Port)

    # Resolve the listener so compatible services can be reused safely.
    $connection = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $connection) {
        return $null
    }
    return Get-CimInstance Win32_Process -Filter "ProcessId=$($connection.OwningProcess)"
}

function Start-HiddenProcess {
    param(
        [string]$FilePath,
        [string[]]$ArgumentList,
        [string]$WorkingDirectory,
        [string]$StdOut,
        [string]$StdErr
    )

    # Keep service windows hidden and persist output under logs.
    Start-Process `
        -FilePath $FilePath `
        -ArgumentList $ArgumentList `
        -WorkingDirectory $WorkingDirectory `
        -WindowStyle Hidden `
        -RedirectStandardOutput $StdOut `
        -RedirectStandardError $StdErr | Out-Null
}

function Wait-ForHttpReady {
    param(
        [string]$Url,
        [string]$ServiceName,
        [int]$TimeoutSeconds = 25
    )

    # Poll readiness before starting the dependent service or browser.
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 300) {
                Write-Host "$ServiceName is ready." -ForegroundColor Green
                return
            }
        } catch {
            # The process may be starting; retry until the deadline.
        }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)

    throw "$ServiceName did not become ready within $TimeoutSeconds seconds. Check logs in $LogsDir."
}

Write-Host "KnowledgeRAG Engine startup" -ForegroundColor Cyan
Write-Host "Project root: $ProjectRoot"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    throw "Python virtual environment not found: $VenvPython. Run: python -m venv .venv; .\.venv\Scripts\activate; pip install -r requirements.txt"
}

if (-not $SkipOllama) {
    if (Test-PortListening -Port $OllamaPort) {
        Write-Host "Ollama already listening on port $OllamaPort" -ForegroundColor Green
    } else {
        $ollama = Get-Command ollama -ErrorAction SilentlyContinue
        if ($null -eq $ollama) {
            Write-Host "Ollama command not found. Start Ollama manually if queries need local models." -ForegroundColor Yellow
        } else {
            Write-Host "Starting Ollama on port $OllamaPort..."
            Start-HiddenProcess `
                -FilePath $ollama.Source `
                -ArgumentList @("serve") `
                -WorkingDirectory $ProjectRoot `
                -StdOut (Join-Path $LogsDir "ollama.out.log") `
                -StdErr (Join-Path $LogsDir "ollama.err.log")
            Start-Sleep -Seconds 2
        }
    }
}

$backendProcess = Get-ListeningProcess -Port $BackendPort
if ($null -ne $backendProcess -and $backendProcess.CommandLine -like "*backend.app.main*" -and $backendProcess.CommandLine -like "*\.venv\Scripts\python.exe*") {
    Write-Host "Backend already listening on http://127.0.0.1:$BackendPort" -ForegroundColor Green
} else {
    $backendPath = $backendProcess.ExecutablePath
    $looksLikePythonBackend = $null -ne $backendProcess -and (
        $backendProcess.CommandLine -like "*backend.app.main*" -or
        $backendProcess.CommandLine -like "*uvicorn*" -or
        $backendPath -like "*python.exe"
    )

    if ($looksLikePythonBackend) {
        Write-Host "Stopping stale backend process $($backendProcess.ProcessId)..."
        Stop-Process -Id $backendProcess.ProcessId -Force
        Start-Sleep -Seconds 1
    } elseif ($null -ne $backendProcess) {
        throw "Port $BackendPort is already used by another process: $($backendProcess.ProcessId)"
    }

    Write-Host "Starting backend on http://127.0.0.1:$BackendPort..."
    Start-HiddenProcess `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "$BackendPort") `
        -WorkingDirectory $ProjectRoot `
        -StdOut (Join-Path $LogsDir "backend.out.log") `
        -StdErr (Join-Path $LogsDir "backend.err.log")
}

Wait-ForHttpReady -Url "http://127.0.0.1:$BackendPort/health" -ServiceName "Backend"

$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
if ($null -eq $npm) {
    throw "npm.cmd not found. Install Node.js first."
}

if (-not (Test-Path -LiteralPath (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "frontend\node_modules not found. Running npm install..."
    Push-Location $FrontendDir
    try {
        & $npm.Source install
    } finally {
        Pop-Location
    }
}

if (Test-PortListening -Port $FrontendPort) {
    Write-Host "Frontend already listening on http://127.0.0.1:$FrontendPort" -ForegroundColor Green
} else {
    Write-Host "Starting frontend on http://127.0.0.1:$FrontendPort..."
    Start-HiddenProcess `
        -FilePath $npm.Source `
        -ArgumentList @("run", "dev", "--", "--host", "127.0.0.1") `
        -WorkingDirectory $FrontendDir `
        -StdOut (Join-Path $LogsDir "frontend.out.log") `
        -StdErr (Join-Path $LogsDir "frontend.err.log")
}

Wait-ForHttpReady -Url "http://127.0.0.1:$FrontendPort" -ServiceName "Frontend"

Write-Host ""
Write-Host "Startup check:" -ForegroundColor Cyan
Write-Host "  Ollama:  http://127.0.0.1:$OllamaPort"
Write-Host "  Backend: http://127.0.0.1:$BackendPort/docs"
Write-Host "  Frontend: http://127.0.0.1:$FrontendPort"
Write-Host "  Logs:    $LogsDir"

if (-not $NoBrowser) {
    Start-Process "http://127.0.0.1:$FrontendPort"
}

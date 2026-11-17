# Starts StockGPT locally: backend (FastAPI on :8000) + frontend (Vite on :5173).
# Always uses the project's own virtualenv, so it works no matter which "python" is first on PATH.
# Usage: double-click start-local.bat, or run  .\start-local.ps1  from PowerShell.

$ErrorActionPreference = "Continue"
$root     = $PSScriptRoot
$backend  = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
$venvPy   = Join-Path $backend ".venv\Scripts\python.exe"

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }

# 1. Python virtualenv with all backend packages
if (-not (Test-Path $venvPy)) {
    Write-Step "Creating Python virtualenv in backend\.venv"
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 -m venv (Join-Path $backend ".venv") }
    else { python -m venv (Join-Path $backend ".venv") }
}
Push-Location $backend
& $venvPy -c "import fastapi, uvicorn, sqlmodel, yfinance, dotenv, google.genai, rapidfuzz, bs4" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Step "Installing backend requirements"
    & $venvPy -m pip install -r requirements.txt
}
Pop-Location

# 2. Frontend packages
if (-not (Test-Path (Join-Path $frontend "node_modules"))) {
    Write-Step "Installing frontend packages (npm install)"
    Push-Location $frontend; npm install; Pop-Location
}

# 3. Free the ports if an old StockGPT backend/frontend is still holding them
foreach ($port in 8000, 5173) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        $p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
        if ($p -and $p.ProcessName -match '^(python|node)') {
            Write-Step "Stopping old $($p.ProcessName) (PID $($p.Id)) on port $port"
            Stop-Process -Id $p.Id -Force
        } elseif ($p) {
            Write-Host "Port $port is used by $($p.ProcessName) (PID $($p.Id)). Close it and run again." -ForegroundColor Red
            exit 1
        }
    }
}

# 4. Launch both servers in their own windows
Write-Step "Starting backend on http://127.0.0.1:8000"
Start-Process powershell -WorkingDirectory $backend -ArgumentList "-NoExit", "-Command",
    "`$Host.UI.RawUI.WindowTitle='StockGPT backend'; & '$venvPy' -m uvicorn main:app --reload --host 127.0.0.1 --port 8000"

Write-Step "Starting frontend on http://localhost:5173"
Start-Process powershell -WorkingDirectory $frontend -ArgumentList "-NoExit", "-Command",
    "`$Host.UI.RawUI.WindowTitle='StockGPT frontend'; npm run dev"

# 5. Wait for the backend, then open the site
Write-Step "Waiting for the backend to come up"
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/health" -UseBasicParsing -TimeoutSec 2 | Out-Null
        $ok = $true; break
    } catch { Start-Sleep -Seconds 1 }
}
if ($ok) {
    Write-Step "Ready - opening http://localhost:5173"
    Start-Process "http://localhost:5173"
} else {
    Write-Host "Backend did not start within 60s - check the 'StockGPT backend' window for the error." -ForegroundColor Red
}

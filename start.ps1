# WSL2 Health Monitor - Startup Script
# Run this in PowerShell to start the monitor

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host ""
Write-Host "  =====================================" -ForegroundColor Cyan
Write-Host "    WSL2 Health Monitor" -ForegroundColor White
Write-Host "  =====================================" -ForegroundColor Cyan
Write-Host ""

# Check if Python is available
$python = $null
foreach ($cmd in @("python", "python3", "py")) {
    try {
        $ver = & $cmd --version 2>&1
        if ($ver -match "Python 3") {
            $python = $cmd
            Write-Host "  [OK] Python found: $ver" -ForegroundColor Green
            break
        }
    } catch {}
}

if (-not $python) {
    Write-Host "  [ERROR] Python 3 not found!" -ForegroundColor Red
    Write-Host "  Please install Python 3.9+ from https://python.org" -ForegroundColor Yellow
    exit 1
}

# Check/install dependencies
Write-Host "  [..] Checking dependencies..." -ForegroundColor Yellow
$reqFile = Join-Path $ScriptDir "requirements.txt"

& $python -m pip install -q -r $reqFile 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "  [..] Installing dependencies..." -ForegroundColor Yellow
    & $python -m pip install -r $reqFile
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  [ERROR] Failed to install dependencies!" -ForegroundColor Red
        exit 1
    }
}
Write-Host "  [OK] Dependencies ready" -ForegroundColor Green

# Check if WSL is available
try {
    $wslStatus = wsl --list --running 2>&1
    Write-Host "  [OK] WSL detected" -ForegroundColor Green
} catch {
    Write-Host "  [WARN] WSL not detected. Monitor will wait for WSL to start." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "  Starting server on http://localhost:8765" -ForegroundColor Cyan
Write-Host "  Press Ctrl+C to stop" -ForegroundColor DarkGray
Write-Host ""

# Start the backend
$backend = Join-Path $ScriptDir "backend.py"
& $python $backend

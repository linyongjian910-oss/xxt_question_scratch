$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

Write-Host "==> Installing Autonomous MOOC Learning Agent (Windows)..."

$uvCmd = Get-Command uv -ErrorAction SilentlyContinue
if ($uvCmd) {
    if (-not (Test-Path ".venv")) {
        Write-Host "==> Using uv to create Python 3.12 virtual environment..."
        uv venv --python 3.12 .venv
    } else {
        Write-Host "==> Reusing existing .venv virtual environment..."
    }
    uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]"
} else {
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if (-not (Test-Path ".venv")) {
        Write-Host "==> uv not found; falling back to Python venv..."
        if ($pyCmd) {
            py -3 -m venv .venv
        } else {
            python -m venv .venv
        }
    }
    .\.venv\Scripts\python.exe -m pip install --upgrade pip
    .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
}

New-Item -ItemType Directory -Force -Path "data\assets", "data\kb", "logs" | Out-Null

if (-not (Test-Path "config.json")) {
    Copy-Item "config.example.json" "config.json"
    Write-Host "==> Created config.json from config.example.json"
}

if (Test-Path "question_bank\mcu_comm_bank.json") {
    Write-Host "==> Importing bundled starter question bank..."
    .\.venv\Scripts\mooc-agent.exe import-bank question_bank\mcu_comm_bank.json
}

Write-Host "==> Running environment doctor check..."
.\.venv\Scripts\mooc-agent.exe doctor

Write-Host "==> Running unit & security tests..."
.\.venv\Scripts\pytest.exe -q

Write-Host ""
Write-Host "Installation complete!"
Write-Host "Next step: run .\start.ps1 (or double-click start.bat) to launch http://127.0.0.1:8765"

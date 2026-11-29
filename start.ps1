$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

if (-not (Test-Path ".\.venv\Scripts\mooc-agent.exe")) {
    Write-Host "Virtual environment not found. Running .\install.ps1 first..."
    & .\install.ps1
}

$HostAddr = if ($env:MOOC_AGENT_HOST) { $env:MOOC_AGENT_HOST } else { "127.0.0.1" }
$PortNum = if ($env:MOOC_AGENT_PORT) { $env:MOOC_AGENT_PORT } else { "8765" }

Write-Host "============================================================"
Write-Host " Autonomous MOOC Learning Agent (Localhost Only)"
Write-Host " Dashboard & Review UI : http://${HostAddr}:${PortNum}/"
Write-Host " MuJin Config JSON     : http://${HostAddr}:${PortNum}/api/mujin/config"
Write-Host " Health Check          : http://${HostAddr}:${PortNum}/health"
Write-Host "============================================================"

& .\.venv\Scripts\mooc-agent.exe serve --host $HostAddr --port $PortNum

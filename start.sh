#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [ ! -x ".venv/bin/mooc-agent" ]; then
  echo "Virtual environment not found. Running ./install.sh first..."
  ./install.sh
fi

HOST="${MOOC_AGENT_HOST:-127.0.0.1}"
PORT="${MOOC_AGENT_PORT:-8765}"

echo "============================================================"
echo " Autonomous MOOC Learning Agent (Localhost Only)"
echo " Dashboard & Review UI : http://${HOST}:${PORT}/"
echo " MuJin Config JSON     : http://${HOST}:${PORT}/api/mujin/config"
echo " Health Check          : http://${HOST}:${PORT}/health"
echo "============================================================"

exec .venv/bin/mooc-agent serve --host "$HOST" --port "$PORT"

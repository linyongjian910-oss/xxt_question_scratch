#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

echo "==> Installing Autonomous MOOC Learning Agent..."

if command -v uv >/dev/null 2>&1; then
  if [ ! -d ".venv" ]; then
    echo "==> Using uv to create Python 3.12 virtual environment..."
    uv venv --python 3.12 .venv
  else
    echo "==> Reusing existing .venv virtual environment..."
  fi
  uv pip install --python .venv/bin/python -e ".[dev]"
else
  if [ ! -d ".venv" ]; then
    echo "==> uv not found; falling back to python3 -m venv..."
    python3 -m venv .venv
  fi
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -e ".[dev]"
fi

mkdir -p data/assets data/kb logs

if [ ! -f config.json ]; then
  cp config.example.json config.json
  echo "==> Created config.json from config.example.json"
fi

if [ -f "question_bank/mcu_comm_bank.json" ]; then
  echo "==> Importing bundled starter question bank..."
  .venv/bin/mooc-agent import-bank question_bank/mcu_comm_bank.json
fi

echo "==> Running environment doctor check..."
.venv/bin/mooc-agent doctor

echo "==> Running unit & security tests..."
.venv/bin/pytest -q

echo ""
echo "Installation complete!"
echo "Next step: run ./start.sh to start the localhost-only server (http://127.0.0.1:8765)."

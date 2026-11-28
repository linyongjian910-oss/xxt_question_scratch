"""End-to-end live TCP localhost HTTP server integration test."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

FIXTURES = Path(__file__).resolve().parent.parent / "eval" / "fixtures"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_live_localhost_server_end_to_end(tmp_path: Path) -> None:
    port = _free_port()
    env = os.environ.copy()
    env.update(
        {
            "MOOC_AGENT_HOST": "127.0.0.1",
            "MOOC_AGENT_PORT": str(port),
            "MOOC_AGENT_DB_PATH": str(tmp_path / "live.db"),
            "MOOC_AGENT_ASSETS_DIR": str(tmp_path / "assets"),
            "MOOC_AGENT_KB_DIR": str(FIXTURES / "kb_docs"),
            "MOOC_AGENT_LOG_DIR": str(tmp_path / "logs"),
            "MOOC_AGENT_SOLVER_BACKEND": "mock",
        }
    )

    proc = subprocess.Popen(
        [sys.executable, "-m", "mooc_agent.cli", "serve", "--host", "127.0.0.1", "--port", str(port)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        ready = False
        for _ in range(40):
            try:
                r = httpx.get(f"{base}/health", timeout=1.0)
                if r.status_code == 200:
                    ready = True
                    break
            except Exception:
                time.sleep(0.15)
        assert ready, f"Server failed to become healthy on {base}"

        # Dashboard HTML loads
        dash = httpx.get(f"{base}/", timeout=5.0)
        assert dash.status_code == 200
        assert "MOOC Learning Agent" in dash.text

        # Ingest simulated practice page
        html = (FIXTURES / "mock_chaoxing_practice.html").read_text(encoding="utf-8")
        ing = httpx.post(
            f"{base}/api/ingest/html",
            json={"html": html, "base_dir": str(FIXTURES)},
            timeout=10.0,
        )
        assert ing.status_code == 200
        assert ing.json()["inserted"] == 14

        # Index KB
        kb = httpx.post(f"{base}/api/kb/index", timeout=10.0)
        assert kb.status_code == 200
        assert kb.json()["files"] == 3

        # Solve batch via mock backend
        sol = httpx.post(f"{base}/api/solve/batch", json={"only_unsolved": True}, timeout=15.0)
        assert sol.status_code == 200
        assert sol.json()["status"] == "completed"

        # Query MuJin endpoint over real HTTP
        search = httpx.post(
            f"{base}/api/mujin/search",
            json={
                "title": "脉冲编码调制（PCM）的三个基本步骤按先后顺序依次为（ ）。",
                "options": "A. 滤波、调制、解调\nB. 抽样、量化、编码",
                "type": "single",
            },
            timeout=5.0,
        )
        assert search.status_code == 200
        assert search.json()["code"] == 1

        # Exports & MuJin config
        assert httpx.get(f"{base}/api/mujin/config", timeout=5.0).status_code == 200
        assert httpx.get(f"{base}/api/export/markdown", timeout=5.0).status_code == 200
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

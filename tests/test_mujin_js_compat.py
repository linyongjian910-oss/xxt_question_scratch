"""Real JavaScript execution test verifying MuJin/OCS AnswererWrapper handler compatibility."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mooc_agent.config import AppConfig
from mooc_agent.server import create_app
from mooc_agent.solver import MockSolverBackend

FIXTURES = Path(__file__).resolve().parent.parent / "eval" / "fixtures"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_mujin_js_handler_executes_cleanly_in_node(tmp_path: Path) -> None:
    cfg = AppConfig(
        db_path=tmp_path / "js.db",
        assets_dir=tmp_path / "assets",
        kb_dir=FIXTURES / "kb_docs",
        log_dir=tmp_path / "logs",
        solver_backend="mock",
        allow_live_solve_on_search=False,
    )
    html = (FIXTURES / "mock_chaoxing_practice.html").read_text(encoding="utf-8")
    backend = MockSolverBackend(
        answer_lookup={
            "eval_q01": {"answer_items": ["抽样、量化、编码"], "answer_text": "抽样、量化、编码"},
            "eval_q03": {
                "answer_items": ["标准调幅（AM）", "双边带抑制载波（DSB-SC）", "单边带（SSB）"],
                "answer_text": "标准调幅（AM）#双边带抑制载波（DSB-SC）#单边带（SSB）",
            },
        }
    )
    app = create_app(config=cfg, solver_backend=backend)
    client = TestClient(app)

    client.post("/api/ingest/html", json={"html": html, "base_dir": str(FIXTURES)})
    client.post("/api/solve/batch", json={"only_unsolved": True})

    wrapper = client.get("/api/mujin/config").json()[0]
    handler_code = wrapper["handler"]

    # Collect real API responses: single hit, multi-select shuffled hit, and miss
    resp_single = client.post(
        "/api/mujin/search",
        json={"title": "脉冲编码调制（PCM）的三个基本步骤按先后顺序依次为（ ）。", "type": "single"},
    ).json()
    resp_multi = client.post(
        "/api/mujin/search",
        json={
            "title": "以下哪些调制方式可以采用相干解调正确恢复基带信号？",
            "options": "A. 仅包络检波专用码\nB. 单边带（SSB）\nC. 标准调幅（AM）\nD. 双边带抑制载波（DSB-SC）",
            "type": "multiple",
        },
    ).json()
    resp_miss = client.post(
        "/api/mujin/search",
        json={"title": "这是一道题库里完全不存在的冷门题目XYZ123", "type": "single"},
    ).json()

    js_script = f"""
    const handler = (new Function({json.dumps(handler_code)}))();
    const out = {{
      single: handler({json.dumps(resp_single, ensure_ascii=False)}),
      multi: handler({json.dumps(resp_multi, ensure_ascii=False)}),
      miss: handler({json.dumps(resp_miss, ensure_ascii=False)}) === undefined,
    }};
    console.log(JSON.stringify(out));
    """
    proc = subprocess.run(["node", "-e", js_script], capture_output=True, text=True, check=True)
    parsed = json.loads(proc.stdout)

    assert isinstance(parsed["single"], list) and len(parsed["single"]) == 2
    assert parsed["single"][1] == "抽样、量化、编码"

    assert isinstance(parsed["multi"], list) and len(parsed["multi"]) == 2
    assert set(parsed["multi"][1].split("#")) == {
        "标准调幅（AM）",
        "双边带抑制载波（DSB-SC）",
        "单边带（SSB）",
    }
    assert parsed["miss"] is True

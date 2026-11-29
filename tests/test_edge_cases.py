"""Hard edge-case stress tests for real Chaoxing DOM quirks and MuJin query variants."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mooc_agent.config import AppConfig
from mooc_agent.models import AnswerRecord, OptionItem, Question, QuestionType
from mooc_agent.normalize import compute_stem_fingerprint, parse_options_input, strip_question_prefix
from mooc_agent.server import create_app
from mooc_agent.storage import Storage


def test_chaoxing_score_and_type_tags_stripped_consistently() -> None:
    s1 = "1. (单选题, 5.0分) 脉冲编码调制（PCM）的三个基本步骤依次为（ ）。"
    s2 = "脉冲编码调制（PCM）的三个基本步骤依次为（ ）。（5分）"
    s3 = "【单选题 2.5分】脉冲编码调制（PCM）的三个基本步骤依次为（ ）。"
    assert compute_stem_fingerprint(s1) == compute_stem_fingerprint(s2)
    assert compute_stem_fingerprint(s2) == compute_stem_fingerprint(s3)
    assert "5.0分" not in strip_question_prefix(s1)


def test_mujin_options_hash_delimiter_parsing() -> None:
    opts = parse_options_input("A. 2ASK###B. 2FSK###C. 2PSK###D. OOK")
    assert len(opts) == 4
    assert [o.text for o in opts] == ["2ASK", "2FSK", "2PSK", "OOK"]


def test_identical_stem_disambiguated_by_options(tmp_path: Path) -> None:
    """Two different MOOC questions often share generic stems like '下列说法正确的是（ ）。'."""
    cfg = AppConfig(
        db_path=tmp_path / "ambig.db",
        assets_dir=tmp_path / "assets",
        kb_dir=tmp_path / "kb",
        log_dir=tmp_path / "logs",
        solver_backend="mock",
    )
    app = create_app(config=cfg)
    storage: Storage = app.state.storage

    q_a = Question(
        question_type=QuestionType.SINGLE,
        stem="下列说法正确的是（ ）。",
        options=[
            OptionItem(label="A", text="SSB 带宽等于调制信号最高频率 fm"),
            OptionItem(label="B", text="SSB 带宽等于 4 fm"),
        ],
    )
    q_b = Question(
        question_type=QuestionType.SINGLE,
        stem="下列说法正确的是（ ）。",
        options=[
            OptionItem(label="A", text="热噪声功率与带宽无关"),
            OptionItem(label="B", text="匹配滤波器在抽样时刻使输出信噪比最大"),
        ],
    )
    q_a, _ = storage.upsert_question(q_a)
    q_b, _ = storage.upsert_question(q_b)
    storage.save_answer(
        AnswerRecord(
            question_id=q_a.id,
            answer_text="SSB 带宽等于调制信号最高频率 fm",
            answer_items=["SSB 带宽等于调制信号最高频率 fm"],
        )
    )
    storage.save_answer(
        AnswerRecord(
            question_id=q_b.id,
            answer_text="匹配滤波器在抽样时刻使输出信噪比最大",
            answer_items=["匹配滤波器在抽样时刻使输出信噪比最大"],
        )
    )

    client = TestClient(app)
    # Query for q_b with shuffled options and missing type!
    resp = client.post(
        "/api/mujin/search",
        json={
            "title": "下列说法正确的是（ ）。（2.0分）",
            "options": "A. 匹配滤波器在抽样时刻使输出信噪比最大\nB. 热噪声功率与带宽无关",
            "type": "",
        },
    ).json()
    assert resp["code"] == 1
    assert resp["matched_question_id"] == q_b.id
    assert resp["answer"] == "匹配滤波器在抽样时刻使输出信噪比最大"


def test_mujin_search_accepts_form_encoded_and_live_solves_on_miss(tmp_path: Path) -> None:
    """Verify MuJin POST works with form-urlencoded payloads and live-solves when local DB is empty."""
    from mooc_agent.solver import MockSolverBackend

    cfg = AppConfig(
        db_path=tmp_path / "live_search.db",
        assets_dir=tmp_path / "assets",
        kb_dir=tmp_path / "kb",
        log_dir=tmp_path / "logs",
        solver_backend="mock",
        allow_live_solve_on_search=True,
    )
    app = create_app(config=cfg, solver_backend=MockSolverBackend())
    client = TestClient(app)

    # Local DB starts completely empty; send form-urlencoded POST just like some OCS/MuJin versions!
    resp = client.post(
        "/api/mujin/search",
        data={
            "title": "在AWGN信道中，信道容量公式是？",
            "options": "A. C = B log2(1 + S/N)\nB. C = 2B",
            "type": "single",
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 1
    assert body["answer"] == "C = B log2(1 + S/N)"

    # Question must now be persisted in DB and cached on second call
    resp2 = client.post(
        "/api/mujin/search",
        json={
            "title": "在AWGN信道中，信道容量公式是？",
            "options": "A. C = B log2(1 + S/N)\nB. C = 2B",
            "type": "single",
        },
    ).json()
    assert resp2["code"] == 1
    assert resp2["cache_hit"] is True


def test_ingest_auto_solve_and_inline_image_ssrf_guard(tmp_path: Path) -> None:
    from mooc_agent.extractor import _is_safe_public_url, extract_and_localize_inline_images
    from mooc_agent.solver import MockSolverBackend

    # SSRF guard must reject localhost and private IPs
    assert _is_safe_public_url("http://127.0.0.1:8765/secret.png") is False
    assert _is_safe_public_url("http://localhost/test.png") is False
    assert _is_safe_public_url("file:///etc/passwd") is False

    # Base64 inline image in MuJin title is localized automatically
    tiny_gif = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
    cleaned, assets = extract_and_localize_inline_images(
        f'观察电路图 <img src="{tiny_gif}" /> 计算截止频率', tmp_path / "assets"
    )
    assert "[图]" in cleaned
    assert len(assets) == 1
    assert assets[0].local_path and Path(assets[0].local_path).is_file()

    # auto_solve=True triggers background solving automatically on ingest
    cfg = AppConfig(
        db_path=tmp_path / "auto.db",
        assets_dir=tmp_path / "assets",
        kb_dir=tmp_path / "kb",
        log_dir=tmp_path / "logs",
        solver_backend="mock",
    )
    app = create_app(config=cfg, solver_backend=MockSolverBackend())
    client = TestClient(app)
    html = (
        '<div id="question999"><div class="mark_name">1. 如图所示电路 <img src="'
        + tiny_gif
        + '" /> 截止频率为？</div><div class="stem_answer"><div class="answerBg">A. 1 kHz</div><div class="answerBg">B. 10 kHz</div></div></div>'
    )
    res = client.post("/api/ingest/html", json={"html": html, "auto_solve": True}).json()
    assert res["inserted"] == 1
    assert res["auto_solve_triggered"] is True
    # TestClient runs FastAPI BackgroundTasks synchronously before returning
    items = client.get("/api/questions").json()
    assert len(items) == 1
    assert items[0]["answer"] is not None
    assert len(items[0]["question"]["images"]) == 1


def test_fuzzy_search_does_not_confuse_pc_and_sp_registers(tmp_path: Path) -> None:
    """Regression test: 'PC' vs 'SP' questions with different options must NOT collide via fuzzy match."""
    cfg = AppConfig(
        db_path=tmp_path / "pc_sp.db",
        assets_dir=tmp_path / "assets",
        kb_dir=tmp_path / "kb",
        log_dir=tmp_path / "logs",
        solver_backend="mock",
        allow_live_solve_on_search=False,
    )
    app = create_app(config=cfg)
    storage: Storage = app.state.storage
    q_pc, _ = storage.upsert_question(
        Question(
            question_type=QuestionType.SINGLE,
            stem="关于特殊功能寄存器PC的值说法正确的是？",
            options=[
                OptionItem(label="A", text="该寄存器存储需要取指令的地址"),
                OptionItem(label="B", text="该寄存器始终为0"),
            ],
        )
    )
    storage.save_answer(
        AnswerRecord(
            question_id=q_pc.id,
            answer_text="该寄存器存储需要取指令的地址",
            answer_items=["该寄存器存储需要取指令的地址"],
        )
    )

    client = TestClient(app)
    resp = client.post(
        "/api/mujin/search",
        json={
            "title": "关于特殊功能寄存器SP的值说法正确的是？",
            "options": "A. 指向堆栈栈顶地址\nB. 存储乘法结果",
            "type": "single",
        },
    ).json()
    assert resp["code"] == 0, f"Must not falsely match PC question for SP query: {resp}"




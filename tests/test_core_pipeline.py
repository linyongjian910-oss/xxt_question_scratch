"""Core pipeline unit and integration tests for MOOC Learning Agent."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from mooc_agent.config import AppConfig
from mooc_agent.extractor import extract_questions_from_html
from mooc_agent.kb import LocalKnowledgeBase
from mooc_agent.matcher import match_answer_to_options, normalize_judgement
from mooc_agent.models import AnswerRecord, OptionItem, QuestionType
from mooc_agent.server import create_app
from mooc_agent.solver import BatchSolverService, MockSolverBackend
from mooc_agent.storage import Storage

FIXTURES = Path(__file__).resolve().parent.parent / "eval" / "fixtures"


def test_judgement_normalization() -> None:
    for pos in ("对", "正确", "True", "√", "是"):
        assert normalize_judgement(pos) == "正确"
    for neg in ("错", "错误", "False", "×", "否"):
        assert normalize_judgement(neg) == "错误"


def test_shuffled_option_matching_for_multiple_choice() -> None:
    ans = AnswerRecord(
        question_id="q1",
        answer_text="标准调幅（AM）#单边带（SSB）",
        answer_items=["标准调幅（AM）", "单边带（SSB）"],
        answer_labels=["A", "C"],
    )
    shuffled = [
        OptionItem(label="A", text="干扰选项"),
        OptionItem(label="B", text="单边带（SSB）"),
        OptionItem(label="C", text="标准调幅（AM）"),
    ]
    formatted, labels, score = match_answer_to_options(ans, QuestionType.MULTIPLE, shuffled)
    assert set(formatted.split("#")) == {"标准调幅（AM）", "单边带（SSB）"}
    assert set(labels) == {"B", "C"}
    assert score >= 0.99


def test_extractor_handles_math_images_dedup_and_incomplete(tmp_path: Path) -> None:
    html = (FIXTURES / "mock_chaoxing_practice.html").read_text(encoding="utf-8")
    qs = extract_questions_from_html(html, assets_dir=tmp_path / "assets", base_dir=FIXTURES)
    assert len(qs) == 15

    by_sid = {q.source.source_question_id: q for q in qs}
    assert by_sid["eval_q01"].question_type == QuestionType.SINGLE
    assert by_sid["eval_q03"].question_type == QuestionType.MULTIPLE
    assert by_sid["eval_q05"].question_type == QuestionType.JUDGEMENT
    assert by_sid["eval_q07"].question_type == QuestionType.COMPLETION
    assert by_sid["eval_q09"].question_type == QuestionType.CALCULATION
    assert len(by_sid["eval_q09"].formulas) >= 2
    assert len(by_sid["eval_q11"].images) >= 1
    assert any(img.local_path and Path(img.local_path).is_file() for img in by_sid["eval_q11"].images)
    assert by_sid["eval_q14_incomplete"].is_incomplete is True
    assert by_sid["eval_q15_broken"].is_incomplete is True

    # Option-order-invariant deduplication: eval_q13_dup must share fingerprint with eval_q01
    assert by_sid["eval_q01"].fingerprint == by_sid["eval_q13_dup"].fingerprint


def test_mujin_api_cache_invalidation_on_review_edit(tmp_path: Path) -> None:
    cfg = AppConfig(
        db_path=tmp_path / "test.db",
        assets_dir=tmp_path / "assets",
        kb_dir=FIXTURES / "kb_docs",
        log_dir=tmp_path / "logs",
        solver_backend="mock",
    )
    html = (FIXTURES / "mock_chaoxing_practice.html").read_text(encoding="utf-8")
    backend = MockSolverBackend(
        answer_lookup={
            "eval_q01": {"answer_items": ["抽样、量化、编码"], "answer_text": "抽样、量化、编码"}
        }
    )
    app = create_app(config=cfg, solver_backend=backend)
    client = TestClient(app)

    client.post("/api/ingest/html", json={"html": html, "base_dir": str(FIXTURES)})
    client.post("/api/solve/batch", json={"only_unsolved": True})

    q_payload = {
        "title": "脉冲编码调制（PCM）的三个基本步骤按先后顺序依次为（ ）。",
        "options": "A. 滤波、调制、解调\nB. 抽样、量化、编码\nC. 编码、抽样、量化",
        "type": "single",
    }
    r1 = client.post("/api/mujin/search", json=q_payload).json()
    assert r1["code"] == 1
    assert r1["answer"] == "抽样、量化、编码"
    assert r1["cache_hit"] is False

    # Second identical call hits cache
    r2 = client.post("/api/mujin/search", json=q_payload).json()
    assert r2["code"] == 1
    assert r2["cache_hit"] is True

    # GET endpoint also works for MuJin GET configurations
    r_get = client.get("/api/mujin/search", params=q_payload).json()
    assert r_get["code"] == 1
    assert r_get["answer"] == "抽样、量化、编码"

    # Editing answer via review endpoint must invalidate cache
    qid = r1["matched_question_id"]
    client.patch(
        f"/api/questions/{qid}/review",
        json={"answer_text": "抽样、量化、编码", "review_status": "approved"},
    )
    r3 = client.post("/api/mujin/search", json=q_payload).json()
    assert r3["cache_hit"] is False
    assert r3["review_status"] == "approved"


def test_kb_indexes_md_pptx_and_pdf(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "kb.db")
    kb = LocalKnowledgeBase(storage)
    res = kb.index_directory(FIXTURES / "kb_docs")
    assert res["files"] == 3
    assert res["chunks"] >= 3

    md_hits = kb.search("香农公式 AWGN 信道容量", top_k=3)
    assert any("comm_principles_notes.md" in c.title for c in md_hits)

    pptx_hits = kb.search("OFDM 循环前缀 匹配滤波器", top_k=3)
    assert any("digital_comm_slides.pptx" in c.title for c in pptx_hits)

    pdf_hits = kb.search("Hamming code CRC error detection", top_k=3)
    assert any("channel_coding_summary.pdf" in c.title for c in pdf_hits)


def test_import_bank_cli_loads_bundled_question_bank(tmp_path: Path) -> None:
    from mooc_agent.cli import main as cli_main

    bank_file = Path(__file__).resolve().parent.parent / "question_bank" / "mcu_comm_bank.json"
    assert bank_file.is_file()
    cfg_file = tmp_path / "cfg.json"
    db_file = tmp_path / "imported.db"
    cfg_file.write_text(
        f'{{"host":"127.0.0.1","db_path":"{db_file}","assets_dir":"{tmp_path / "a"}","kb_dir":"{tmp_path / "k"}","log_dir":"{tmp_path / "l"}"}}',
        encoding="utf-8",
    )
    rc = cli_main(["--config", str(cfg_file), "import-bank", str(bank_file)])
    assert rc == 0
    st = Storage(db_file)
    stats = st.stats()
    assert stats["questions"] >= 30
    assert stats["answered"] >= 30


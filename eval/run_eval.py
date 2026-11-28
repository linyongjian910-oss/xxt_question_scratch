"""Automated Evaluation Harness for Autonomous MOOC Learning Agent.

Covers all 10 required test categories and 7 core metrics:
1. Extraction completeness rate (题目提取完整率)
2. Question type recognition accuracy (题型识别准确率)
3. Answer accuracy (答案正确率)
4. Answer matching accuracy (答案匹配准确率, including shuffled options & MuJin # format)
5. Cache hit rate (缓存命中率)
6. Runtime latency (运行耗时)
7. Recovery / resilience rate (恢复能力: network timeout, malformed JSON, partial batch failure, checkpoint resume)
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from mooc_agent.config import AppConfig  # noqa: E402
from mooc_agent.extractor import extract_questions_from_html  # noqa: E402
from mooc_agent.kb import LocalKnowledgeBase  # noqa: E402
from mooc_agent.matcher import normalize_judgement  # noqa: E402
from mooc_agent.models import QuestionType, SourceInfo  # noqa: E402
from mooc_agent.normalize import normalize_loose, text_similarity  # noqa: E402
from mooc_agent.server import create_app  # noqa: E402
from mooc_agent.solver import (  # noqa: E402
    AgyCLIBackend,
    BatchSolverService,
    MockSolverBackend,
)
from mooc_agent.storage import Storage  # noqa: E402


def _compare_answer(pred: str, ref_item: dict[str, Any]) -> bool:
    """Strict, fair comparison against trusted ground-truth reference answers."""
    qtype = ref_item["expected_type"]
    pred = (pred or "").strip()
    if not pred:
        return False

    if qtype == "judgement":
        return normalize_judgement(pred) == normalize_judgement(ref_item["reference_answer"])

    if qtype == "multiple":
        pred_parts = {normalize_loose(p) for p in pred.split("#") if p.strip()}
        ref_parts = {normalize_loose(p) for p in ref_item["reference_items"] if p.strip()}
        return pred_parts == ref_parts

    if qtype in {"completion", "calculation"}:
        accepted = ref_item.get("accepted_answers") or [ref_item["reference_answer"]]
        pred_norm = normalize_loose(pred)
        return any(pred_norm == normalize_loose(acc) for acc in accepted)

    # Single choice
    ref_norm = normalize_loose(ref_item["reference_answer"])
    pred_norm = normalize_loose(pred)
    return pred_norm == ref_norm or text_similarity(pred, ref_item["reference_answer"]) >= 0.90


def _compare_mujin_match(returned: str, expected: str, qtype: str) -> bool:
    if qtype == "multiple":
        r_set = {normalize_loose(p) for p in returned.split("#") if p.strip()}
        e_set = {normalize_loose(p) for p in expected.split("#") if p.strip()}
        return r_set == e_set
    if qtype == "judgement":
        return normalize_judgement(returned) == normalize_judgement(expected)
    return normalize_loose(returned) == normalize_loose(expected)


def run_resilience_suite(tmpdir: Path, practice_html: str, fixtures_dir: Path) -> dict[str, Any]:
    """Run fault-injection scenarios: timeout retry, malformed JSON retry, batch isolation, checkpoint resume."""
    checks: dict[str, bool] = {}
    details: dict[str, Any] = {}

    # Extract 4 clean questions for fault tests
    all_qs = extract_questions_from_html(
        practice_html,
        source=SourceInfo(course_name="通信原理"),
        assets_dir=tmpdir / "res_assets",
        base_dir=fixtures_dir,
    )
    sample_qs = [q for q in all_qs if not q.is_incomplete][:4]
    lookup = {
        q.id: {"answer_items": [q.options[0].text] if q.options else ["42"], "answer_text": q.options[0].text if q.options else "42"}
        for q in sample_qs
    }

    # Scenario 1: Transient network timeout (2 consecutive failures, then success)
    st1 = Storage(tmpdir / "res1.db")
    st1.upsert_questions(sample_qs)
    kb1 = LocalKnowledgeBase(st1)
    b1 = MockSolverBackend(answer_lookup=lookup, fail_first_n_calls=2)
    r1 = BatchSolverService(st1, kb1, b1, batch_size=4, max_retries=2).solve_questions(sample_qs)
    checks["transient_timeout_recovery"] = r1["status"] == "completed" and r1["completed_total"] == 4
    details["transient_timeout_recovery"] = r1

    # Scenario 2: Malformed JSON output (fails once, recovers on retry)
    st2 = Storage(tmpdir / "res2.db")
    st2.upsert_questions(sample_qs)
    kb2 = LocalKnowledgeBase(st2)
    b2 = MockSolverBackend(answer_lookup=lookup, malformed_once=True)
    r2 = BatchSolverService(st2, kb2, b2, batch_size=4, max_retries=2).solve_questions(sample_qs)
    checks["malformed_json_recovery"] = r2["status"] == "completed" and r2["completed_total"] == 4
    details["malformed_json_recovery"] = r2

    # Scenario 3: Partial batch failure isolation (1 toxic question fails, 3 others recover via split!)
    st3 = Storage(tmpdir / "res3.db")
    st3.upsert_questions(sample_qs)
    kb3 = LocalKnowledgeBase(st3)
    toxic_id = sample_qs[1].id
    b3 = MockSolverBackend(answer_lookup=lookup, fail_question_ids={toxic_id})
    r3 = BatchSolverService(st3, kb3, b3, batch_size=4, max_retries=1).solve_questions(
        sample_qs, job_id="job_resume_test"
    )
    checks["partial_batch_isolation"] = (
        r3["status"] == "partial_failure"
        and r3["completed_total"] == 3
        and r3["failed_ids"] == [toxic_id]
    )
    details["partial_batch_isolation"] = r3

    # Scenario 4: Checkpoint resume (断点续传) on same job_id after fixing toxic failure
    b4 = MockSolverBackend(answer_lookup=lookup)
    r4 = BatchSolverService(st3, kb3, b4, batch_size=4, max_retries=1).solve_questions(
        sample_qs, job_id="job_resume_test"
    )
    checks["checkpoint_resume"] = (
        r4["status"] == "completed"
        and r4["solved_now"] == 1
        and r4["completed_total"] == 4
        and b4.call_count == 1
    )
    details["checkpoint_resume"] = r4

    passed = sum(1 for v in checks.values() if v)
    return {
        "recovery_rate": round(passed / len(checks), 4),
        "passed": passed,
        "total": len(checks),
        "checks": checks,
        "details": details,
    }


def run_evaluation(mode: str = "mock", agy_model: str = "gemini-3.8-flash-medium") -> dict[str, Any]:
    fixtures_dir = ROOT / "eval" / "fixtures"
    dataset = json.loads((ROOT / "eval" / "dataset.json").read_text(encoding="utf-8"))
    practice_html = (fixtures_dir / "mock_chaoxing_practice.html").read_text(encoding="utf-8")
    shuffled_html = (fixtures_dir / "mock_chaoxing_shuffled.html").read_text(encoding="utf-8")
    ref_by_source_id = {item["source_id"]: item for item in dataset["questions"]}

    with tempfile.TemporaryDirectory(prefix="mooc_eval_") as tmp:
        tmpdir = Path(tmp)
        cfg = AppConfig(
            host="127.0.0.1",
            port=8765,
            db_path=tmpdir / "eval.db",
            assets_dir=tmpdir / "assets",
            kb_dir=fixtures_dir / "kb_docs",
            log_dir=tmpdir / "logs",
            solver_backend=mode,
            agy_model=agy_model,
            agy_batch_size=6,
            agy_max_concurrency=3,
            agy_timeout_seconds=120,
            agy_max_retries=2,
            kb_top_k=3,
        )

        # Build backend
        if mode == "agy":
            agy_bin = cfg.resolved_agy_bin()
            if not agy_bin:
                raise RuntimeError("AGY CLI binary not found for --mode agy")
            backend = AgyCLIBackend(agy_bin=agy_bin, model=agy_model, timeout_seconds=120)
        else:
            # In mock mode, supply deterministic reference answers (simulating ideal LLM)
            mock_lookup = {
                sid: {
                    "answer_items": item.get("reference_items", []),
                    "answer_text": item.get("reference_answer", ""),
                    "explanation": item.get("explanation", ""),
                    "confidence": 0.95,
                    "needs_review": bool(item.get("expect_incomplete", False)),
                }
                for sid, item in ref_by_source_id.items()
            }
            backend = MockSolverBackend(answer_lookup=mock_lookup)

        app = create_app(config=cfg, solver_backend=backend)
        client = TestClient(app)

        # ---- 1. Extraction & Deduplication Evaluation ----
        t_ext0 = time.perf_counter()
        ingest_resp = client.post(
            "/api/ingest/html",
            json={
                "html": practice_html,
                "source": {"platform": "chaoxing", "course_name": "通信原理", "chapter_name": "第3章"},
                "base_dir": str(fixtures_dir),
            },
        )
        assert ingest_resp.status_code == 200, ingest_resp.text
        ingest_data = ingest_resp.json()
        extract_ms = round((time.perf_counter() - t_ext0) * 1000, 2)

        # Also ingest shuffled page to verify option-order-invariant dedup (should insert 0!)
        shuf_resp = client.post(
            "/api/ingest/html",
            json={
                "html": shuffled_html,
                "source": {"platform": "chaoxing", "course_name": "通信原理", "chapter_name": "复测"},
                "base_dir": str(fixtures_dir),
            },
        )
        assert shuf_resp.status_code == 200, shuf_resp.text
        shuf_data = shuf_resp.json()

        stored_items = client.get("/api/questions").json()
        stored_by_sid = {
            it["question"]["source"]["source_question_id"]: it["question"]
            for it in stored_items
        }

        # Extraction completeness checks
        exp_ext = dataset["expected_extraction"]
        ext_checks: list[tuple[str, bool]] = []
        ext_checks.append(("raw_block_count", ingest_data["total"] == exp_ext["total_raw_blocks"]))
        ext_checks.append(("dedup_same_page", ingest_data["inserted"] == exp_ext["unique_after_dedup"]))
        ext_checks.append(("dedup_shuffled_page", shuf_data["inserted"] == 0 and shuf_data["deduped"] == 4))

        formulas_count = sum(1 for it in stored_items if len(it["question"]["formulas"]) > 0)
        images_localized = sum(
            1
            for it in stored_items
            for img in it["question"]["images"]
            if img.get("local_path") and Path(img["local_path"]).is_file()
        )
        ext_checks.append(("formulas_preserved", formulas_count >= exp_ext["with_formulas_min"]))
        ext_checks.append(("images_localized", images_localized >= exp_ext["with_images_min"]))

        # Per-question structural completeness & type accuracy
        type_correct = 0
        type_total = 0
        incomplete_flags_correct = 0
        incomplete_flags_total = 0
        extraction_failures: list[str] = []

        for sid, ref in ref_by_source_id.items():
            q = stored_by_sid.get(sid)
            if q is None:
                extraction_failures.append(f"Missing question {sid}")
                ext_checks.append((f"present:{sid}", False))
                continue
            ext_checks.append((f"present:{sid}", True))

            type_total += 1
            if q["question_type"] == ref["expected_type"]:
                type_correct += 1
            else:
                extraction_failures.append(
                    f"Type mismatch {sid}: got {q['question_type']}, expected {ref['expected_type']}"
                )

            incomplete_flags_total += 1
            expect_inc = bool(ref.get("expect_incomplete", False))
            if bool(q["is_incomplete"]) == expect_inc:
                incomplete_flags_correct += 1
            else:
                extraction_failures.append(
                    f"Incomplete flag mismatch {sid}: got {q['is_incomplete']}, expected {expect_inc}"
                )

            if not expect_inc:
                has_stem = len(q["stem"]) >= 5
                has_opts = True
                if ref["expected_type"] in {"single", "multiple", "judgement"}:
                    has_opts = len(q["options"]) >= 2
                ext_checks.append((f"fields:{sid}", has_stem and has_opts))
                if not (has_stem and has_opts):
                    extraction_failures.append(f"Missing stem/options for {sid}")

        extraction_completeness = round(
            sum(1 for _, ok in ext_checks if ok) / max(1, len(ext_checks)), 4
        )
        type_accuracy = round(type_correct / max(1, type_total), 4)
        incomplete_detection_accuracy = round(
            incomplete_flags_correct / max(1, incomplete_flags_total), 4
        )

        # ---- 2. Local KB Indexing & Retrieval ----
        t_kb0 = time.perf_counter()
        kb_res = client.post("/api/kb/index").json()
        kb_ms = round((time.perf_counter() - t_kb0) * 1000, 2)
        kb_probe = client.get("/api/kb/search", params={"q": "香农公式 信道容量 AWGN", "top_k": 3}).json()
        kb_pptx_probe = client.get("/api/kb/search", params={"q": "OFDM 循环前缀 匹配滤波器", "top_k": 3}).json()
        kb_pdf_probe = client.get("/api/kb/search", params={"q": "Hamming code CRC error detection", "top_k": 3}).json()

        # ---- 3. Batch Solving ----
        t_solve0 = time.perf_counter()
        solve_res = client.post("/api/solve/batch", json={"only_unsolved": True}).json()
        solve_seconds = round(time.perf_counter() - t_solve0, 3)

        after_items = client.get("/api/questions").json()
        after_by_sid = {it["question"]["source"]["source_question_id"]: it for it in after_items}

        ans_correct = 0
        ans_total = 0
        answer_details: list[dict[str, Any]] = []
        for sid, ref in ref_by_source_id.items():
            if ref.get("expect_incomplete"):
                # Verify incomplete questions were flagged needs_review!
                it = after_by_sid.get(sid)
                flagged = bool(it and it["answer"] and it["answer"]["needs_review"])
                answer_details.append({"source_id": sid, "category": "incomplete", "needs_review_flagged": flagged})
                continue
            ans_total += 1
            it = after_by_sid.get(sid)
            pred_text = it["answer"]["answer_text"] if (it and it["answer"]) else ""
            ok = _compare_answer(pred_text, ref)
            if ok:
                ans_correct += 1
            answer_details.append(
                {
                    "source_id": sid,
                    "category": ref["category"],
                    "predicted": pred_text,
                    "expected": ref["reference_answer"],
                    "correct": ok,
                    "confidence": it["answer"]["confidence"] if (it and it["answer"]) else 0.0,
                }
            )
        answer_accuracy = round(ans_correct / max(1, ans_total), 4)

        # ---- 4. MuJin Answer Matching & Shuffled Options & Cache Hit Rate ----
        match_queries: list[dict[str, Any]] = []
        for sid, ref in ref_by_source_id.items():
            if ref.get("expect_incomplete"):
                continue
            q = stored_by_sid[sid]
            # Query 1: shuffled options if available, else raw stem with noisy spacing
            if ref.get("shuffled_options"):
                match_queries.append(
                    {
                        "source_id": sid,
                        "variant": "shuffled_options",
                        "payload": {
                            "title": f"  {q['stem']}  ",
                            "options": "\n".join(ref["shuffled_options"]),
                            "type": ref["expected_type"],
                        },
                        "expected": ref["expected_shuffled_answer"],
                        "qtype": ref["expected_type"],
                    }
                )
            else:
                match_queries.append(
                    {
                        "source_id": sid,
                        "variant": "direct_query",
                        "payload": {
                            "title": q["stem"],
                            "options": "",
                            "type": ref["expected_type"],
                        },
                        "expected": ref["reference_answer"],
                        "qtype": ref["expected_type"],
                    }
                )

        # Pass 1 (cold search)
        match_correct = 0
        match_failures: list[dict[str, Any]] = []
        t_cold0 = time.perf_counter()
        for mq in match_queries:
            resp = client.post("/api/mujin/search", json=mq["payload"]).json()
            returned = resp.get("answer", "")
            ok = resp.get("code") == 1 and _compare_mujin_match(returned, mq["expected"], mq["qtype"])
            # For completion/calculation allow accepted_answers
            if not ok and mq["qtype"] in {"completion", "calculation"}:
                ok = resp.get("code") == 1 and _compare_answer(returned, ref_by_source_id[mq["source_id"]])
            if ok:
                match_correct += 1
            else:
                match_failures.append(
                    {
                        "source_id": mq["source_id"],
                        "variant": mq["variant"],
                        "returned": returned,
                        "expected": mq["expected"],
                        "code": resp.get("code"),
                    }
                )
        cold_search_ms = round((time.perf_counter() - t_cold0) * 1000 / max(1, len(match_queries)), 2)
        answer_matching_accuracy = round(match_correct / max(1, len(match_queries)), 4)

        # Pass 2 (warm cache search)
        cache_hits = 0
        t_warm0 = time.perf_counter()
        for mq in match_queries:
            resp = client.post("/api/mujin/search", json=mq["payload"]).json()
            if resp.get("cache_hit") is True and resp.get("code") == 1:
                cache_hits += 1
        warm_search_ms = round((time.perf_counter() - t_warm0) * 1000 / max(1, len(match_queries)), 2)
        cache_hit_rate = round(cache_hits / max(1, len(match_queries)), 4)

        # ---- 5. Export & Review Integration Check ----
        review_ok = False
        first_qid = stored_by_sid["eval_q01"]["id"]
        rev_resp = client.patch(
            f"/api/questions/{first_qid}/review",
            json={"answer_text": "抽样、量化、编码", "review_status": "approved"},
        )
        review_ok = rev_resp.status_code == 200 and rev_resp.json()["review_status"] == "approved"
        export_ok = (
            client.get("/api/export/json").status_code == 200
            and client.get("/api/export/markdown").status_code == 200
            and client.get("/api/export/csv").status_code == 200
            and client.get("/api/mujin/config").status_code == 200
        )

        # ---- 6. Fault-Injection & Recovery Suite ----
        resilience = run_resilience_suite(tmpdir, practice_html, fixtures_dir)

        report = {
            "mode": mode,
            "model": agy_model if mode == "agy" else "mock-deterministic-v1",
            "metrics": {
                "extraction_completeness_rate": extraction_completeness,
                "question_type_accuracy": type_accuracy,
                "incomplete_detection_accuracy": incomplete_detection_accuracy,
                "answer_accuracy": answer_accuracy,
                "answer_matching_accuracy": answer_matching_accuracy,
                "cache_hit_rate": cache_hit_rate,
                "recovery_rate": resilience["recovery_rate"],
            },
            "latency": {
                "extract_ms": extract_ms,
                "kb_index_ms": kb_ms,
                "batch_solve_seconds": solve_seconds,
                "mujin_cold_avg_ms": cold_search_ms,
                "mujin_warm_avg_ms": warm_search_ms,
            },
            "kb_checks": {
                "files_indexed": kb_res["files"],
                "chunks_indexed": kb_res["chunks"],
                "md_hit": len(kb_probe) > 0,
                "pptx_hit": any("pptx" in c["title"] for c in kb_pptx_probe),
                "pdf_hit": any("pdf" in c["title"] for c in kb_pdf_probe),
            },
            "integration_checks": {
                "review_workflow_ok": review_ok,
                "exports_and_mujin_config_ok": export_ok,
                "dedup_same_page_ok": ingest_data["inserted"] == exp_ext["unique_after_dedup"],
                "dedup_shuffled_page_ok": shuf_data["inserted"] == 0,
            },
            "extraction_failures": extraction_failures,
            "answer_details": answer_details,
            "match_failures": match_failures,
            "resilience": resilience["checks"],
            "solve_summary": solve_res,
        }
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Autonomous MOOC Learning Agent Evaluation Harness")
    parser.add_argument("--mode", choices=["mock", "agy"], default="mock")
    parser.add_argument("--model", default="gemini-3.8-flash-medium")
    parser.add_argument("--out", default=None, help="Optional path to save JSON report")
    args = parser.parse_args()

    report = run_evaluation(mode=args.mode, agy_model=args.model)
    out_str = json.dumps(report, ensure_ascii=False, indent=2)
    print(out_str)
    if args.out:
        Path(args.out).write_text(out_str, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

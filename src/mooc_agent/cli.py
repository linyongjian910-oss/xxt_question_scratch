"""CLI entrypoint for Autonomous MOOC Learning Agent."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import uvicorn

from .config import load_config
from .exporter import export_csv, export_json, export_markdown, generate_mujin_config
from .extractor import extract_questions_from_html
from .kb import LocalKnowledgeBase
from .logging_utils import setup_logging
from .models import AnswerRecord, Question, SourceInfo
from .normalize import populate_fingerprints
from .server import create_app
from .solver import BatchSolverService, create_solver_backend
from .storage import Storage


def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    agy_bin = cfg.resolved_agy_bin()
    report = {
        "host": cfg.host,
        "port": cfg.port,
        "db_path": str(cfg.db_path),
        "kb_dir": str(cfg.kb_dir),
        "solver_backend": cfg.solver_backend,
        "agy_bin": agy_bin,
        "agy_ready": bool(agy_bin),
        "agy_model": cfg.agy_model,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if args.host:
        cfg = cfg.model_copy(update={"host": args.host})
        # Re-validate strict localhost policy
        cfg = type(cfg).model_validate(cfg.model_dump())
    if args.port:
        cfg = cfg.model_copy(update={"port": args.port})
    app = create_app(cfg)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    cfg.ensure_directories()
    setup_logging(cfg.log_dir)
    storage = Storage(cfg.db_path)

    html_path = Path(args.html_file).resolve()
    if not html_path.is_file():
        print(f"File not found: {html_path}", file=sys.stderr)
        return 1
    html = html_path.read_text(encoding="utf-8", errors="ignore")
    src = SourceInfo(
        course_name=args.course or "",
        chapter_name=args.chapter or "",
        page_url=f"file://{html_path}",
    )
    questions = extract_questions_from_html(
        html, source=src, assets_dir=cfg.assets_dir, base_dir=html_path.parent
    )
    res = storage.upsert_questions(questions)
    summary = {
        "file": str(html_path),
        "total_extracted": res["total"],
        "inserted": res["inserted"],
        "deduped": res["deduped"],
        "incomplete": sum(1 for q in res["questions"] if q.is_incomplete),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_kb_index(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    cfg.ensure_directories()
    storage = Storage(cfg.db_path)
    kb = LocalKnowledgeBase(storage)
    target = Path(args.dir) if args.dir else cfg.kb_dir
    res = kb.index_directory(target)
    hist = kb.index_answered_history()
    print(json.dumps({**res, "history_chunks": hist}, ensure_ascii=False, indent=2))
    return 0


def cmd_solve(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if args.backend:
        cfg = cfg.model_copy(update={"solver_backend": args.backend})
    if args.model:
        cfg = cfg.model_copy(update={"agy_model": args.model})
    cfg.ensure_directories()
    setup_logging(cfg.log_dir)
    storage = Storage(cfg.db_path)
    kb = LocalKnowledgeBase(storage)
    backend = create_solver_backend(cfg)
    service = BatchSolverService(
        storage=storage,
        kb=kb,
        backend=backend,
        batch_size=args.batch_size or cfg.agy_batch_size,
        max_retries=cfg.agy_max_retries,
        kb_top_k=cfg.kb_top_k,
        max_concurrency=cfg.agy_max_concurrency,
    )
    items = storage.list_questions(only_unsolved=not args.all)
    questions = [it.question for it in items]
    res = service.solve_questions(questions, job_id=args.job_id)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["failed_count"] == 0 else 2


def cmd_import_bank(args: argparse.Namespace) -> int:
    """Import an exported JSON question bank (questions + answers) into local SQLite storage."""
    cfg = load_config(args.config)
    cfg.ensure_directories()
    setup_logging(cfg.log_dir)
    storage = Storage(cfg.db_path)

    bank_path = Path(args.bank_file).resolve()
    if not bank_path.is_file():
        print(f"File not found: {bank_path}", file=sys.stderr)
        return 1

    raw = json.loads(bank_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        print("Invalid question bank JSON: expected a top-level array.", file=sys.stderr)
        return 1

    inserted_q = 0
    deduped_q = 0
    imported_a = 0
    for entry in raw:
        if not isinstance(entry, dict) or "question" not in entry:
            continue
        q = populate_fingerprints(Question.model_validate(entry["question"]))
        stored_q, is_new = storage.upsert_question(q)
        if is_new:
            inserted_q += 1
        else:
            deduped_q += 1
        ans_raw = entry.get("answer")
        if isinstance(ans_raw, dict) and (ans_raw.get("answer_text") or "").strip():
            ans = AnswerRecord.model_validate({**ans_raw, "question_id": stored_q.id})
            if args.overwrite_answers or storage.get_answer(stored_q.id) is None:
                storage.save_answer(ans)
                imported_a += 1

    print(
        json.dumps(
            {
                "file": str(bank_path),
                "questions_inserted": inserted_q,
                "questions_deduped": deduped_q,
                "answers_imported": imported_a,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    storage = Storage(cfg.db_path)
    items = storage.list_questions(limit=5000)
    fmt = args.format.lower()
    if fmt == "json":
        content = export_json(items)
    elif fmt in {"md", "markdown"}:
        content = export_markdown(items)
    elif fmt == "csv":
        content = export_csv(items)
    elif fmt == "mujin":
        content = json.dumps(generate_mujin_config(cfg.host, cfg.port), ensure_ascii=False, indent=2)
    else:
        print(f"Unsupported format: {fmt}", file=sys.stderr)
        return 1

    if args.output:
        Path(args.output).write_text(content, encoding="utf-8")
        print(f"Exported {len(items)} items to {args.output}")
    else:
        print(content)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mooc-agent", description="Autonomous MOOC Learning Agent CLI")
    parser.add_argument("--config", help="Path to config.json", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check local environment & AGY CLI availability")
    p_doc.set_defaults(func=cmd_doctor)

    p_srv = sub.add_parser("serve", help="Start localhost HTTP server & review Web UI")
    p_srv.add_argument("--host", default=None, help="Must be localhost / 127.0.0.1")
    p_srv.add_argument("--port", type=int, default=None)
    p_srv.set_defaults(func=cmd_serve)

    p_ing = sub.add_parser("ingest", help="Extract & store questions from a local practice HTML file")
    p_ing.add_argument("html_file", help="Path to saved Chaoxing practice HTML")
    p_ing.add_argument("--course", default="", help="Course name metadata")
    p_ing.add_argument("--chapter", default="", help="Chapter name metadata")
    p_ing.set_defaults(func=cmd_ingest)

    p_kb = sub.add_parser("kb-index", help="Index local textbook/PPT/PDF/Markdown files into KB")
    p_kb.add_argument("--dir", default=None, help="Directory of study materials")
    p_kb.set_defaults(func=cmd_kb_index)

    p_sol = sub.add_parser("solve", help="Batch solve stored questions using AGY CLI")
    p_sol.add_argument("--all", action="store_true", help="Re-solve already answered questions")
    p_sol.add_argument("--batch-size", type=int, default=None)
    p_sol.add_argument("--backend", choices=["agy", "openai", "mock"], default=None)
    p_sol.add_argument("--model", default=None)
    p_sol.add_argument("--job-id", default=None, help="Resume an interrupted batch job ID")
    p_sol.set_defaults(func=cmd_solve)

    p_imp = sub.add_parser("import-bank", help="Import an exported JSON question bank into local SQLite DB")
    p_imp.add_argument("bank_file", help="Path to exported JSON question bank (e.g. question_bank/mcu_comm_bank.json)")
    p_imp.add_argument("--overwrite-answers", action="store_true", help="Overwrite existing local answers")
    p_imp.set_defaults(func=cmd_import_bank)

    p_exp = sub.add_parser("export", help="Export questions & answers (json|markdown|csv|mujin)")
    p_exp.add_argument("--format", default="markdown", choices=["json", "markdown", "md", "csv", "mujin"])
    p_exp.add_argument("--output", "-o", default=None)
    p_exp.set_defaults(func=cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

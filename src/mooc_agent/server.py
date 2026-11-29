"""FastAPI local server (strictly localhost-only) with MuJin API and built-in review Web UI."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from starlette.concurrency import run_in_threadpool

from .config import AppConfig, load_config
from .exporter import export_csv, export_json, export_markdown, generate_mujin_config
from .extractor import (
    extract_and_localize_inline_images,
    extract_questions_from_html,
    infer_question_type,
)
from .kb import LocalKnowledgeBase
from .logging_utils import redact_secrets, setup_logging
from .matcher import match_answer_to_options
from .models import (
    AnswerRecord,
    BatchSolveRequest,
    IngestHTMLRequest,
    IngestQuestionsRequest,
    MuJinSearchRequest,
    MuJinSearchResponse,
    Question,
    ReviewStatus,
    ReviewUpdateRequest,
    SourceInfo,
)
from .normalize import (
    compute_stem_fingerprint,
    normalize_loose,
    parse_options_input,
    populate_fingerprints,
    strip_question_prefix,
)
from .solver import BaseSolverBackend, BatchSolverService, SolverError, create_solver_backend
from .storage import Storage

logger = logging.getLogger("mooc_agent.server")


def _make_cache_key(title: str, options_str: str, qtype_str: str) -> str:
    payload = f"{qtype_str.lower()}|{normalize_loose(title)}|{normalize_loose(options_str)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


DASHBOARD_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>MOOC Learning Agent — 本地题库与审核面板</title>
  <style>
    :root { --bg:#0f172a; --card:#1e293b; --muted:#94a3b8; --text:#f1f5f9; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --border:#334155; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--text); line-height:1.5; }
    header { padding:16px 24px; border-bottom:1px solid var(--border); display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; }
    h1 { margin:0; font-size:18px; }
    .badge { background:#0ea5e922; color:var(--accent); border:1px solid #0ea5e955; padding:2px 8px; border-radius:999px; font-size:12px; }
    main { max-width:1100px; margin:0 auto; padding:20px; display:grid; gap:18px; }
    .stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; }
    .stat { background:var(--card); border:1px solid var(--border); border-radius:10px; padding:12px 16px; }
    .stat .val { font-size:24px; font-weight:700; color:var(--accent); }
    .stat .lbl { font-size:12px; color:var(--muted); }
    .toolbar { display:flex; gap:10px; flex-wrap:wrap; align-items:center; }
    button, a.btn { background:#0284c7; color:white; border:none; border-radius:8px; padding:8px 14px; font-size:13px; cursor:pointer; text-decoration:none; }
    button.secondary, a.btn.secondary { background:#334155; }
    button.ok { background:#16a34a; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:10px; padding:16px; }
    pre { background:#020617; padding:12px; border-radius:8px; overflow:auto; font-size:12px; color:#cbd5e1; }
    .q-item { border-top:1px solid var(--border); padding:14px 0; }
    .q-item:first-child { border-top:none; padding-top:0; }
    .q-meta { font-size:12px; color:var(--muted); display:flex; gap:10px; flex-wrap:wrap; margin-bottom:6px; }
    .ans-box { background:#0f172a; border:1px solid var(--border); border-radius:8px; padding:10px 12px; margin-top:8px; }
    .status-approved { color:var(--ok); }
    .status-needs_attention { color:var(--warn); }
    input[type=text] { background:#0f172a; color:var(--text); border:1px solid var(--border); border-radius:6px; padding:6px 10px; width:100%; margin-top:6px; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>MOOC Learning Agent <span class="badge">Localhost Only</span></h1>
      <div style="font-size:12px;color:var(--muted)">练习题目管理 · AGY 批量解析 · 本地知识库 · 木金自定义题库接口（仅辅助练习，禁止自动提交考试）</div>
    </div>
    <div class="toolbar">
      <button onclick="solveUnsolved()">批量求解未答题</button>
      <button class="secondary" onclick="reindexKB()">重建知识库索引</button>
      <a class="btn secondary" href="/api/export/markdown" target="_blank">导出 Markdown</a>
      <a class="btn secondary" href="/api/export/json" target="_blank">导出 JSON</a>
      <a class="btn secondary" href="/api/export/csv" target="_blank">导出 CSV</a>
    </div>
  </header>
  <main>
    <section class="stats" id="stats"></section>
    <section class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong>木金网课助手 / OCS 自定义题库配置 (AnswererWrapper JSON)</strong>
        <button class="secondary" onclick="copyMujin()">复制配置 JSON</button>
      </div>
      <pre id="mujin-config">加载中...</pre>
    </section>
    <section class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
        <strong>题目与答案审核列表</strong>
        <button class="secondary" onclick="loadAll()">刷新</button>
      </div>
      <div id="questions">加载中...</div>
    </section>
  </main>
  <script>
    let mujinText = "";
    async function loadAll() {
      const [sRes, qRes, mRes] = await Promise.all([
        fetch('/api/stats'), fetch('/api/questions'), fetch('/api/mujin/config')
      ]);
      const stats = await sRes.json();
      document.getElementById('stats').innerHTML = [
        ['收录题目', stats.questions],
        ['已求解', stats.answered],
        ['人工已确认', stats.approved],
        ['知识库分块', stats.kb_chunks],
        ['缓存命中', stats.cache_hits],
      ].map(([l,v]) => `<div class="stat"><div class="val">${v}</div><div class="lbl">${l}</div></div>`).join('');

      const mJson = await mRes.json();
      mujinText = JSON.stringify(mJson, null, 2);
      document.getElementById('mujin-config').textContent = mujinText;

      const items = await qRes.json();
      const box = document.getElementById('questions');
      if (!items.length) {
        box.innerHTML = '<div style="color:var(--muted)">暂无题目。请使用命令行 `mooc-agent ingest` 或 ScriptCat 采集脚本导入练习题。</div>';
        return;
      }
      box.innerHTML = items.map((it, idx) => {
        const q = it.question, a = it.answer;
        const opts = (q.options || []).map(o => `<div>${o.label}. ${escapeHtml(o.text)}</div>`).join('');
        const ansHtml = a ? `
          <div class="ans-box">
            <div><strong>答案:</strong> <code>${escapeHtml(a.answer_text)}</code>
              <span class="status-${a.review_status}" style="margin-left:8px;">[${a.review_status}]</span>
              <span style="color:var(--muted);margin-left:8px;">置信度: ${(a.confidence*100).toFixed(0)}%</span>
            </div>
            <div style="font-size:13px;margin-top:6px;"><strong>解析:</strong> ${escapeHtml(a.explanation || '')}</div>
            <div style="font-size:12px;color:var(--muted);margin-top:4px;"><strong>依据:</strong> ${escapeHtml((a.evidence || []).join('; '))}</div>
            <div style="margin-top:8px;display:flex;gap:8px;align-items:center;">
              <input type="text" id="edit-${q.id}" value="${escapeAttr(a.answer_text)}" />
              <button class="ok" onclick="approve('${q.id}')">确认/保存</button>
            </div>
          </div>` : `<div class="ans-box" style="color:var(--muted)">尚未求解</div>`;
        return `<div class="q-item">
          <div class="q-meta">
            <span>#${idx+1}</span>
            <span>ID: ${q.id}</span>
            <span>题型: ${q.question_type}</span>
            <span>课程: ${escapeHtml(q.source?.course_name || '-')}</span>
            ${q.is_incomplete ? '<span style="color:var(--warn)">⚠ 题目不完整</span>' : ''}
          </div>
          <div><strong>${escapeHtml(q.stem)}</strong></div>
          <div style="margin-top:6px;font-size:14px;">${opts}</div>
          ${ansHtml}
        </div>`;
      }).join('');
    }
    function escapeHtml(s) { return String(s||'').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
    function escapeAttr(s) { return escapeHtml(s).replace(/'/g, '&#39;'); }
    async function approve(qid) {
      const val = document.getElementById('edit-' + qid).value;
      await fetch('/api/questions/' + qid + '/review', {
        method:'PATCH', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({answer_text: val, review_status:'approved'})
      });
      loadAll();
    }
    async function solveUnsolved() {
      const btn = event.target; btn.disabled = true; btn.textContent = '求解中...';
      try {
        const res = await fetch('/api/solve/batch', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({only_unsolved:true})});
        const data = await res.json();
        alert('批处理完成: ' + JSON.stringify(data));
      } finally { btn.disabled = false; btn.textContent = '批量求解未答题'; loadAll(); }
    }
    async function reindexKB() {
      const res = await fetch('/api/kb/index', {method:'POST'});
      alert('知识库索引完成: ' + JSON.stringify(await res.json()));
      loadAll();
    }
    function copyMujin() {
      navigator.clipboard.writeText(mujinText).then(() => alert('已复制木金题库配置 JSON'));
    }
    loadAll();
  </script>
</body>
</html>
"""


def create_app(
    config: AppConfig | None = None,
    solver_backend: BaseSolverBackend | None = None,
) -> FastAPI:
    cfg = config or load_config()
    cfg.ensure_directories()
    setup_logging(cfg.log_dir)

    storage = Storage(cfg.db_path)
    kb = LocalKnowledgeBase(storage)

    def get_solver_service() -> BatchSolverService:
        backend = solver_backend or create_solver_backend(cfg)
        return BatchSolverService(
            storage=storage,
            kb=kb,
            backend=backend,
            batch_size=cfg.agy_batch_size,
            max_retries=cfg.agy_max_retries,
            kb_top_k=cfg.kb_top_k,
            max_concurrency=cfg.agy_max_concurrency,
        )

    app = FastAPI(
        title="Autonomous MOOC Learning Agent",
        version="0.1.0",
        description="Localhost-only practice question manager, AGY CLI batch solver, KB, and MuJin custom answerer API.",
    )
    app.state.config = cfg
    app.state.storage = storage
    app.state.kb = kb
    live_solve_locks_guard = threading.Lock()
    live_solve_locks: dict[str, threading.Lock] = {}

    def _get_live_lock(key: str) -> threading.Lock:
        with live_solve_locks_guard:
            lock = live_solve_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                live_solve_locks[key] = lock
            return lock

    @app.get("/", response_class=HTMLResponse)
    def dashboard() -> str:
        return DASHBOARD_HTML

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "host": cfg.host,
            "port": cfg.port,
            "solver_backend": cfg.solver_backend,
            "agy_detected": bool(cfg.resolved_agy_bin()),
            "allow_live_solve_on_search": cfg.allow_live_solve_on_search,
            "stats": storage.stats(),
        }

    @app.get("/api/stats")
    def get_stats() -> dict[str, int]:
        return storage.stats()

    @app.get("/api/mujin/config")
    def get_mujin_config() -> list[dict[str, Any]]:
        return generate_mujin_config(host=cfg.host, port=cfg.port)

    def _run_mujin_search(req: MuJinSearchRequest) -> MuJinSearchResponse:
        title = req.effective_title()
        if not title:
            logger.info("MuJin search received empty title")
            return MuJinSearchResponse(code=0, msg="empty question title")

        if "${title}" in title or "${question}" in title:
            logger.warning("MuJin search received unexpanded template placeholder: %s", title[:80])
            return MuJinSearchResponse(
                code=0,
                msg="unexpanded template placeholder in title; check MuJin AnswererWrapper config",
                question=title,
            )

        opts_str = "\n".join(req.options) if isinstance(req.options, list) else str(req.options or "")
        parsed_opts = parse_options_input(req.options)
        qtype = infer_question_type(req.type, title, parsed_opts)
        cache_key = _make_cache_key(title, opts_str, qtype.value)

        cached = storage.get_cached_query(cache_key)
        if cached is not None:
            ans = storage.get_answer(cached["question_id"])
            logger.info(
                "MuJin search CACHE HIT: type=%s opts=%d title=%s -> ans=%s",
                qtype.value,
                len(parsed_opts),
                title[:50],
                cached["formatted_answer"][:60],
            )
            return MuJinSearchResponse(
                code=1,
                msg="ok (cache hit)",
                question=title,
                answer=cached["formatted_answer"],
                matched_question_id=cached["question_id"],
                match_score=cached["match_score"],
                cache_hit=True,
                explanation=ans.explanation if ans else "",
                confidence=ans.confidence if ans else 0.0,
                review_status=ans.review_status.value if ans else "",
                data={"question": title, "answer": cached["formatted_answer"]},
            )

        found = storage.find_best_match(title, parsed_opts, qtype=qtype)
        if found is None and cfg.allow_live_solve_on_search:
            stem_fp = compute_stem_fingerprint(title)
            with _get_live_lock(stem_fp):
                # Re-check in case another concurrent request just solved it
                found = storage.find_best_match(title, parsed_opts, qtype=qtype)
                if found is None:
                    clean_title, stem_images = extract_and_localize_inline_images(
                        title, cfg.assets_dir, location="stem"
                    )
                    opt_images = []
                    for opt in parsed_opts:
                        clean_opt_text, o_imgs = extract_and_localize_inline_images(
                            opt.text, cfg.assets_dir, location=f"option:{opt.label}"
                        )
                        opt.text = clean_opt_text
                        opt.images = [im.local_path or im.src for im in o_imgs]
                        opt_images.extend(o_imgs)
                    all_imgs = stem_images + opt_images
                    logger.info(
                        "MuJin search MISS -> live AGY solve: type=%s opts=%d imgs=%d title=%s",
                        qtype.value,
                        len(parsed_opts),
                        len(all_imgs),
                        clean_title[:60],
                    )
                    live_q = populate_fingerprints(
                        Question(
                            question_type=qtype,
                            stem=strip_question_prefix(clean_title) or clean_title,
                            options=parsed_opts,
                            images=all_imgs,
                            source=SourceInfo(
                                platform="chaoxing",
                                page_title="mujin_live_search",
                            ),
                        )
                    )
                    stored_q, _ = storage.upsert_question(live_q)
                    try:
                        live_backend = solver_backend or create_solver_backend(
                            cfg.model_copy(
                                update={"agy_timeout_seconds": min(cfg.agy_timeout_seconds, 90)}
                            )
                        )
                        live_service = BatchSolverService(
                            storage=storage,
                            kb=kb,
                            backend=live_backend,
                            batch_size=1,
                            max_retries=1,
                            kb_top_k=cfg.kb_top_k,
                            max_concurrency=1,
                        )
                        live_service.solve_questions([stored_q], batch_size=1)
                        live_ans = storage.get_answer(stored_q.id)
                        if live_ans and live_ans.answer_text:
                            found = (stored_q, live_ans, 1.0)
                    except SolverError as exc:
                        logger.warning("Live solve failed for MuJin search: %s", redact_secrets(str(exc)))

        if found is None:
            logger.info(
                "MuJin search MISS: type=%s opts=%d title=%s",
                qtype.value,
                len(parsed_opts),
                title[:60],
            )
            return MuJinSearchResponse(code=0, msg="not found in local bank", question=title)

        matched_q, matched_a, stem_score = found
        formatted_answer, matched_labels, opt_score = match_answer_to_options(
            matched_a, matched_q.question_type, parsed_opts
        )
        combined_score = round(min(stem_score, opt_score), 4)
        storage.put_cached_query(cache_key, matched_q.id, formatted_answer, combined_score)
        logger.info(
            "MuJin search HIT: id=%s type=%s score=%.2f title=%s -> ans=%s",
            matched_q.id,
            matched_q.question_type.value,
            combined_score,
            title[:50],
            formatted_answer[:60],
        )

        return MuJinSearchResponse(
            code=1,
            msg="ok",
            question=matched_q.stem,
            answer=formatted_answer,
            matched_question_id=matched_q.id,
            match_score=combined_score,
            cache_hit=False,
            explanation=matched_a.explanation,
            confidence=matched_a.confidence,
            review_status=matched_a.review_status.value,
            data={
                "question": matched_q.stem,
                "answer": formatted_answer,
                "matched_labels": matched_labels,
            },
        )

    @app.post("/api/mujin/search", response_model=MuJinSearchResponse)
    async def mujin_search_post(request: Request) -> MuJinSearchResponse:
        """Accept JSON, form-urlencoded, raw text JSON, or query params from any MuJin/OCS version."""
        payload: dict[str, Any] = dict(request.query_params)
        raw_body = await request.body()
        if raw_body:
            ctype = (request.headers.get("content-type") or "").lower()
            text_body = raw_body.decode("utf-8", errors="ignore").strip()
            parsed_body: dict[str, Any] = {}
            if "application/json" in ctype or text_body.startswith("{"):
                try:
                    obj = json.loads(text_body)
                    if isinstance(obj, dict):
                        parsed_body = obj
                except json.JSONDecodeError:
                    pass
            if not parsed_body and ("x-www-form-urlencoded" in ctype or "=" in text_body):
                qs = parse_qs(text_body, keep_blank_values=True)
                parsed_body = {k: (v[0] if len(v) == 1 else v) for k, v in qs.items()}
            payload.update(parsed_body)

        req = MuJinSearchRequest(
            title=str(payload.get("title") or payload.get("q") or ""),
            question=str(payload.get("question") or ""),
            options=payload.get("options") if payload.get("options") is not None else "",
            type=str(payload.get("type") or ""),
        )
        # Run blocking SQLite/AGY work in worker threadpool so the asyncio event loop NEVER freezes!
        return await run_in_threadpool(_run_mujin_search, req)

    @app.get("/api/mujin/search", response_model=MuJinSearchResponse)
    def mujin_search_get(
        title: str = Query(default=""),
        q: str = Query(default=""),
        question: str = Query(default=""),
        options: str = Query(default=""),
        type: str = Query(default=""),
    ) -> MuJinSearchResponse:
        req = MuJinSearchRequest(title=title or q or question, options=options, type=type)
        return _run_mujin_search(req)

    @app.post("/api/ingest/html")
    def ingest_html(req: IngestHTMLRequest, background_tasks: BackgroundTasks) -> dict[str, Any]:
        base_dir = Path(req.base_dir).resolve() if req.base_dir else None
        extracted = extract_questions_from_html(
            req.html,
            source=req.source,
            assets_dir=cfg.assets_dir,
            base_dir=base_dir,
        )
        result = storage.upsert_questions(extracted)
        q_ids = [q.id for q in result["questions"]]
        auto_solve_triggered = False
        if req.auto_solve and q_ids:
            unsolved_items = storage.list_questions(only_unsolved=True, question_ids=q_ids)
            unsolved_qs = [it.question for it in unsolved_items]
            if unsolved_qs:
                auto_solve_triggered = True

                def _bg_solve(qs: list[Question]) -> None:
                    try:
                        logger.info("Background auto-solve started for %d ingested questions", len(qs))
                        get_solver_service().solve_questions(qs)
                    except Exception as exc:
                        logger.warning("Background auto-solve failed: %s", redact_secrets(str(exc)))

                background_tasks.add_task(_bg_solve, unsolved_qs)

        return {
            "total": result["total"],
            "inserted": result["inserted"],
            "deduped": result["deduped"],
            "question_ids": q_ids,
            "auto_solve_triggered": auto_solve_triggered,
        }

    @app.post("/api/ingest/questions")
    def ingest_questions(req: IngestQuestionsRequest) -> dict[str, Any]:
        normalized = [populate_fingerprints(q) for q in req.questions]
        result = storage.upsert_questions(normalized)
        return {
            "total": result["total"],
            "inserted": result["inserted"],
            "deduped": result["deduped"],
            "question_ids": [q.id for q in result["questions"]],
        }

    @app.get("/api/questions")
    def list_questions(only_unsolved: bool = False, limit: int = 500) -> list[dict[str, Any]]:
        items = storage.list_questions(only_unsolved=only_unsolved, limit=limit)
        return [
            {
                "question": it.question.model_dump(exclude={"raw_html"}),
                "answer": it.answer.model_dump() if it.answer else None,
            }
            for it in items
        ]

    @app.patch("/api/questions/{question_id}/review")
    def review_question(question_id: str, req: ReviewUpdateRequest) -> dict[str, Any]:
        q = storage.get_question(question_id)
        if q is None:
            raise HTTPException(status_code=404, detail="Question not found")
        existing = storage.get_answer(question_id)
        if existing is None:
            existing = AnswerRecord(question_id=question_id, solver_backend="manual")
        if req.answer_text is not None:
            existing.answer_text = req.answer_text.strip()
            existing.answer_items = (
                req.answer_items
                if req.answer_items is not None
                else [p.strip() for p in existing.answer_text.split("#") if p.strip()]
            )
        elif req.answer_items is not None:
            existing.answer_items = [p.strip() for p in req.answer_items if p.strip()]
            existing.answer_text = "#".join(existing.answer_items)
        if req.explanation is not None:
            existing.explanation = req.explanation
        existing.review_status = req.review_status
        existing.needs_review = req.review_status == ReviewStatus.NEEDS_ATTENTION
        saved = storage.save_answer(existing)
        return saved.model_dump()

    @app.post("/api/solve/batch")
    def solve_batch(req: BatchSolveRequest) -> dict[str, Any]:
        items = storage.list_questions(
            only_unsolved=req.only_unsolved, question_ids=req.question_ids
        )
        questions = [it.question for it in items]
        if not questions:
            return {"status": "noop", "total": 0, "solved_now": 0}
        try:
            service = get_solver_service()
            return service.solve_questions(
                questions, job_id=req.job_id, batch_size=req.batch_size
            )
        except SolverError as exc:
            raise HTTPException(status_code=503, detail=redact_secrets(str(exc))) from exc

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        cp = storage.get_job_checkpoint(job_id)
        if cp is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return cp

    @app.post("/api/kb/index")
    def index_kb() -> dict[str, Any]:
        doc_res = kb.index_directory(cfg.kb_dir)
        hist_chunks = kb.index_answered_history()
        return {**doc_res, "history_chunks": hist_chunks}

    @app.get("/api/kb/search")
    def search_kb(q: str = Query(..., min_length=1), top_k: int = 3) -> list[dict[str, Any]]:
        return [c.model_dump() for c in kb.search(q, top_k=top_k)]

    @app.get("/api/export/{fmt}")
    def export_data(fmt: str) -> Response:
        items = storage.list_questions(limit=2000)
        fmt_l = fmt.lower()
        if fmt_l == "json":
            return Response(content=export_json(items), media_type="application/json; charset=utf-8")
        if fmt_l in {"md", "markdown"}:
            return PlainTextResponse(content=export_markdown(items), media_type="text/markdown; charset=utf-8")
        if fmt_l == "csv":
            return PlainTextResponse(content=export_csv(items), media_type="text/csv; charset=utf-8")
        raise HTTPException(status_code=400, detail=f"Unsupported export format: {fmt}")

    return app

"""Batch Agent Solver supporting AGY CLI (primary), optional OpenAI-compatible API, and Mock backend."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import logging
import os
import subprocess
import tempfile
import threading
import time
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import httpx

from .config import AppConfig
from .kb import LocalKnowledgeBase
from .logging_utils import redact_secrets
from .matcher import canonicalize_solver_answer
from .models import AnswerRecord, EvidenceChunk, Question, QuestionType, ReviewStatus
from .storage import Storage

logger = logging.getLogger("mooc_agent.solver")

BATCH_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question_id": {"type": "string"},
                    "answer_items": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "answer_text": {"type": "string"},
                    "explanation": {"type": "string"},
                    "evidence": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "confidence": {"type": "number"},
                    "needs_review": {"type": "boolean"},
                },
                "required": [
                    "question_id",
                    "answer_items",
                    "answer_text",
                    "explanation",
                    "evidence",
                    "confidence",
                    "needs_review",
                ],
            },
        }
    },
    "required": ["results"],
}


class SolverError(RuntimeError):
    """Raised when a solver backend call fails."""


class BaseSolverBackend(ABC):
    name: str = "base"
    model_name: str = ""

    @abstractmethod
    def solve_batch(
        self,
        questions: list[Question],
        evidence_map: dict[str, list[EvidenceChunk]],
    ) -> list[dict[str, Any]]:
        """Return a list of structured result dicts matching BATCH_OUTPUT_SCHEMA['properties']['results']."""


def build_batch_prompt(
    questions: list[Question],
    evidence_map: dict[str, list[EvidenceChunk]],
) -> tuple[str, list[str]]:
    """Build a structured, deterministic batch solving prompt + list of local image directories."""
    image_dirs: list[str] = []
    q_blocks: list[str] = []

    for q in questions:
        lines = [
            f"### Question ID: {q.id}",
            f"- Type: {q.question_type.value}",
            f"- Stem: {q.stem}",
        ]
        if q.options:
            lines.append("- Options:")
            for opt in q.options:
                lines.append(f"  {opt.label}. {opt.text}")
        if q.formulas:
            lines.append("- Formulas (LaTeX): " + "; ".join(f.latex for f in q.formulas))
        if q.images:
            img_notes = []
            for img in q.images:
                if img.local_path and Path(img.local_path).is_file():
                    p = Path(img.local_path).resolve()
                    parent = str(p.parent)
                    if parent not in image_dirs:
                        image_dirs.append(parent)
                    img_notes.append(f"local_file={p} (alt={img.alt!r})")
                else:
                    img_notes.append(f"src={img.src} (alt={img.alt!r})")
            lines.append("- Images (if local_file is present, inspect it with your file reading tool before answering): " + "; ".join(img_notes))
        if q.is_incomplete:
            lines.append(
                f"- WARNING: Question appears incomplete ({', '.join(q.incomplete_reasons)}). "
                "Do NOT fabricate missing options; set needs_review=true and lower confidence."
            )

        ev_list = evidence_map.get(q.id, [])
        if ev_list:
            lines.append("- Local Knowledge Base Evidence:")
            for ev in ev_list:
                snippet = ev.content.replace("\n", " ")[:400]
                lines.append(f"  * [{ev.title}#chunk{ev.chunk_index}] {snippet}")

        q_blocks.append("\n".join(lines))

    if image_dirs:
        tool_policy = (
            "TOOL POLICY: ONLY use your file-reading tool to inspect the exact local_file image path(s) listed below. "
            "Do NOT run shell commands, do NOT list or grep directories, and do NOT search the web.\n\n"
        )
    else:
        tool_policy = (
            "CRITICAL TOOL POLICY: Do NOT call ANY tools (no shell commands, no file reads, no directory listings, no web searches). "
            "Answer directly in ONE turn from your own knowledge and the Local Knowledge Base Evidence already provided below.\n\n"
        )

    prompt = (
        tool_policy
        + "You are an expert Communication Engineering, Microcontroller (MCU), Digital/Analog Circuits & university coursework tutor.\n"
        "Analyze each practice question below carefully and return ONLY the JSON object matching the required schema.\n\n"
        "Strict rules:\n"
        "1. Preserve every question_id exactly as given.\n"
        "2. For single/multiple choice questions, put the EXACT FULL OPTION TEXT (without leading 'A.'/'B.') into answer_items "
        "so the answer stays valid even if options are shuffled. Join answer_items with '#' in answer_text.\n"
        "3. For judgement questions, set answer_items to ['正确'] or ['错误'] and answer_text to '正确' or '错误'.\n"
        "4. For completion/calculation questions, show step-by-step derivation in explanation, and put ONLY ONE concise final value "
        "per blank into answer_items (NEVER put synonyms or alternative phrasings as extra elements in answer_items; only include multiple "
        "elements in answer_items when the question literally has multiple blanks). Set answer_text to '#'.join(answer_items).\n"
        "5. If a question references a local_file image (circuit schematic, logic gates, timing waveform, spectrum plot, or formula image), "
        "you MUST READ that image file first, carefully inspect every component value, node connection, gate symbol, truth table, and axis label, "
        "derive the answer step by step in explanation, and then choose the exact matching answer.\n"
        "6. If a question is incomplete or ambiguous, set needs_review=true and confidence <= 0.4, and explain what is missing.\n"
        "7. Cite local KB evidence titles in evidence[] whenever used, or state core textbook theorem/formula used.\n\n"
        + "\n\n".join(q_blocks)
    )
    return prompt, image_dirs


def _extract_json_from_text(raw: str) -> dict[str, Any]:
    """Robustly parse JSON object from plain or markdown-fenced model text."""
    text = (raw or "").strip()
    if not text:
        raise SolverError("Empty solver output")
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Look for ```json ... ``` fenced block or outermost braces
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError as exc:
            raise SolverError(f"Malformed JSON in solver output: {exc}") from exc
    raise SolverError("Could not locate valid JSON object in solver output")


class AgyCLIBackend(BaseSolverBackend):
    """Primary zero-extra-API-cost solver invoking local Antigravity CLI (`agy`)."""

    name = "agy"

    def __init__(
        self,
        agy_bin: str,
        model: str = "gemini-3.8-flash-low",
        vision_model: str = "gemini-3.8-flash-medium",
        timeout_seconds: int = 120,
    ) -> None:
        self.agy_bin = agy_bin
        self.model_name = model
        self.vision_model_name = vision_model or model
        self.timeout_seconds = timeout_seconds

    def solve_batch(
        self,
        questions: list[Question],
        evidence_map: dict[str, list[EvidenceChunk]],
    ) -> list[dict[str, Any]]:
        prompt, image_dirs = build_batch_prompt(questions, evidence_map)
        schema_str = json.dumps(BATCH_OUTPUT_SCHEMA, ensure_ascii=False)
        selected_model = self.vision_model_name if image_dirs else self.model_name

        cmd = [
            self.agy_bin,
            "--disable-slash-commands",
            "--output-format",
            "json",
            "--print-timeout",
            f"{self.timeout_seconds}s",
            "--json-schema",
            schema_str,
        ]
        if selected_model:
            cmd.extend(["--model", selected_model])
        for img_dir in image_dirs:
            cmd.extend(["--add-dir", img_dir])
        cmd.extend(["-p", prompt])

        logger.info(
            "Invoking AGY CLI batch solve: count=%d model=%s img_dirs=%d",
            len(questions),
            selected_model,
            len(image_dirs),
        )
        isolated_cwd = Path(tempfile.gettempdir()) / "mooc_agent_agy_cwd"
        isolated_cwd.mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                cwd=str(isolated_cwd),
                timeout=self.timeout_seconds + 20,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise SolverError(f"AGY CLI timed out after {self.timeout_seconds}s") from exc
        except OSError as exc:
            raise SolverError(f"Failed to execute AGY CLI ({self.agy_bin}): {exc}") from exc

        if proc.returncode != 0:
            err_msg = redact_secrets((proc.stderr or proc.stdout or "").strip()[:500])
            raise SolverError(f"AGY CLI exited with code {proc.returncode}: {err_msg}")

        envelope = _extract_json_from_text(proc.stdout)
        if envelope.get("status") not in {None, "SUCCESS"}:
            raise SolverError(f"AGY CLI returned non-success status: {envelope.get('status')}")

        payload = envelope.get("structured_output")
        if not isinstance(payload, dict):
            payload = _extract_json_from_text(str(envelope.get("response", "")))

        results = payload.get("results")
        if not isinstance(results, list):
            raise SolverError("AGY CLI output missing 'results' array")
        return results


class OpenAICompatibleBackend(BaseSolverBackend):
    """Optional OpenAI-compatible API backend reading credentials strictly from env vars."""

    name = "openai"

    def __init__(self, model: str = "gpt-4o-mini", timeout_seconds: int = 90) -> None:
        self.api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        self.base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.model_name = os.environ.get("OPENAI_MODEL", model).strip()
        self.timeout_seconds = timeout_seconds

    def solve_batch(
        self,
        questions: list[Question],
        evidence_map: dict[str, list[EvidenceChunk]],
    ) -> list[dict[str, Any]]:
        if not self.api_key:
            raise SolverError("OPENAI_API_KEY environment variable is not set")
        prompt, _ = build_batch_prompt(questions, evidence_map)
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.model_name,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Return valid JSON matching the requested schema."},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(f"{self.base_url}/chat/completions", headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            raise SolverError(redact_secrets(f"OpenAI-compatible request failed: {exc}")) from exc

        content = data["choices"][0]["message"]["content"]
        payload = _extract_json_from_text(content)
        results = payload.get("results")
        if not isinstance(results, list):
            raise SolverError("API output missing 'results' array")
        return results


class MockSolverBackend(BaseSolverBackend):
    """Deterministic & fault-injectable solver backend for offline testing and eval harness."""

    name = "mock"
    model_name = "mock-deterministic-v1"

    def __init__(
        self,
        answer_lookup: dict[str, dict[str, Any]] | None = None,
        fail_first_n_calls: int = 0,
        fail_question_ids: set[str] | None = None,
        malformed_once: bool = False,
    ) -> None:
        self.answer_lookup = answer_lookup or {}
        self.fail_first_n_calls = fail_first_n_calls
        self.fail_question_ids = fail_question_ids or set()
        self.malformed_once = malformed_once
        self.call_count = 0

    def solve_batch(
        self,
        questions: list[Question],
        evidence_map: dict[str, list[EvidenceChunk]],
    ) -> list[dict[str, Any]]:
        self.call_count += 1
        if self.call_count <= self.fail_first_n_calls:
            raise SolverError(f"Injected transient network timeout on call #{self.call_count}")
        if self.malformed_once:
            self.malformed_once = False
            raise SolverError("Injected malformed JSON response from model")

        results: list[dict[str, Any]] = []
        for q in questions:
            if q.id in self.fail_question_ids or q.source.source_question_id in self.fail_question_ids:
                raise SolverError(f"Injected failure for question {q.id}")

            preset = self.answer_lookup.get(q.id) or self.answer_lookup.get(q.source.source_question_id)
            if preset:
                ev = [f"{e.title}#chunk{e.chunk_index}" for e in evidence_map.get(q.id, [])]
                results.append(
                    {
                        "question_id": q.id,
                        "answer_items": preset.get("answer_items", [preset.get("answer_text", "")]),
                        "answer_text": preset.get("answer_text", ""),
                        "explanation": preset.get("explanation", "Derived from mock reference"),
                        "evidence": ev or preset.get("evidence", ["local_kb"]),
                        "confidence": preset.get("confidence", 0.95),
                        "needs_review": preset.get("needs_review", q.is_incomplete),
                    }
                )
            elif q.is_incomplete:
                results.append(
                    {
                        "question_id": q.id,
                        "answer_items": [],
                        "answer_text": "",
                        "explanation": f"题目不完整：{', '.join(q.incomplete_reasons)}",
                        "evidence": [],
                        "confidence": 0.1,
                        "needs_review": True,
                    }
                )
            else:
                # Fallback heuristic using first option or KB hint
                ans_text = q.options[0].text if q.options else "待人工确认"
                results.append(
                    {
                        "question_id": q.id,
                        "answer_items": [ans_text],
                        "answer_text": ans_text,
                        "explanation": "Mock fallback response",
                        "evidence": [f"{e.title}#chunk{e.chunk_index}" for e in evidence_map.get(q.id, [])],
                        "confidence": 0.5,
                        "needs_review": True,
                    }
                )
        return results


def create_solver_backend(cfg: AppConfig) -> BaseSolverBackend:
    if cfg.solver_backend == "agy":
        agy_bin = cfg.resolved_agy_bin()
        if not agy_bin:
            raise SolverError(
                "AGY CLI binary not found. Install/enable `agy` or set MOOC_AGENT_AGY_BIN."
            )
        return AgyCLIBackend(
            agy_bin=agy_bin,
            model=cfg.agy_model,
            vision_model=cfg.agy_vision_model,
            timeout_seconds=cfg.agy_timeout_seconds,
        )
    if cfg.solver_backend == "openai":
        return OpenAICompatibleBackend(timeout_seconds=cfg.agy_timeout_seconds)
    return MockSolverBackend()


class BatchSolverService:
    """Orchestrates KB retrieval, batching, parallel execution, retries, per-question fallback, and checkpoint/resume."""

    def __init__(
        self,
        storage: Storage,
        kb: LocalKnowledgeBase,
        backend: BaseSolverBackend,
        batch_size: int = 6,
        max_retries: int = 2,
        kb_top_k: int = 3,
        max_concurrency: int = 3,
        skip_incomplete_llm: bool = True,
    ) -> None:
        self.storage = storage
        self.kb = kb
        self.backend = backend
        self.batch_size = max(1, batch_size)
        self.max_retries = max(0, max_retries)
        self.kb_top_k = max(0, kb_top_k)
        self.max_concurrency = max(1, max_concurrency)
        self.skip_incomplete_llm = skip_incomplete_llm
        self._lock = threading.Lock()

    def _call_with_retry(
        self,
        batch: list[Question],
        evidence_map: dict[str, list[EvidenceChunk]],
    ) -> list[dict[str, Any]]:
        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                return self.backend.solve_batch(batch, evidence_map)
            except SolverError as exc:
                last_err = exc
                logger.warning(
                    "Solver batch failed (attempt %d/%d, size=%d): %s",
                    attempt + 1,
                    self.max_retries + 1,
                    len(batch),
                    redact_secrets(str(exc)),
                )
                if attempt < self.max_retries:
                    time.sleep(min(2.0, 0.25 * (2**attempt)))
        raise SolverError(str(last_err))

    def _process_batch_with_fallback(
        self,
        batch: list[Question],
        evidence_map: dict[str, list[EvidenceChunk]],
    ) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
        """Try batch call; if batch fails and len(batch) > 1, isolate failures per question."""
        try:
            results = self._call_with_retry(batch, evidence_map)
            return results, []
        except SolverError as batch_err:
            if len(batch) == 1:
                return [], [(batch[0].id, str(batch_err))]

            logger.info(
                "Batch of %d failed; falling back to single-question isolation", len(batch)
            )
            recovered: list[dict[str, Any]] = []
            failures: list[tuple[str, str]] = []
            for q in batch:
                try:
                    res = self._call_with_retry([q], {q.id: evidence_map.get(q.id, [])})
                    recovered.extend(res)
                except SolverError as single_err:
                    failures.append((q.id, str(single_err)))
            return recovered, failures

    @staticmethod
    def _has_local_image(q: Question) -> bool:
        return any(bool(img.local_path and Path(img.local_path).is_file()) for img in q.images)

    def _partition_batches(self, pending: list[Question], effective_batch_size: int) -> list[list[Question]]:
        """Group text-only questions separately from multimodal image questions for faster parallel solving."""
        text_qs = [q for q in pending if not self._has_local_image(q)]
        img_qs = [q for q in pending if self._has_local_image(q)]

        batches: list[list[Question]] = []
        for i in range(0, len(text_qs), effective_batch_size):
            batches.append(text_qs[i : i + effective_batch_size])
        img_batch_size = max(1, min(3, effective_batch_size))
        for i in range(0, len(img_qs), img_batch_size):
            batches.append(img_qs[i : i + img_batch_size])
        return batches

    def solve_questions(
        self,
        questions: list[Question],
        job_id: str | None = None,
        batch_size: int | None = None,
    ) -> dict[str, Any]:
        """Solve questions in parallel batches with SQLite checkpointing so interrupted jobs can resume."""
        active_job_id = job_id or f"job_{uuid.uuid4().hex[:12]}"
        effective_batch_size = max(1, batch_size or self.batch_size)

        existing_cp = self.storage.get_job_checkpoint(active_job_id)
        completed_ids: list[str] = list(existing_cp["completed_ids"]) if existing_cp else []
        failed_ids: list[str] = []
        error_log: list[str] = list(existing_cp["error_log"]) if existing_cp else []

        completed_set = set(completed_ids)
        pending = [q for q in questions if q.id not in completed_set]

        self.storage.save_job_checkpoint(
            active_job_id,
            status="running",
            total_count=len(questions),
            completed_ids=completed_ids,
            failed_ids=failed_ids,
            error_log=error_log,
        )

        saved_answers: list[AnswerRecord] = []
        t0 = time.perf_counter()

        # Short-circuit incomplete questions immediately without wasting LLM calls
        solvable_pending: list[Question] = []
        for q in pending:
            if self.skip_incomplete_llm and q.is_incomplete:
                record = AnswerRecord(
                    question_id=q.id,
                    answer_text="",
                    answer_items=[],
                    answer_labels=[],
                    explanation=f"题目不完整，已自动标记为待人工核查（原因：{', '.join(q.incomplete_reasons)}）。",
                    evidence=["validator:incomplete_check"],
                    confidence=0.0,
                    needs_review=True,
                    review_status=ReviewStatus.NEEDS_ATTENTION,
                    solver_backend="validator",
                    solver_model="rule-based",
                )
                self.storage.save_answer(record)
                saved_answers.append(record)
                completed_ids.append(q.id)
                completed_set.add(q.id)
            else:
                solvable_pending.append(q)

        batches = self._partition_batches(solvable_pending, effective_batch_size)

        def run_one_batch(chunk: list[Question]) -> tuple[list[Question], list[dict[str, Any]], list[tuple[str, str]]]:
            evidence_map: dict[str, list[EvidenceChunk]] = {}
            for q in chunk:
                query_text = q.stem + " " + " ".join(o.text for o in q.options)
                evidence_map[q.id] = self.kb.search(query_text, top_k=self.kb_top_k)
            raw_results, batch_failures = self._process_batch_with_fallback(chunk, evidence_map)
            return chunk, raw_results, batch_failures

        def commit_batch_results(
            chunk: list[Question],
            raw_results: list[dict[str, Any]],
            batch_failures: list[tuple[str, str]],
        ) -> None:
            q_by_id = {q.id: q for q in chunk}
            seen_ids: set[str] = set()
            with self._lock:
                for item in raw_results:
                    qid = str(item.get("question_id", "")).strip()
                    q = q_by_id.get(qid)
                    if q is None:
                        continue
                    seen_ids.add(qid)
                    raw_items = item.get("answer_items") or []
                    raw_text = str(item.get("answer_text") or "")
                    canon_text, canon_items, canon_labels = canonicalize_solver_answer(
                        q, raw_items, raw_text
                    )
                    confidence = max(0.0, min(1.0, float(item.get("confidence", 0.0))))
                    needs_review = (
                        bool(item.get("needs_review", False))
                        or q.is_incomplete
                        or confidence < 0.65
                    )
                    status = (
                        ReviewStatus.NEEDS_ATTENTION
                        if needs_review
                        else ReviewStatus.PENDING_REVIEW
                    )
                    record = AnswerRecord(
                        question_id=q.id,
                        answer_text=canon_text,
                        answer_items=canon_items,
                        answer_labels=canon_labels,
                        explanation=str(item.get("explanation") or "").strip(),
                        evidence=[str(e) for e in (item.get("evidence") or []) if str(e).strip()],
                        confidence=confidence,
                        needs_review=needs_review,
                        review_status=status,
                        solver_backend=self.backend.name,
                        solver_model=self.backend.model_name,
                    )
                    self.storage.save_answer(record)
                    saved_answers.append(record)
                    if q.id not in completed_set:
                        completed_ids.append(q.id)
                        completed_set.add(q.id)

                for fq_id, ferr in batch_failures:
                    failed_ids.append(fq_id)
                    error_log.append(f"{fq_id}: {redact_secrets(ferr)}")

                for q in chunk:
                    if q.id not in seen_ids and q.id not in failed_ids:
                        failed_ids.append(q.id)
                        error_log.append(f"{q.id}: missing from solver response")

                self.storage.save_job_checkpoint(
                    active_job_id,
                    status="running",
                    total_count=len(questions),
                    completed_ids=completed_ids,
                    failed_ids=failed_ids,
                    error_log=error_log,
                )

        workers = min(self.max_concurrency, max(1, len(batches)))
        if workers <= 1 or len(batches) <= 1:
            for chunk in batches:
                c, raw_res, b_fail = run_one_batch(chunk)
                commit_batch_results(c, raw_res, b_fail)
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(run_one_batch, chunk) for chunk in batches]
                for fut in as_completed(futures):
                    c, raw_res, b_fail = fut.result()
                    commit_batch_results(c, raw_res, b_fail)

        final_status = "completed" if not failed_ids else "partial_failure"
        self.storage.save_job_checkpoint(
            active_job_id,
            status=final_status,
            total_count=len(questions),
            completed_ids=completed_ids,
            failed_ids=failed_ids,
            error_log=error_log,
        )

        elapsed = round(time.perf_counter() - t0, 3)
        return {
            "job_id": active_job_id,
            "status": final_status,
            "total": len(questions),
            "solved_now": len(saved_answers),
            "completed_total": len(completed_ids),
            "failed_count": len(failed_ids),
            "failed_ids": failed_ids,
            "errors": error_log,
            "elapsed_seconds": elapsed,
        }

"""SQLite storage for questions, deduplication, answers, cache, checkpoints, and KB chunks."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from .models import (
    AnswerRecord,
    EvidenceChunk,
    OptionItem,
    Question,
    QuestionType,
    QuestionWithAnswer,
    ReviewStatus,
    utc_now_iso,
)
from .normalize import (
    compute_question_fingerprint,
    compute_stem_fingerprint,
    option_set_overlap,
    populate_fingerprints,
    text_similarity,
)

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    fingerprint TEXT UNIQUE NOT NULL,
    stem_fingerprint TEXT NOT NULL,
    question_type TEXT NOT NULL,
    stem TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    is_incomplete INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_questions_stem_fp ON questions(stem_fingerprint);
CREATE INDEX IF NOT EXISTS idx_questions_type ON questions(question_type);

CREATE TABLE IF NOT EXISTS answers (
    question_id TEXT PRIMARY KEY REFERENCES questions(id) ON DELETE CASCADE,
    answer_text TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    review_status TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS query_cache (
    cache_key TEXT PRIMARY KEY,
    question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    formatted_answer TEXT NOT NULL,
    match_score REAL NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS batch_jobs (
    job_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    total_count INTEGER NOT NULL,
    completed_ids_json TEXT NOT NULL,
    failed_ids_json TEXT NOT NULL,
    error_log_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kb_chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    source_file TEXT NOT NULL,
    title TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kb_doc_id ON kb_chunks(doc_id);
"""


class Storage:
    """Thread-safe SQLite store with WAL mode, dedup, cache, and batch checkpoints."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # ---- Questions & Deduplication ----

    def upsert_question(self, question: Question) -> tuple[Question, bool]:
        """Insert or merge a question. Returns (stored_question, is_new)."""
        q = populate_fingerprints(question.model_copy(deep=True))
        now = utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, payload_json FROM questions WHERE fingerprint = ?",
                (q.fingerprint,),
            ).fetchone()
            if row is not None:
                existing = Question.model_validate_json(row["payload_json"])
                # Preserve reference_answer or richer assets if newly observed
                updated = False
                if q.reference_answer and not existing.reference_answer:
                    existing.reference_answer = q.reference_answer
                    updated = True
                if len(q.images) > len(existing.images):
                    existing.images = q.images
                    updated = True
                if updated:
                    conn.execute(
                        "UPDATE questions SET payload_json = ?, updated_at = ? WHERE id = ?",
                        (existing.model_dump_json(), now, existing.id),
                    )
                return existing, False

            conn.execute(
                """
                INSERT INTO questions (id, fingerprint, stem_fingerprint, question_type, stem, payload_json, is_incomplete, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    q.id,
                    q.fingerprint,
                    q.stem_fingerprint,
                    q.question_type.value,
                    q.stem,
                    q.model_dump_json(),
                    1 if q.is_incomplete else 0,
                    now,
                    now,
                ),
            )
            return q, True

    def upsert_questions(self, questions: list[Question]) -> dict[str, Any]:
        inserted = 0
        deduped = 0
        stored: list[Question] = []
        for q in questions:
            sq, is_new = self.upsert_question(q)
            stored.append(sq)
            if is_new:
                inserted += 1
            else:
                deduped += 1
        return {
            "total": len(questions),
            "inserted": inserted,
            "deduped": deduped,
            "questions": stored,
        }

    def get_question(self, question_id: str) -> Question | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM questions WHERE id = ?", (question_id,)
            ).fetchone()
            return Question.model_validate_json(row["payload_json"]) if row else None

    def list_questions(
        self,
        only_unsolved: bool = False,
        question_ids: list[str] | None = None,
        limit: int = 500,
    ) -> list[QuestionWithAnswer]:
        sql = """
            SELECT q.payload_json AS q_json, a.payload_json AS a_json
            FROM questions q
            LEFT JOIN answers a ON q.id = a.question_id
        """
        clauses: list[str] = []
        params: list[Any] = []
        if only_unsolved:
            clauses.append("a.question_id IS NULL")
        if question_ids:
            placeholders = ",".join("?" for _ in question_ids)
            clauses.append(f"q.id IN ({placeholders})")
            params.extend(question_ids)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY q.created_at ASC LIMIT ?"
        params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        results: list[QuestionWithAnswer] = []
        for r in rows:
            q = Question.model_validate_json(r["q_json"])
            a = AnswerRecord.model_validate_json(r["a_json"]) if r["a_json"] else None
            results.append(QuestionWithAnswer(question=q, answer=a))
        return results

    # ---- Answers ----

    def save_answer(self, answer: AnswerRecord) -> AnswerRecord:
        now = utc_now_iso()
        record = answer.model_copy(update={"updated_at": now})
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO answers (question_id, answer_text, payload_json, review_status, confidence, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(question_id) DO UPDATE SET
                    answer_text = excluded.answer_text,
                    payload_json = excluded.payload_json,
                    review_status = excluded.review_status,
                    confidence = excluded.confidence,
                    updated_at = excluded.updated_at
                """,
                (
                    record.question_id,
                    record.answer_text,
                    record.model_dump_json(),
                    record.review_status.value,
                    record.confidence,
                    now,
                ),
            )
            # Invalidate query cache entries pointing to this question
            conn.execute("DELETE FROM query_cache WHERE question_id = ?", (record.question_id,))
        return record

    def get_answer(self, question_id: str) -> AnswerRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM answers WHERE question_id = ?", (question_id,)
            ).fetchone()
            return AnswerRecord.model_validate_json(row["payload_json"]) if row else None

    # ---- Lookup & Query Cache ----

    def find_best_match(
        self,
        title: str,
        options: list[OptionItem],
        qtype: QuestionType = QuestionType.UNKNOWN,
        min_similarity: float = 0.80,
    ) -> tuple[Question, AnswerRecord, float] | None:
        """
        Look up the best matching answered question:
        1. Exact option-order-invariant fingerprint match (when type & options known)
        2. Exact normalized stem fingerprint match
        3. Fuzzy stem similarity match (>= min_similarity)
        """
        stem_fp = compute_stem_fingerprint(title)
        with self._connect() as conn:
            # 1. Exact full fingerprint (if type is known)
            if qtype != QuestionType.UNKNOWN:
                fp = compute_question_fingerprint(title, qtype, options)
                row = conn.execute(
                    """
                    SELECT q.payload_json AS q_json, a.payload_json AS a_json
                    FROM questions q JOIN answers a ON q.id = a.question_id
                    WHERE q.fingerprint = ?
                    """,
                    (fp,),
                ).fetchone()
                if row:
                    return (
                        Question.model_validate_json(row["q_json"]),
                        AnswerRecord.model_validate_json(row["a_json"]),
                        1.0,
                    )

            # 2. Exact stem fingerprint match
            rows = conn.execute(
                """
                SELECT q.payload_json AS q_json, a.payload_json AS a_json
                FROM questions q JOIN answers a ON q.id = a.question_id
                WHERE q.stem_fingerprint = ?
                """,
                (stem_fp,),
            ).fetchall()
            if rows:
                # Disambiguate identical stems by option-set overlap + question type!
                best = None
                best_score = -1.0
                for r in rows:
                    q = Question.model_validate_json(r["q_json"])
                    a = AnswerRecord.model_validate_json(r["a_json"])
                    overlap = option_set_overlap(options, q.options) if options and q.options else 0.0
                    # If both query and stored question have options but zero overlap, penalize heavily
                    if options and q.options and overlap == 0.0:
                        score = 0.25
                    else:
                        score = 0.80 + 0.16 * overlap
                        if not options or not q.options:
                            score = 0.94
                    if qtype != QuestionType.UNKNOWN and q.question_type == qtype:
                        score += 0.04
                    if score > best_score:
                        best_score = score
                        best = (q, a, min(1.0, score))
                if best and best_score >= 0.50:
                    return best

            # 3. Fuzzy stem match across answered questions
            all_rows = conn.execute(
                """
                SELECT q.payload_json AS q_json, a.payload_json AS a_json
                FROM questions q JOIN answers a ON q.id = a.question_id
                """
            ).fetchall()
            best_fuzzy = None
            best_sim = 0.0
            q_ascii_tokens = set(re.findall(r"[a-z0-9]+", title.lower()))
            for r in all_rows:
                q = Question.model_validate_json(r["q_json"])
                sim = text_similarity(title, q.stem)
                if sim < min_similarity:
                    continue
                if options and q.options:
                    overlap = option_set_overlap(options, q.options)
                    # Different option sets -> cannot be the same choice question (e.g. PC vs SP)!
                    if overlap < 0.25:
                        continue
                    combined = 0.7 * sim + 0.3 * overlap
                else:
                    # For non-option questions, guard against differing technical tokens (e.g. PC vs SP, 4kHz vs 8kHz)
                    cand_ascii = set(re.findall(r"[a-z0-9]+", q.stem.lower()))
                    if q_ascii_tokens and cand_ascii and q_ascii_tokens != cand_ascii:
                        continue
                    combined = sim
                if combined > best_sim:
                    best_sim = combined
                    best_fuzzy = (q, AnswerRecord.model_validate_json(r["a_json"]), min(1.0, combined))
            return best_fuzzy

    def get_cached_query(self, cache_key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT question_id, formatted_answer, match_score, hit_count FROM query_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE query_cache SET hit_count = hit_count + 1 WHERE cache_key = ?",
                (cache_key,),
            )
            return dict(row)

    def put_cached_query(
        self, cache_key: str, question_id: str, formatted_answer: str, match_score: float
    ) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO query_cache (cache_key, question_id, formatted_answer, match_score, hit_count, updated_at)
                VALUES (?, ?, ?, ?, 0, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    question_id = excluded.question_id,
                    formatted_answer = excluded.formatted_answer,
                    match_score = excluded.match_score,
                    updated_at = excluded.updated_at
                """,
                (cache_key, question_id, formatted_answer, match_score, now),
            )

    # ---- Batch Checkpoints (断点续传) ----

    def save_job_checkpoint(
        self,
        job_id: str,
        status: str,
        total_count: int,
        completed_ids: list[str],
        failed_ids: list[str],
        error_log: list[str],
    ) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO batch_jobs (job_id, status, total_count, completed_ids_json, failed_ids_json, error_log_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status = excluded.status,
                    total_count = excluded.total_count,
                    completed_ids_json = excluded.completed_ids_json,
                    failed_ids_json = excluded.failed_ids_json,
                    error_log_json = excluded.error_log_json,
                    updated_at = excluded.updated_at
                """,
                (
                    job_id,
                    status,
                    total_count,
                    json.dumps(completed_ids, ensure_ascii=False),
                    json.dumps(failed_ids, ensure_ascii=False),
                    json.dumps(error_log, ensure_ascii=False),
                    now,
                    now,
                ),
            )

    def get_job_checkpoint(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM batch_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                return None
            return {
                "job_id": row["job_id"],
                "status": row["status"],
                "total_count": row["total_count"],
                "completed_ids": json.loads(row["completed_ids_json"]),
                "failed_ids": json.loads(row["failed_ids_json"]),
                "error_log": json.loads(row["error_log_json"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }

    # ---- Local Knowledge Base chunks ----

    def replace_kb_doc_chunks(self, doc_id: str, chunks: list[EvidenceChunk]) -> int:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute("DELETE FROM kb_chunks WHERE doc_id = ?", (doc_id,))
            for ch in chunks:
                chunk_id = f"{doc_id}#{ch.chunk_index}"
                conn.execute(
                    """
                    INSERT INTO kb_chunks (chunk_id, doc_id, source_file, title, chunk_index, content, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (chunk_id, doc_id, ch.source_file, ch.title, ch.chunk_index, ch.content, now),
                )
        return len(chunks)

    def load_all_kb_chunks(self) -> list[EvidenceChunk]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT doc_id, source_file, title, chunk_index, content FROM kb_chunks ORDER BY doc_id, chunk_index"
            ).fetchall()
        return [
            EvidenceChunk(
                doc_id=r["doc_id"],
                source_file=r["source_file"],
                title=r["title"],
                chunk_index=r["chunk_index"],
                content=r["content"],
            )
            for r in rows
        ]

    def stats(self) -> dict[str, int]:
        with self._connect() as conn:
            q_cnt = conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
            a_cnt = conn.execute("SELECT COUNT(*) FROM answers").fetchone()[0]
            approved_cnt = conn.execute(
                "SELECT COUNT(*) FROM answers WHERE review_status IN (?, ?)",
                (ReviewStatus.APPROVED.value, ReviewStatus.EDITED.value),
            ).fetchone()[0]
            kb_cnt = conn.execute("SELECT COUNT(*) FROM kb_chunks").fetchone()[0]
            cache_hits = conn.execute(
                "SELECT COALESCE(SUM(hit_count), 0) FROM query_cache"
            ).fetchone()[0]
        return {
            "questions": q_cnt,
            "answered": a_cnt,
            "approved": approved_cnt,
            "kb_chunks": kb_cnt,
            "cache_hits": cache_hits,
        }

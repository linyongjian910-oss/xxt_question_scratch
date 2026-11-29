"""Core data models for questions, answers, knowledge base evidence, and API payloads."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class QuestionType(str, Enum):
    SINGLE = "single"
    MULTIPLE = "multiple"
    JUDGEMENT = "judgement"
    COMPLETION = "completion"
    SHORT_ANSWER = "short_answer"
    CALCULATION = "calculation"
    UNKNOWN = "unknown"


class ReviewStatus(str, Enum):
    UNSOLVED = "unsolved"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    EDITED = "edited"
    NEEDS_ATTENTION = "needs_attention"


class OptionItem(BaseModel):
    label: str = Field(default="")  # e.g. "A", "B", "C", "D"
    text: str = Field(default="")
    images: list[str] = Field(default_factory=list)
    formulas: list[str] = Field(default_factory=list)


class ImageAsset(BaseModel):
    src: str
    alt: str = ""
    local_path: str | None = None
    sha256: str | None = None
    location: str = "stem"  # stem | option:<label>


class FormulaAsset(BaseModel):
    raw: str
    latex: str
    location: str = "stem"


class SourceInfo(BaseModel):
    platform: str = "chaoxing"
    course_name: str = ""
    chapter_name: str = ""
    page_title: str = ""
    page_url: str = ""
    source_question_id: str = ""
    captured_at: str = Field(default_factory=utc_now_iso)


class Question(BaseModel):
    id: str = ""
    fingerprint: str = ""
    stem_fingerprint: str = ""
    question_type: QuestionType = QuestionType.UNKNOWN
    stem: str = ""
    raw_html: str = ""
    options: list[OptionItem] = Field(default_factory=list)
    images: list[ImageAsset] = Field(default_factory=list)
    formulas: list[FormulaAsset] = Field(default_factory=list)
    source: SourceInfo = Field(default_factory=SourceInfo)
    is_incomplete: bool = False
    incomplete_reasons: list[str] = Field(default_factory=list)
    reference_answer: str | None = None  # Only populated if extracted from already-graded review pages


class EvidenceChunk(BaseModel):
    doc_id: str
    source_file: str
    title: str
    chunk_index: int
    content: str
    score: float = 0.0


class AnswerRecord(BaseModel):
    question_id: str
    answer_text: str = ""  # Canonical answer content (e.g. option text, '#'-joined for multi, or value)
    answer_items: list[str] = Field(default_factory=list)  # Structured list of answer items/texts
    answer_labels: list[str] = Field(default_factory=list)  # Matched labels for current option order
    explanation: str = ""
    evidence: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    needs_review: bool = False
    review_status: ReviewStatus = ReviewStatus.PENDING_REVIEW
    solver_backend: str = ""
    solver_model: str = ""
    updated_at: str = Field(default_factory=utc_now_iso)


class QuestionWithAnswer(BaseModel):
    question: Question
    answer: AnswerRecord | None = None


class MuJinSearchRequest(BaseModel):
    title: str = ""
    question: str = ""
    options: str | list[str] = ""
    type: str = ""

    def effective_title(self) -> str:
        return (self.title or self.question).strip()


class MuJinSearchResponse(BaseModel):
    code: int
    msg: str
    question: str = ""
    answer: str = ""
    matched_question_id: str | None = None
    match_score: float = 0.0
    cache_hit: bool = False
    explanation: str = ""
    confidence: float = 0.0
    review_status: str = ""
    data: dict[str, Any] | None = None


class IngestHTMLRequest(BaseModel):
    html: str
    source: SourceInfo = Field(default_factory=SourceInfo)
    base_dir: str | None = None
    auto_solve: bool = False


class IngestQuestionsRequest(BaseModel):
    questions: list[Question]


class BatchSolveRequest(BaseModel):
    question_ids: list[str] | None = None
    only_unsolved: bool = True
    batch_size: int | None = None
    job_id: str | None = None


class ReviewUpdateRequest(BaseModel):
    answer_text: str | None = None
    answer_items: list[str] | None = None
    explanation: str | None = None
    review_status: ReviewStatus = ReviewStatus.APPROVED

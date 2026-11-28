"""Text normalization, canonical fingerprinting, and similarity utilities."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from difflib import SequenceMatcher

from .models import OptionItem, Question, QuestionType

_LEADING_NUM_RE = re.compile(
    r"^\s*(?:(?:\d+|[一二三四五六七八九十]+)\s*[\.、\)）]\s*|"
    r"[\[【\(（]\s*(?:单选题|多选题|判断题|填空题|简答题|计算题|单选|多选|判断|填空|简答|计算)"
    r"(?:[\s,，:：]*\d+(?:\.\d+)?\s*分)?\s*[\]】\)）]\s*|"
    r"[\[【\(（]\s*\d+(?:\.\d+)?\s*分\s*[\]】\)）]\s*)+"
)
_TRAILING_SCORE_RE = re.compile(r"\s*[\[【\(（]\s*\d+(?:\.\d+)?\s*分\s*[\]】\)）]\s*$")
_OPTION_PREFIX_RE = re.compile(r"^\s*([A-Ha-hＡ-Ｈａ-ｈ])\s*[\.。．、:：\)）\s]\s*")
_WHITESPACE_RE = re.compile(r"\s+")
_PUNCT_STRIP_RE = re.compile(r"[，,。\.；;：:！!？\?、（）\(\)\[\]【】\"'“”‘’\s]+")


def strip_question_prefix(text: str) -> str:
    """Remove leading question numbers, Chaoxing type/score tags, and trailing score suffixes."""
    if not text:
        return ""
    cleaned = unicodedata.normalize("NFKC", text).strip()
    prev = None
    while prev != cleaned:
        prev = cleaned
        cleaned = _LEADING_NUM_RE.sub("", cleaned).strip()
        cleaned = _TRAILING_SCORE_RE.sub("", cleaned).strip()
    return cleaned


def strip_option_prefix(text: str) -> tuple[str, str]:
    """Return (label, cleaned_text) preserving original option punctuation verbatim."""
    raw = (text or "").strip()
    m = _OPTION_PREFIX_RE.match(raw)
    if m:
        label = unicodedata.normalize("NFKC", m.group(1)).upper()
        return label, raw[m.end() :].strip()
    return "", raw


def normalize_text(text: str) -> str:
    """Normalize text for deduplication and matching (preserves math/alphanumeric tokens)."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text)
    s = strip_question_prefix(s)
    s = s.lower()
    s = _WHITESPACE_RE.sub(" ", s).strip()
    return s


def normalize_loose(text: str) -> str:
    """Aggressive normalization ignoring punctuation and spaces for fuzzy matching."""
    base = normalize_text(text)
    return _PUNCT_STRIP_RE.sub("", base)


def compute_stem_fingerprint(stem: str) -> str:
    """SHA-256 fingerprint of normalized stem (punctuation/whitespace insensitive)."""
    norm = normalize_loose(stem)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]


def compute_question_fingerprint(
    stem: str,
    question_type: QuestionType,
    options: list[OptionItem],
    image_hashes: list[str] | None = None,
) -> str:
    """Compute option-order-invariant canonical fingerprint for deduplication."""
    norm_stem = normalize_loose(stem)
    # Sort normalized option texts so shuffled options produce the SAME fingerprint!
    norm_opts = sorted(normalize_loose(opt.text) for opt in options if opt.text.strip())
    norm_imgs = sorted(h for h in (image_hashes or []) if h)
    payload = f"{question_type.value}|{norm_stem}|{'||'.join(norm_opts)}|{'||'.join(norm_imgs)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def populate_fingerprints(q: Question) -> Question:
    """Ensure question has stem_fingerprint, fingerprint, and stable id."""
    img_hashes = [img.sha256 or img.src for img in q.images]
    q.stem_fingerprint = compute_stem_fingerprint(q.stem)
    q.fingerprint = compute_question_fingerprint(q.stem, q.question_type, q.options, img_hashes)
    if not q.id:
        q.id = f"q_{q.fingerprint[:16]}"
    return q


def text_similarity(a: str, b: str) -> float:
    """Compute normalized similarity score in [0, 1]."""
    na = normalize_loose(a)
    nb = normalize_loose(b)
    if not na and not nb:
        return 1.0
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def option_set_overlap(opts_a: list[OptionItem], opts_b: list[OptionItem]) -> float:
    """Order-invariant Jaccard overlap between two option lists in [0, 1]."""
    set_a = {normalize_loose(o.text) for o in opts_a if o.text.strip()}
    set_b = {normalize_loose(o.text) for o in opts_b if o.text.strip()}
    if not set_a or not set_b:
        return 0.0
    inter = len(set_a & set_b)
    union = len(set_a | set_b)
    return inter / max(1, union)


def parse_options_input(options: str | list[str]) -> list[OptionItem]:
    """Parse MuJin/OCS options string (newline, ###, or || separated) or list into OptionItems."""
    if not options:
        return []
    raw_lines: list[str]
    if isinstance(options, list):
        raw_lines = [str(x).strip() for x in options if str(x).strip()]
    else:
        if "###" in options:
            parts = options.split("###")
        elif "||" in options:
            parts = options.split("||")
        else:
            parts = re.split(r"[\r\n]+", options)
        raw_lines = [line.strip() for line in parts if line.strip()]

    items: list[OptionItem] = []
    for idx, raw in enumerate(raw_lines):
        label, text = strip_option_prefix(raw)
        if not label:
            label = chr(ord("A") + idx) if idx < 26 else str(idx + 1)
        items.append(OptionItem(label=label, text=text))
    return items

"""Answer normalization, option-order-invariant matching, and MuJin response formatting."""

from __future__ import annotations

import re

from .models import AnswerRecord, OptionItem, Question, QuestionType
from .normalize import normalize_loose, normalize_text, text_similarity

_TRUE_TOKENS = {"对", "正确", "是", "true", "t", "√", "yes", "1", "a"}
_FALSE_TOKENS = {"错", "错误", "否", "false", "f", "×", "no", "0", "b"}
_LABEL_ONLY_RE = re.compile(r"^[A-Ha-h](?:\s*[,，、#;；\s]\s*[A-Ha-h])*$")


def normalize_judgement(raw: str) -> str | None:
    """Normalize judgement answer to canonical '正确' or '错误'."""
    token = normalize_loose(raw)
    if token in {"对", "正确", "是", "true", "t", "√", "yes"}:
        return "正确"
    if token in {"错", "错误", "否", "false", "f", "×", "no"}:
        return "错误"
    return None


def match_answer_to_options(
    answer: AnswerRecord,
    question_type: QuestionType,
    query_options: list[OptionItem],
) -> tuple[str, list[str], float]:
    """
    Match a stored AnswerRecord against the current page's option list (which may be shuffled).
    Returns: (mujin_formatted_answer, matched_labels, match_confidence)
    """
    if question_type == QuestionType.JUDGEMENT:
        canonical = normalize_judgement(answer.answer_text)
        if canonical is None and answer.answer_items:
            canonical = normalize_judgement(answer.answer_items[0])
        if canonical is None:
            return answer.answer_text, answer.answer_labels, 0.5
        if query_options:
            for opt in query_options:
                if normalize_judgement(opt.text) == canonical:
                    return opt.text, [opt.label], 1.0
        return canonical, [], 1.0

    if question_type in {QuestionType.COMPLETION, QuestionType.CALCULATION, QuestionType.SHORT_ANSWER}:
        if answer.answer_items:
            joined = "#".join(item.strip() for item in answer.answer_items if item.strip())
            return joined or answer.answer_text, [], 1.0
        return answer.answer_text.strip(), [], 1.0

    # Choice questions (SINGLE / MULTIPLE)
    target_items = [x.strip() for x in answer.answer_items if x.strip()]
    if not target_items and answer.answer_text:
        target_items = [p.strip() for p in re.split(r"[#;\n]+", answer.answer_text) if p.strip()]

    if not query_options:
        # No options provided in query -> return canonical text(s) joined by '#'
        return "#".join(target_items), answer.answer_labels, 0.85

    matched_texts: list[str] = []
    matched_labels: list[str] = []
    scores: list[float] = []

    for item in target_items:
        # Case 1: exact or fuzzy match against option text (order-invariant!)
        best_opt: OptionItem | None = None
        best_score = 0.0
        for opt in query_options:
            score = text_similarity(item, opt.text)
            if score > best_score:
                best_score = score
                best_opt = opt

        if best_opt is not None and best_score >= 0.72:
            if best_opt.label not in matched_labels:
                matched_labels.append(best_opt.label)
                matched_texts.append(best_opt.text)
                scores.append(best_score)
            continue

        # Case 2: fallback if answer item is a bare letter label (e.g. "A")
        if re.fullmatch(r"[A-Ha-h]", item.strip()):
            lbl = item.strip().upper()
            for opt in query_options:
                if opt.label.upper() == lbl and opt.label not in matched_labels:
                    matched_labels.append(opt.label)
                    matched_texts.append(opt.text)
                    scores.append(0.75)
                    break

    if matched_texts:
        # MuJin / OCS expects '#' separated option texts for multi-select!
        return "#".join(matched_texts), matched_labels, sum(scores) / len(scores)

    # Fallback: return stored answer text directly
    return "#".join(target_items), answer.answer_labels, 0.4


def canonicalize_solver_answer(
    question: Question,
    raw_answer_items: list[str],
    raw_answer_text: str,
) -> tuple[str, list[str], list[str]]:
    """
    Convert solver output (which might use letters like 'A' or full option text) into
    option-order-invariant canonical answer texts + matched labels for the source question.
    """
    items = [str(x).strip() for x in raw_answer_items if str(x).strip()]
    if not items and raw_answer_text.strip():
        if question.question_type == QuestionType.MULTIPLE:
            items = [p.strip() for p in re.split(r"[#;；,，、\n]+", raw_answer_text) if p.strip()]
        else:
            items = [raw_answer_text.strip()]

    if question.question_type == QuestionType.JUDGEMENT:
        first = items[0] if items else raw_answer_text
        canon = normalize_judgement(first) or first.strip()
        labels = []
        for opt in question.options:
            if normalize_judgement(opt.text) == canon:
                labels.append(opt.label)
        return canon, [canon], labels

    if question.question_type in {QuestionType.SINGLE, QuestionType.MULTIPLE} and question.options:
        # Expand combined letters like "ABC" -> ["A", "B", "C"] for multiple choice
        expanded: list[str] = []
        for it in items:
            if question.question_type == QuestionType.MULTIPLE and re.fullmatch(r"[A-Ha-h]{2,8}", it):
                expanded.extend(list(it.upper()))
            else:
                expanded.append(it)

        resolved_texts: list[str] = []
        resolved_labels: list[str] = []
        for it in expanded:
            # First check if `it` is a bare option label like "A" or "A."
            m_lbl = re.fullmatch(r"([A-Ha-h])[\.、\)）]?", it.strip())
            if m_lbl:
                lbl = m_lbl.group(1).upper()
                opt_match = next((o for o in question.options if o.label.upper() == lbl), None)
                if opt_match:
                    if opt_match.label not in resolved_labels:
                        resolved_labels.append(opt_match.label)
                        resolved_texts.append(opt_match.text)
                    continue

            # Otherwise match by option content similarity
            best_opt = max(question.options, key=lambda o: text_similarity(it, o.text))
            if text_similarity(it, best_opt.text) >= 0.72:
                if best_opt.label not in resolved_labels:
                    resolved_labels.append(best_opt.label)
                    resolved_texts.append(best_opt.text)
            else:
                resolved_texts.append(it)

        if resolved_texts:
            return "#".join(resolved_texts), resolved_texts, resolved_labels

    # Completion / calculation / short_answer
    cleaned_items = [normalize_text(x) if False else x.strip() for x in items]
    return "#".join(cleaned_items), cleaned_items, []

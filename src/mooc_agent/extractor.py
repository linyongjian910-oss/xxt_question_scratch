"""Chaoxing practice page HTML extractor preserving stems, options, images, formulas, and source."""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import logging
import re
import shutil
import socket
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup, Tag

logger = logging.getLogger("mooc_agent.extractor")

from .models import (
    FormulaAsset,
    ImageAsset,
    OptionItem,
    Question,
    QuestionType,
    SourceInfo,
)
from .normalize import populate_fingerprints, strip_option_prefix, strip_question_prefix

_TYPE_MAP: list[tuple[re.Pattern[str], QuestionType]] = [
    (re.compile(r"多选|multiple", re.I), QuestionType.MULTIPLE),
    (re.compile(r"单选|single", re.I), QuestionType.SINGLE),
    (re.compile(r"判断|是非|judg", re.I), QuestionType.JUDGEMENT),
    (re.compile(r"填空|completion|blank", re.I), QuestionType.COMPLETION),
    (re.compile(r"计算|calculation", re.I), QuestionType.CALCULATION),
    (re.compile(r"简答|论述|问答|short", re.I), QuestionType.SHORT_ANSWER),
]

_CHAOXING_ANSWERTYPE_MAP = {
    "0": QuestionType.SINGLE,
    "1": QuestionType.MULTIPLE,
    "2": QuestionType.COMPLETION,
    "3": QuestionType.JUDGEMENT,
    "4": QuestionType.SHORT_ANSWER,
}

_DATA_URI_RE = re.compile(r"^data:image/(png|jpeg|jpg|gif|webp|svg\+xml);base64,(.+)$", re.I | re.S)
_IMG_TAG_SRC_RE = re.compile(r"""<img[^>]+src=['"]([^'"]+)['"][^>]*>""", re.I)
_RAW_IMG_URL_RE = re.compile(
    r"""https?://[^\s"'<>]+?(?:\.(?:png|jpe?g|gif|webp|bmp)(?:\?[^\s"'<>]*)?|/ananas/latex/p/\d+(?:\?[^\s"'<>]*)?)""",
    re.I,
)


def _is_safe_public_url(url: str) -> bool:
    """Block SSRF against loopback, private, link-local, or non-HTTP(S) addresses."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        if host in {"localhost", "127.0.0.1", "::1"}:
            return False
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                return False
        return True
    except Exception:
        return False


def download_public_image_asset(
    url: str,
    assets_dir: Path | None,
    location: str = "stem",
    alt: str = "",
) -> ImageAsset:
    """Safely download a public CDN image (no cookies/auth) into assets_dir for multimodal AGY solving."""
    asset = ImageAsset(src=url, alt=alt, location=location)
    if assets_dir is None or not _is_safe_public_url(url):
        return asset
    assets_dir.mkdir(parents=True, exist_ok=True)
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True) as client:
            resp = client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200:
                return asset
            ctype = (resp.headers.get("content-type") or "").lower()
            if "image/" not in ctype and not _RAW_IMG_URL_RE.match(url):
                return asset
            raw_bytes = resp.content
            if not raw_bytes or len(raw_bytes) > 5 * 1024 * 1024:
                return asset
            ext = "png"
            if "jpeg" in ctype or "jpg" in ctype or url.lower().endswith((".jpg", ".jpeg")):
                ext = "jpg"
            elif "webp" in ctype or url.lower().endswith(".webp"):
                ext = "webp"
            elif "gif" in ctype or url.lower().endswith(".gif"):
                ext = "gif"
            digest = hashlib.sha256(raw_bytes).hexdigest()
            out_path = assets_dir / f"{digest[:16]}.{ext}"
            if not out_path.exists():
                out_path.write_bytes(raw_bytes)
            asset.sha256 = digest
            asset.local_path = str(out_path.resolve())
            logger.info("Localized public question image: %s -> %s", url[:80], out_path.name)
    except Exception as exc:
        logger.debug("Skipping remote image download (%s): %s", url[:80], exc)
    return asset


def extract_and_localize_inline_images(
    text: str,
    assets_dir: Path | None,
    location: str = "stem",
) -> tuple[str, list[ImageAsset]]:
    """Extract <img src=...> or raw image URLs from MuJin query strings and localize them."""
    if not text:
        return "", []
    found_urls: list[str] = []
    for m in _IMG_TAG_SRC_RE.finditer(text):
        u = m.group(1).strip()
        if u and u not in found_urls:
            found_urls.append(u)
    cleaned = _IMG_TAG_SRC_RE.sub(" [图] ", text)
    for m in _RAW_IMG_URL_RE.finditer(cleaned):
        u = m.group(0).strip()
        if u and u not in found_urls:
            found_urls.append(u)

    assets: list[ImageAsset] = []
    for u in found_urls:
        if _DATA_URI_RE.match(u):
            assets.append(_save_image_asset(u, "", location, assets_dir, None))
        elif u.lower().startswith(("http://", "https://")):
            assets.append(download_public_image_asset(u, assets_dir, location=location))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned, assets


def infer_question_type(raw_type: str, stem: str, options: list[OptionItem]) -> QuestionType:
    """Infer question type from explicit Chaoxing attributes, type badges, stem, or options."""
    if raw_type:
        cleaned = raw_type.strip()
        if cleaned in _CHAOXING_ANSWERTYPE_MAP:
            return _CHAOXING_ANSWERTYPE_MAP[cleaned]
        for pat, qtype in _TYPE_MAP:
            if pat.search(cleaned):
                return qtype

    # Check stem markers like 【单选题】 or (多选题)
    for pat, qtype in _TYPE_MAP:
        if pat.search(stem[:40]):
            return qtype

    # Heuristic fallback from options and stem
    if options:
        opt_texts = {o.text.strip().lower() for o in options}
        if len(options) == 2 and (
            opt_texts <= {"对", "错", "正确", "错误", "true", "false", "√", "×", "t", "f"}
        ):
            return QuestionType.JUDGEMENT
        if re.search(r"多选|哪些|以下正确的有|以下说法正确的有", stem):
            return QuestionType.MULTIPLE
        return QuestionType.SINGLE

    if re.search(r"____+|（\s*）|\(\s*\)|填空", stem):
        return QuestionType.COMPLETION
    if re.search(r"计算|求.*值|求.*容量|求.*带宽|求.*速率|求.*功率|dB|Hz|bps", stem):
        return QuestionType.CALCULATION
    return QuestionType.UNKNOWN


def _save_image_asset(
    src: str,
    alt: str,
    location: str,
    assets_dir: Path | None,
    base_dir: Path | None,
) -> ImageAsset:
    """Persist data-URI or local relative image into assets_dir with SHA-256 hash."""
    asset = ImageAsset(src=src, alt=alt, location=location)
    if assets_dir is None:
        return asset

    assets_dir.mkdir(parents=True, exist_ok=True)
    m = _DATA_URI_RE.match(src.strip())
    if m:
        ext = m.group(1).lower().replace("svg+xml", "svg").replace("jpeg", "jpg")
        try:
            raw_bytes = base64.b64decode(m.group(2))
            digest = hashlib.sha256(raw_bytes).hexdigest()
            out_path = assets_dir / f"{digest[:16]}.{ext}"
            if not out_path.exists():
                out_path.write_bytes(raw_bytes)
            asset.sha256 = digest
            asset.local_path = str(out_path.resolve())
        except Exception:
            pass
        return asset

    # Local path relative to HTML fixture / saved webpage directory
    if not re.match(r"^https?://", src, re.I) and base_dir is not None:
        candidate = (base_dir / src).resolve()
        if candidate.is_file():
            raw_bytes = candidate.read_bytes()
            digest = hashlib.sha256(raw_bytes).hexdigest()
            ext = candidate.suffix.lstrip(".") or "png"
            out_path = assets_dir / f"{digest[:16]}.{ext}"
            if not out_path.exists():
                shutil.copy2(candidate, out_path)
            asset.sha256 = digest
            asset.local_path = str(out_path.resolve())
    return asset


def _extract_formulas_and_text(
    node: Tag,
    location: str,
    formulas: list[FormulaAsset],
    images: list[ImageAsset],
    assets_dir: Path | None,
    base_dir: Path | None,
) -> str:
    """Extract readable text from a DOM fragment while preserving LaTeX formulas and image markers."""
    clone = BeautifulSoup(str(node), "lxml")
    root = clone.body.next if clone.body and clone.body.next else clone

    # 1. MathJax <script type="math/tex">
    for script in clone.find_all("script"):
        stype = (script.get("type") or "").lower()
        if "math/tex" in stype:
            latex = script.get_text(strip=True)
            if latex:
                formulas.append(FormulaAsset(raw=str(script), latex=latex, location=location))
                script.replace_with(f" ${latex}$ ")
        else:
            script.decompose()

    # Remove rendered MathJax preview spans if script already captured them
    for mjx in clone.select(".MathJax_Preview, .MathJax, .MathJax_Display, mjx-assistive-mml"):
        mjx.decompose()

    # 2. Images FIRST (including formula images with data-latex AND circuit diagrams)
    for img in clone.find_all("img"):
        src = str(img.get("src") or img.get("data-original") or "").strip()
        alt = str(img.get("alt") or img.get("title") or "").strip()
        data_latex = str(img.get("data-latex") or "").strip()
        if data_latex:
            formulas.append(FormulaAsset(raw=str(img), latex=data_latex, location=location))
        if src:
            asset = _save_image_asset(src, alt, location, assets_dir, base_dir)
            images.append(asset)
        marker = f" ${data_latex}$ " if data_latex else (f" [图:{alt}] " if alt else " [图] ")
        img.replace_with(marker)

    # 3. Non-image elements with data-latex / data-formula attributes
    for elem in clone.find_all(attrs={"data-latex": True}):
        latex = str(elem.get("data-latex", "")).strip()
        if latex:
            formulas.append(FormulaAsset(raw=str(elem), latex=latex, location=location))
            elem.replace_with(f" ${latex}$ ")

    # 4. KaTeX annotation
    for katex in clone.select(".katex"):
        ann = katex.select_one('annotation[encoding="application/x-tex"]')
        if ann:
            latex = ann.get_text(strip=True)
            formulas.append(FormulaAsset(raw=str(katex), latex=latex, location=location))
            katex.replace_with(f" ${latex}$ ")

    # 5. Inline <math> (MathML)
    for math_tag in clone.find_all("math"):
        ann = math_tag.find("annotation")
        latex = ann.get_text(strip=True) if ann else math_tag.get_text(" ", strip=True)
        if latex:
            formulas.append(FormulaAsset(raw=str(math_tag), latex=latex, location=location))
            math_tag.replace_with(f" ${latex}$ ")

    # 6. Inline text formulas already written with $...$ or \(...\)
    text = clone.get_text(" ", strip=True)
    for m in re.finditer(r"\$([^$]+)\$|\\\((.+?)\\\)", text):
        latex = (m.group(1) or m.group(2) or "").strip()
        if latex and not any(f.latex == latex and f.location == location for f in formulas):
            formulas.append(FormulaAsset(raw=m.group(0), latex=latex, location=location))

    text = re.sub(r"\s+", " ", text).strip()
    return text


def _find_question_containers(soup: BeautifulSoup) -> list[Tag]:
    """Locate Chaoxing question blocks across classic & new practice templates."""
    selectors = [
        ".questionLi",
        'div[id^="question"]',
        ".TiMu.newTiMu",
        ".TiMu",
        ".singleQuesId",
        ".mark_item",
        ".Py-mian1",
        ".padBom50",
        "[data-question-id]",
    ]
    for sel in selectors:
        found = soup.select(sel)
        if found:
            # Avoid nested duplicates if .TiMu wraps .questionLi or vice versa
            top_level: list[Tag] = []
            found_set = set(found)
            for tag in found:
                if not any(parent in found_set for parent in tag.parents):
                    top_level.append(tag)
            if top_level:
                return top_level
    return []


def _extract_single_question(
    block: Tag,
    source: SourceInfo,
    assets_dir: Path | None,
    base_dir: Path | None,
) -> Question:
    formulas: list[FormulaAsset] = []
    images: list[ImageAsset] = []

    # Question ID & explicit type attributes
    source_qid = str(
        block.get("data")
        or block.get("data-question-id")
        or block.get("id")
        or ""
    ).strip()

    raw_type = str(block.get("typename") or block.get("data-type") or "").strip()
    type_input = block.select_one('input[name^="answertype"]')
    if not raw_type and type_input and type_input.get("value"):
        raw_type = str(type_input.get("value"))
    type_badge = block.select_one(".colorShallow, .newZy_TItle .type, .Zy_TItle .type, .qtype")
    if not raw_type and type_badge:
        raw_type = type_badge.get_text(" ", strip=True)

    # Stem container
    stem_node = (
        block.select_one(".mark_name")
        or block.select_one(".Zy_TItle .clearfix")
        or block.select_one(".Zy_TItle")
        or block.select_one(".stem")
    )
    raw_stem = ""
    if stem_node is not None:
        raw_stem = _extract_formulas_and_text(
            stem_node, "stem", formulas, images, assets_dir, base_dir
        )

    # Options
    option_nodes: Iterable[Tag] = (
        block.select(".mark_letter li")
        or block.select(".stem_answer .answerBg")
        or block.select(".stem_answer .answer_p")
        or block.select(".Zy_ulTop li")
        or block.select(".options li")
    )
    options: list[OptionItem] = []
    for idx, opt_node in enumerate(option_nodes):
        opt_formulas: list[FormulaAsset] = []
        opt_images: list[ImageAsset] = []
        opt_raw = _extract_formulas_and_text(
            opt_node, f"option:{chr(ord('A') + idx)}", opt_formulas, opt_images, assets_dir, base_dir
        )
        formulas.extend(opt_formulas)
        images.extend(opt_images)
        label, cleaned_opt = strip_option_prefix(opt_raw)
        if not label:
            label = chr(ord("A") + idx) if idx < 26 else str(idx + 1)
        if cleaned_opt or opt_images:
            options.append(
                OptionItem(
                    label=label,
                    text=cleaned_opt,
                    images=[img.local_path or img.src for img in opt_images],
                    formulas=[f.latex for f in opt_formulas],
                )
            )

    qtype = infer_question_type(raw_type, raw_stem, options)
    clean_stem = strip_question_prefix(raw_stem)

    # Extract reference answer if present on an already-graded review page
    ref_answer = None
    ref_node = block.select_one(".rightAnswerContent, .Py_answer .rightAnswer, .reference-answer")
    if ref_node is not None:
        ref_text = ref_node.get_text(" ", strip=True)
        ref_text = re.sub(r"^(?:正确答案|参考答案)\s*[:：]\s*", "", ref_text).strip()
        if ref_text:
            ref_answer = ref_text

    # Detect incomplete questions
    incomplete_reasons: list[str] = []
    if not clean_stem or len(clean_stem.replace("[图]", "").strip()) < 2 and not images:
        incomplete_reasons.append("empty_or_too_short_stem")
    if qtype in {QuestionType.SINGLE, QuestionType.MULTIPLE} and len(options) < 2:
        incomplete_reasons.append("missing_options_for_choice_question")
    if qtype == QuestionType.UNKNOWN:
        incomplete_reasons.append("unknown_question_type")
    for img in images:
        if not img.src or img.src.startswith("broken://"):
            incomplete_reasons.append(f"invalid_image_src:{img.src}")

    q_source = source.model_copy(update={"source_question_id": source_qid})
    question = Question(
        question_type=qtype,
        stem=clean_stem,
        raw_html=str(block),
        options=options,
        images=images,
        formulas=formulas,
        source=q_source,
        is_incomplete=bool(incomplete_reasons),
        incomplete_reasons=incomplete_reasons,
        reference_answer=ref_answer,
    )
    return populate_fingerprints(question)


def extract_questions_from_html(
    html: str,
    source: SourceInfo | None = None,
    assets_dir: Path | None = None,
    base_dir: Path | None = None,
) -> list[Question]:
    """Parse a Chaoxing practice HTML document into structured Question models."""
    soup = BeautifulSoup(html, "lxml")
    src = (source or SourceInfo()).model_copy()
    if not src.page_title and soup.title:
        src.page_title = soup.title.get_text(" ", strip=True)

    course_el = soup.select_one(".courseName, .mark_title, h1")
    if not src.course_name and course_el:
        src.course_name = course_el.get_text(" ", strip=True)

    containers = _find_question_containers(soup)
    questions: list[Question] = []
    for block in containers:
        q = _extract_single_question(block, src, assets_dir=assets_dir, base_dir=base_dir)
        questions.append(q)
    return questions

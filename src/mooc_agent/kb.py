"""Local Knowledge Base indexing (MD, TXT, PDF, PPTX, historical JSON) and BM25 retrieval."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Iterable

from .models import EvidenceChunk
from .storage import Storage

_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_ASCII_TOKEN_RE = re.compile(r"[a-z0-9_]+(?:\.[a-z0-9_]+)?")


def tokenize_hybrid(text: str) -> list[str]:
    """Tokenize mixed Chinese + English/math text using ASCII words + CJK unigrams & bigrams."""
    if not text:
        return []
    low = text.lower()
    tokens: list[str] = []
    tokens.extend(_ASCII_TOKEN_RE.findall(low))
    for run in _CJK_RUN_RE.findall(low):
        if len(run) == 1:
            tokens.append(run)
        else:
            # Bigrams capture domain terms like 香农, 带宽, 调制, 采样, 量化
            for i in range(len(run) - 1):
                tokens.append(run[i : i + 2])
            if len(run) <= 4:
                tokens.append(run)
    return tokens


def chunk_text(text: str, max_chars: int = 550, overlap: int = 80) -> list[str]:
    """Split text into paragraph-aware chunks with slight overlap."""
    cleaned = re.sub(r"\r\n?", "\n", text or "").strip()
    if not cleaned:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", cleaned) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for para in paragraphs:
        if len(buf) + len(para) + 2 <= max_chars:
            buf = f"{buf}\n\n{para}".strip()
        else:
            if buf:
                chunks.append(buf)
                tail = buf[-overlap:] if overlap > 0 and len(buf) > overlap else ""
                buf = f"{tail}\n{para}".strip() if tail else para
            else:
                # Single oversized paragraph: hard slice
                start = 0
                while start < len(para):
                    end = min(len(para), start + max_chars)
                    chunks.append(para[start:end].strip())
                    if end >= len(para):
                        break
                    start = max(end - overlap, start + 1)
                buf = ""
    if buf:
        chunks.append(buf)
    return chunks


def read_document_text(path: Path) -> str:
    """Extract plain text from .md, .txt, .pdf, .pptx, or historical Q&A .json."""
    ext = path.suffix.lower()
    if ext in {".md", ".txt", ".rst"}:
        return path.read_text(encoding="utf-8", errors="ignore")

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages = []
        for idx, page in enumerate(reader.pages):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append(f"[Page {idx + 1}]\n{txt}")
        return "\n\n".join(pages)

    if ext == ".pptx":
        from pptx import Presentation

        prs = Presentation(str(path))
        slides = []
        for idx, slide in enumerate(prs.slides):
            lines = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text:
                    lines.append(shape.text.strip())
            if lines:
                slides.append(f"[Slide {idx + 1}]\n" + "\n".join(lines))
        return "\n\n".join(slides)

    if ext == ".json":
        data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        items = data if isinstance(data, list) else data.get("questions", [])
        blocks = []
        for it in items:
            if isinstance(it, dict):
                stem = it.get("stem") or it.get("question") or ""
                ans = it.get("answer") or it.get("reference_answer") or ""
                exp = it.get("explanation") or ""
                if stem:
                    blocks.append(f"题目: {stem}\n答案: {ans}\n解析: {exp}".strip())
        return "\n\n".join(blocks)

    return ""


class LocalKnowledgeBase:
    """SQLite-backed local knowledge base with BM25 hybrid retrieval."""

    SUPPORTED_EXTS = {".md", ".txt", ".pdf", ".pptx", ".json"}

    def __init__(self, storage: Storage) -> None:
        self.storage = storage
        self._chunks_cache: list[EvidenceChunk] | None = None

    def invalidate_cache(self) -> None:
        self._chunks_cache = None

    def index_file(self, path: Path | str) -> int:
        p = Path(path).resolve()
        if not p.is_file() or p.suffix.lower() not in self.SUPPORTED_EXTS:
            return 0
        raw_text = read_document_text(p)
        if not raw_text.strip():
            return 0
        doc_id = hashlib.sha256(str(p).encode("utf-8")).hexdigest()[:16]
        pieces = chunk_text(raw_text)
        chunks = [
            EvidenceChunk(
                doc_id=doc_id,
                source_file=str(p),
                title=p.name,
                chunk_index=i,
                content=piece,
            )
            for i, piece in enumerate(pieces)
        ]
        count = self.storage.replace_kb_doc_chunks(doc_id, chunks)
        self.invalidate_cache()
        return count

    def index_directory(self, directory: Path | str) -> dict[str, int]:
        root = Path(directory)
        if not root.exists():
            return {"files": 0, "chunks": 0}
        files = 0
        total_chunks = 0
        for p in sorted(root.rglob("*")):
            if p.is_file() and p.suffix.lower() in self.SUPPORTED_EXTS and not p.name.startswith("."):
                added = self.index_file(p)
                if added > 0:
                    files += 1
                    total_chunks += added
        return {"files": files, "chunks": total_chunks}

    def index_answered_history(self) -> int:
        """Index previously verified/reference-answered questions into KB as historical exercises."""
        items = self.storage.list_questions(limit=2000)
        chunks: list[EvidenceChunk] = []
        idx = 0
        for qa in items:
            q = qa.question
            ans_text = (qa.answer.answer_text if qa.answer else "") or (q.reference_answer or "")
            if not ans_text:
                continue
            exp = qa.answer.explanation if qa.answer else ""
            content = f"历史习题: {q.stem}\n参考答案: {ans_text}"
            if exp:
                content += f"\n解析: {exp}"
            chunks.append(
                EvidenceChunk(
                    doc_id="history_qa",
                    source_file="local_history",
                    title="历史习题库",
                    chunk_index=idx,
                    content=content,
                )
            )
            idx += 1
        count = self.storage.replace_kb_doc_chunks("history_qa", chunks)
        self.invalidate_cache()
        return count

    def _get_chunks(self) -> list[EvidenceChunk]:
        if self._chunks_cache is None:
            self._chunks_cache = self.storage.load_all_kb_chunks()
        return self._chunks_cache

    def search(self, query: str, top_k: int = 3, min_score: float = 0.2) -> list[EvidenceChunk]:
        """BM25 search over indexed KB chunks."""
        if top_k <= 0:
            return []
        chunks = self._get_chunks()
        if not chunks:
            return []
        q_tokens = tokenize_hybrid(query)
        if not q_tokens:
            return []

        doc_tokens = [tokenize_hybrid(f"{c.title} {c.content}") for c in chunks]
        n_docs = len(doc_tokens)
        avg_len = sum(len(dt) for dt in doc_tokens) / max(1, n_docs)

        # Document frequency
        df: Counter[str] = Counter()
        for dt in doc_tokens:
            for tok in set(dt):
                df[tok] += 1

        k1 = 1.5
        b = 0.75
        scored: list[EvidenceChunk] = []
        unique_q = list(dict.fromkeys(q_tokens))
        for ch, dt in zip(chunks, doc_tokens):
            if not dt:
                continue
            tf = Counter(dt)
            dl = len(dt)
            score = 0.0
            for tok in unique_q:
                freq = tf.get(tok, 0)
                if freq == 0:
                    continue
                n_qi = df.get(tok, 0)
                idf = math.log(1.0 + (n_docs - n_qi + 0.5) / (n_qi + 0.5))
                denom = freq + k1 * (1.0 - b + b * dl / max(1.0, avg_len))
                score += idf * (freq * (k1 + 1.0)) / denom
            if score >= min_score:
                scored.append(ch.model_copy(update={"score": round(score, 4)}))

        scored.sort(key=lambda c: c.score, reverse=True)
        return scored[:top_k]

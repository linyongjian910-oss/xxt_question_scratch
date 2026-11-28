"""Structured logging with automatic secret/cookie/token redaction."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Pattern

_SECRET_PATTERNS: list[tuple[Pattern[str], str]] = [
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"',;]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:api[_-]?key|access[_-]?token|auth[_-]?token|token|password|passwd|secret|cookie|set-cookie)\s*[:=]\s*['\"]?)([^'\"\s;,\n]+)"), r"\1[REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"), "[REDACTED_API_KEY]"),
    # Chaoxing session cookies if ever accidentally pasted into payloads
    (re.compile(r"(?i)\b(vc3|uf|_d|fid|UID|lv)\s*=\s*[^;\s\"']+"), r"\1=[REDACTED]"),
]


def redact_secrets(text: str) -> str:
    """Redact credentials, cookies, tokens, and API keys from arbitrary text."""
    if not text:
        return text
    result = text
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


class RedactingFilter(logging.Filter):
    """Logging filter that scrubs secrets from both raw and formatted log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            record.msg = redact_secrets(rendered)
            record.args = None
        except Exception:
            if isinstance(record.msg, str):
                record.msg = redact_secrets(record.msg)
        return True


def setup_logging(log_dir: Path | None = None, level: int = logging.INFO) -> logging.Logger:
    """Configure application logger with secret redaction."""
    logger = logging.getLogger("mooc_agent")
    logger.setLevel(level)
    logger.propagate = False

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    redactor = RedactingFilter()

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(redactor)
    logger.addHandler(stream_handler)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_dir / "mooc_agent.log", encoding="utf-8")
        file_handler.setFormatter(formatter)
        file_handler.addFilter(redactor)
        logger.addHandler(file_handler)

    return logger

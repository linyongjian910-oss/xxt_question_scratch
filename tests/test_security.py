"""Security and compliance tests: localhost enforcement, secret redaction, no secret persistence."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from mooc_agent.config import AppConfig, load_config
from mooc_agent.logging_utils import RedactingFilter, redact_secrets


def test_localhost_only_policy() -> None:
    cfg = AppConfig(host="127.0.0.1")
    assert cfg.host == "127.0.0.1"
    assert AppConfig(host="localhost").host == "localhost"
    assert AppConfig(host="::1").host == "::1"

    for forbidden in ("0.0.0.0", "192.168.1.10", "example.com"):
        with pytest.raises(ValueError, match="localhost"):
            AppConfig(host=forbidden)


def test_refuses_secrets_in_config_file(tmp_path: Path) -> None:
    bad_cfg = tmp_path / "config.json"
    bad_cfg.write_text(json.dumps({"host": "127.0.0.1", "api_key": "sk-test1234567890abcdef"}), encoding="utf-8")
    with pytest.raises(ValueError, match="Refusing to load secrets"):
        load_config(bad_cfg)


def test_secret_redaction_covers_tokens_keys_and_cookies() -> None:
    sample = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secretpayload "
        "api_key=sk-1234567890abcdefghijklmnop "
        "password=mySuperSecret123 "
        "Cookie: UID=987654; uf=abc123def; vc3=xyz987token; _d=1700000000"
    )
    redacted = redact_secrets(sample)
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
    assert "sk-1234567890" not in redacted
    assert "mySuperSecret123" not in redacted
    assert "987654" not in redacted
    assert "abc123def" not in redacted
    assert "xyz987token" not in redacted
    assert "[REDACTED" in redacted


def test_logging_filter_redacts_records() -> None:
    filt = RedactingFilter()
    rec = logging.LogRecord(
        name="mooc_agent",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Failed auth with token=%s and key sk-abcdef1234567890abcd",
        args=("secret_tok_999",),
        exc_info=None,
    )
    assert filt.filter(rec) is True
    rendered = rec.getMessage()
    assert "secret_tok_999" not in rendered
    assert "sk-abcdef1234567890abcd" not in rendered


def test_userscript_is_readonly_and_localhost_only() -> None:
    script = (Path(__file__).resolve().parent.parent / "userscript" / "xxt_practice_collector.user.js").read_text(
        encoding="utf-8"
    )
    assert "127.0.0.1" in script
    assert "document.cookie" not in script
    assert ".submit(" not in script

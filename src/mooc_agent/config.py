"""Configuration management with strict localhost enforcement and secret hygiene."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator

ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

DEFAULT_AGY_CANDIDATES_POSIX = (
    "/Applications/Gemini.app/Contents/Helpers/agy",
    "/Applications/Antigravity.app/Contents/Resources/bin/agy",
    "/usr/local/bin/agy",
    "/opt/homebrew/bin/agy",
    "~/.gemini/antigravity/bin/agy",
    "~/.local/bin/agy",
)


def _windows_agy_candidates() -> list[str]:
    local_app = os.environ.get("LOCALAPPDATA", "")
    user_profile = os.environ.get("USERPROFILE", "")
    out: list[str] = []
    if local_app:
        out.extend(
            [
                str(Path(local_app) / "Programs" / "Gemini" / "agy.exe"),
                str(Path(local_app) / "Programs" / "Antigravity" / "agy.exe"),
                str(Path(local_app) / "Programs" / "Antigravity" / "bin" / "agy.cmd"),
                str(Path(local_app) / "Antigravity" / "bin" / "agy.exe"),
            ]
        )
    if user_profile:
        out.extend(
            [
                str(Path(user_profile) / ".gemini" / "antigravity" / "bin" / "agy.exe"),
                str(Path(user_profile) / ".gemini" / "antigravity" / "bin" / "agy.cmd"),
                str(Path(user_profile) / ".local" / "bin" / "agy.exe"),
            ]
        )
    return out


def discover_agy_binary(configured: str = "") -> str | None:
    """Locate the AGY CLI binary across macOS, Linux, and Windows."""
    candidates: list[str] = []
    if configured:
        candidates.append(configured)
    env_bin = os.environ.get("MOOC_AGENT_AGY_BIN", "").strip()
    if env_bin:
        candidates.append(env_bin)
    for exe_name in ("agy", "agy.exe", "agy.cmd"):
        found_in_path = shutil.which(exe_name)
        if found_in_path:
            candidates.append(found_in_path)
    if os.name == "nt":
        candidates.extend(_windows_agy_candidates())
    else:
        candidates.extend(DEFAULT_AGY_CANDIDATES_POSIX)

    for candidate in candidates:
        p = Path(candidate).expanduser()
        if p.is_file() and (os.name == "nt" or os.access(p, os.X_OK)):
            return str(p)
    return None


class AppConfig(BaseModel):
    """Runtime configuration for MOOC Agent. Never stores credentials or API keys."""

    host: str = Field(default="127.0.0.1")
    port: int = Field(default=8765, ge=1024, le=65535)
    db_path: Path = Field(default=Path("data/mooc_agent.db"))
    assets_dir: Path = Field(default=Path("data/assets"))
    kb_dir: Path = Field(default=Path("data/kb"))
    log_dir: Path = Field(default=Path("logs"))
    solver_backend: str = Field(default="agy")  # agy | openai | mock
    agy_bin: str = Field(default="")
    agy_model: str = Field(default="gemini-3.8-flash-low")
    agy_vision_model: str = Field(default="gemini-3.8-flash-medium")
    agy_batch_size: int = Field(default=6, ge=1, le=20)
    agy_max_concurrency: int = Field(default=3, ge=1, le=6)
    agy_timeout_seconds: int = Field(default=120, ge=5, le=600)
    agy_max_retries: int = Field(default=2, ge=0, le=5)
    kb_top_k: int = Field(default=3, ge=0, le=10)
    allow_live_solve_on_search: bool = Field(default=True)

    @field_validator("host")
    @classmethod
    def validate_localhost_only(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in ALLOWED_LOCAL_HOSTS:
            raise ValueError(
                f"Security policy: server host must be localhost ({sorted(ALLOWED_LOCAL_HOSTS)}), got {value!r}"
            )
        return cleaned

    @field_validator("solver_backend")
    @classmethod
    def validate_backend(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in {"agy", "openai", "mock"}:
            raise ValueError(f"Unsupported solver_backend: {value!r}")
        return cleaned

    def ensure_directories(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        self.kb_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def resolved_agy_bin(self) -> str | None:
        return discover_agy_binary(self.agy_bin)


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load config from JSON file (if present) overlaid with MOOC_AGENT_* env vars."""
    raw: dict[str, Any] = {}
    path = Path(config_path) if config_path else Path(os.environ.get("MOOC_AGENT_CONFIG", "config.json"))
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            # Refuse secret keys in config file
            forbidden = {"api_key", "openai_api_key", "password", "cookie", "token", "secret"}
            present_forbidden = forbidden.intersection({k.lower() for k in loaded.keys()})
            if present_forbidden:
                raise ValueError(
                    f"Refusing to load secrets from config file ({sorted(present_forbidden)}). "
                    "Use environment variables only."
                )
            raw.update(loaded)

    env_map = {
        "MOOC_AGENT_HOST": ("host", str),
        "MOOC_AGENT_PORT": ("port", int),
        "MOOC_AGENT_DB_PATH": ("db_path", Path),
        "MOOC_AGENT_ASSETS_DIR": ("assets_dir", Path),
        "MOOC_AGENT_KB_DIR": ("kb_dir", Path),
        "MOOC_AGENT_LOG_DIR": ("log_dir", Path),
        "MOOC_AGENT_SOLVER_BACKEND": ("solver_backend", str),
        "MOOC_AGENT_AGY_BIN": ("agy_bin", str),
        "MOOC_AGENT_AGY_MODEL": ("agy_model", str),
        "MOOC_AGENT_AGY_BATCH_SIZE": ("agy_batch_size", int),
        "MOOC_AGENT_AGY_TIMEOUT": ("agy_timeout_seconds", int),
        "MOOC_AGENT_AGY_MAX_RETRIES": ("agy_max_retries", int),
        "MOOC_AGENT_KB_TOP_K": ("kb_top_k", int),
    }
    for env_key, (field_name, caster) in env_map.items():
        val = os.environ.get(env_key)
        if val is not None and val.strip() != "":
            raw[field_name] = caster(val.strip())

    cfg = AppConfig(**raw)
    return cfg

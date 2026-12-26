"""Minimal local configuration (API keys and data paths)."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from perfectcrew.core.utils import atomic_write_text

logger = logging.getLogger("perfectcrew.config")

_APP_DIR_ENV = "PERFECTCREW_HOME"
_PROVIDER_ENV_VARS: dict[str, tuple[str, ...]] = {
    "openrouter": ("OPENROUTER_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}


@dataclass
class Config:
    openrouter_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    about: str = ""


def get_app_root() -> Path:
    override = os.environ.get(_APP_DIR_ENV)
    root = Path(override).expanduser() if override else Path.home() / ".perfectcrew"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _config_path() -> Path:
    return get_app_root() / "config.json"


def load_config() -> Config:
    path = _config_path()
    if not path.exists():
        cfg = Config()
        save_config(cfg)
        return cfg
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return Config(
            openrouter_api_key=str(raw.get("openrouter_api_key", "")),
            openai_api_key=str(raw.get("openai_api_key", "")),
            gemini_api_key=str(raw.get("gemini_api_key", "")),
            about=str(raw.get("about", "")),
        )
    except Exception as exc:
        logger.warning(
            "Failed to parse %s (%s); using defaults in memory without overwriting file.",
            path,
            exc,
        )
        return Config()


def save_config(cfg: Config) -> None:
    atomic_write_text(
        _config_path(), json.dumps(asdict(cfg), indent=2) + "\n", mode=0o600
    )


def get_api_key(provider: str, cfg: Config | None = None) -> str:
    cfg = cfg or load_config()
    provider_key = provider.lower()
    stored = {
        "openrouter": cfg.openrouter_api_key,
        "openai": cfg.openai_api_key,
        "google": cfg.gemini_api_key,
    }.get(provider_key, "")
    if stored.strip():
        return stored.strip()
    for env_name in _PROVIDER_ENV_VARS.get(provider_key, ()):
        if val := os.environ.get(env_name, "").strip():
            return val
    return ""


def _mask_secret(raw: str) -> str:
    if not raw:
        return ""
    return f"{raw[:6]}...{raw[-4:]}" if len(raw) > 12 else "••••••"


def redacted_config(cfg: Config | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    return {
        "openrouter_api_key": _mask_secret(cfg.openrouter_api_key),
        "openai_api_key": _mask_secret(cfg.openai_api_key),
        "gemini_api_key": _mask_secret(cfg.gemini_api_key),
        "about": cfg.about,
        "configured": {
            "openrouter": bool(get_api_key("openrouter", cfg)),
            "openai": bool(get_api_key("openai", cfg)),
            "gemini": bool(get_api_key("google", cfg)),
            "about": bool(cfg.about.strip()),
        },
    }

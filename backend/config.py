"""
Configuration settings for YojanaGraph.
"""

from __future__ import annotations

import os
from typing import Mapping


def parse_bool_env(value: str | bool | None, default: bool = False) -> bool:
    """Parse boolean flags cleanly from environment strings or booleans."""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


class Config:
    """Default YojanaGraph runtime configuration."""

    DEMO_MODE: bool = parse_bool_env(os.getenv("DEMO_MODE"), default=False)
    PAN_ENCRYPTION_KEY: str = os.getenv("PAN_ENCRYPTION_KEY", "").strip()


def is_demo_mode(app_config: Mapping[str, object] | None = None) -> bool:
    """Return True only when DEMO_MODE is explicitly enabled in config or environment."""
    if app_config is not None and "DEMO_MODE" in app_config:
        return parse_bool_env(app_config.get("DEMO_MODE"), default=False)  # type: ignore[arg-type]
    return parse_bool_env(os.getenv("DEMO_MODE"), default=False)


def get_pan_encryption_key(app_config: Mapping[str, object] | None = None) -> bytes:
    """
    Return the Fernet encryption key for PAN storage from config or environment (.env).
    Raises RuntimeError if no key is configured.
    """
    key = ""
    if app_config is not None and app_config.get("PAN_ENCRYPTION_KEY"):
        key = str(app_config.get("PAN_ENCRYPTION_KEY", "")).strip()
    if not key:
        key = os.getenv("PAN_ENCRYPTION_KEY", "").strip()
    if not key:
        raise RuntimeError("PAN_ENCRYPTION_KEY is not configured in .env or app config.")
    return key.encode("utf-8")

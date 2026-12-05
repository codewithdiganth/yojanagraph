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


def is_demo_mode(app_config: Mapping[str, object] | None = None) -> bool:
    """Return True only when DEMO_MODE is explicitly enabled in config or environment."""
    if app_config is not None and "DEMO_MODE" in app_config:
        return parse_bool_env(app_config.get("DEMO_MODE"), default=False)  # type: ignore[arg-type]
    return parse_bool_env(os.getenv("DEMO_MODE"), default=False)

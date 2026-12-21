"""All configuration, read from environment variables / `.env` only.

This is the one place that touches the environment, so it can later be swapped for a
secrets manager or host env vars. Secrets are excluded from `repr` so they can't leak into logs.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "csperftracker.sqlite"

# Time zone that stored instants are shown in (the DB itself stores UTC, see core/db/timestamps.py).
LOCAL_TIMEZONE = "Europe/Prague"

_TRUE = frozenset({"1", "true", "yes", "on"})

# Single-user for now. Every user-owned table already carries user_id (see core/db/schema.py).
DEFAULT_USER_ID = "local"


@dataclass(frozen=True)
class Settings:
    faceit_api_key: str = field(default="", repr=False)
    faceit_nickname: str = ""
    leetify_api_key: str = field(default="", repr=False)
    steam64_id: str = ""
    suunto_enabled: bool = False  # private opt-in, off by default (CLAUDE.md, "Suunto")
    suunto_email: str = ""
    suunto_password: str = field(default="", repr=False)
    # Constants of Suunto's private app backend (see sources/suunto/totp.py); kept out of git.
    suunto_totp_part1: str = field(default="", repr=False)
    suunto_totp_part2: str = field(default="", repr=False)
    suunto_totp_xor_key: str = field(default="", repr=False)
    db_path: Path = DEFAULT_DB_PATH
    user_id: str = DEFAULT_USER_ID


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Build settings from `environ`, or from `.env` plus the process environment if None.

    Real environment variables win over `.env` values.
    """
    if environ is None:
        load_dotenv(PROJECT_ROOT / ".env")
        environ = os.environ

    def get(name: str) -> str:
        return environ.get(name, "").strip()

    db_path = get("DB_PATH")
    return Settings(
        faceit_api_key=get("FACEIT_API_KEY"),
        faceit_nickname=get("FACEIT_NICKNAME"),
        leetify_api_key=get("LEETIFY_API_KEY"),
        steam64_id=get("STEAM64_ID"),
        suunto_enabled=get("SUUNTO_ENABLED").lower() in _TRUE,
        suunto_email=get("SUUNTO_EMAIL"),
        suunto_password=get("SUUNTO_PASSWORD"),
        suunto_totp_part1=get("SUUNTO_TOTP_PART1"),
        suunto_totp_part2=get("SUUNTO_TOTP_PART2"),
        suunto_totp_xor_key=get("SUUNTO_TOTP_XOR_KEY"),
        # A relative DB_PATH is relative to the project root, not the current directory.
        db_path=PROJECT_ROOT / db_path if db_path else DEFAULT_DB_PATH,
        user_id=get("USER_ID") or DEFAULT_USER_ID,
    )

"""Environment helpers, New York timezone utilities, and live service errors."""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CACHE_DIR = ROOT / "backend" / "runtime" / "cache"
FIXTURES_DIR = ROOT / "backend" / "tests" / "fixtures"
NY_TZ = ZoneInfo("America/New_York")


class LiveExternalError(RuntimeError):
    """Raised when an external data source fails or returns invalid data."""


class LiveNotConfiguredError(LiveExternalError):
    """Raised when a required server-side API key is not configured."""


class ScheduleUnavailableError(ValueError):
    """Raised when the requested date falls outside the current GTFS calendar."""


def load_local_env(env_path: Path | None = None) -> None:
    """Load key=value pairs from .env without overriding existing environment variables."""
    path = env_path or (ROOT / ".env")
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if (val.startswith('"') and val.endswith('"')) or (
            val.startswith("'") and val.endswith("'")
        ):
            val = val[1:-1]
        if key and not os.environ.get(key):
            os.environ[key] = val


def get_bustime_api_key() -> str | None:
    """Return MTA_BUSTIME_API_KEY from environment/.env, or None if unset."""
    load_local_env()
    val = os.environ.get("MTA_BUSTIME_API_KEY", "").strip()
    return val or None


def get_ny_app_token() -> str | None:
    """Return NY_APP_TOKEN from environment/.env, or None if unset."""
    load_local_env()
    val = os.environ.get("NY_APP_TOKEN", "").strip()
    return val or None


def is_fake_mode() -> bool:
    """Return True when LIVE_FAKE_DATA=1 is enabled for offline tests/E2E."""
    return os.environ.get("LIVE_FAKE_DATA", "").strip().lower() in {"1", "true", "yes"}


def now_ny() -> datetime:
    """Current wall-clock datetime in America/New_York."""
    return datetime.now(NY_TZ)


def today_ny() -> str:
    """Today's YYYY-MM-DD date in America/New_York."""
    return now_ny().strftime("%Y-%m-%d")


def tomorrow_ny() -> str:
    """Tomorrow's YYYY-MM-DD date in America/New_York."""
    return (now_ny() + timedelta(days=1)).strftime("%Y-%m-%d")

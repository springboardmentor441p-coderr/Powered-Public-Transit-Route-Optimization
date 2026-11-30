"""Daily Manhattan GTFS client reusing src/predict.py schedule builders.

Downloads the current MTA Manhattan bus GTFS archive once per New York day
into backend/runtime/cache/ and computes hourly trips_starting, trips_running,
and service_hours using src.predict._feed_from_zip, build_schedule_for_range,
and _detect_holiday_schedule without duplicating schedule logic.
"""

from __future__ import annotations

import hashlib
import json
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

from backend.app.live.env import (
    DEFAULT_CACHE_DIR,
    FIXTURES_DIR,
    LiveExternalError,
    ScheduleUnavailableError,
    is_fake_mode,
    today_ny,
)
from backend.app.live.ridership_client import load_study_route_map
from src.build_schedule import GTFSFeed
from src.predict import _detect_holiday_schedule, _feed_from_zip, build_schedule_for_range

MTA_GTFS_URL = "https://rrgtfsfeeds.s3.amazonaws.com/gtfs_m.zip"
TIMEOUT_SECONDS = 120

_FEED_CACHE: dict[tuple[str, str], GTFSFeed] = {}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _inspect_calendar_bounds(zip_path: Path) -> tuple[str | None, str | None, set[str], str | None]:
    """Return (service_start_ymd, service_end_ymd, explicit_added_dates, feed_version)."""
    with zipfile.ZipFile(zip_path) as z:
        names = set(z.namelist())
        cal = pd.read_csv(z.open("calendar.txt"), dtype=str) if "calendar.txt" in names else None
        cd = (
            pd.read_csv(z.open("calendar_dates.txt"), dtype=str)
            if "calendar_dates.txt" in names
            else None
        )
        fi = pd.read_csv(z.open("feed_info.txt"), dtype=str) if "feed_info.txt" in names else None

    starts: list[str] = []
    ends: list[str] = []
    added_dates: set[str] = set()
    if cal is not None and not cal.empty:
        starts.append(str(cal["start_date"].min()))
        ends.append(str(cal["end_date"].max()))
    if cd is not None and not cd.empty:
        adds = cd[cd["exception_type"] == "1"]["date"].astype(str)
        if not adds.empty:
            added_dates.update(adds.tolist())
            starts.append(str(adds.min()))
            ends.append(str(adds.max()))

    s_min = min(starts) if starts else None
    s_max = max(ends) if ends else None
    fmt = lambda d: f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d and len(d) == 8 else d
    fv = None
    if fi is not None and not fi.empty and "feed_version" in fi.columns:
        fv = str(fi["feed_version"].iloc[0])
    return fmt(s_min), fmt(s_max), added_dates, fv


def ensure_current_gtfs(
    cache_dir: Path | None = None,
    force_refresh: bool = False,
) -> dict:
    """Ensure today's Manhattan GTFS zip is cached and return its metadata."""
    if is_fake_mode():
        zip_path = FIXTURES_DIR / "live_gtfs.zip"
        if not zip_path.is_file():
            raise LiveExternalError("Missing fixture GTFS zip for LIVE_FAKE_DATA mode.")
        s_min, s_max, _, fv = _inspect_calendar_bounds(zip_path)
        return {
            "zip_path": str(zip_path),
            "source_url": "fixture://live_gtfs.zip",
            "download_date": today_ny(),
            "downloaded_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sha256": _sha256_file(zip_path),
            "service_start": s_min,
            "service_end": s_max,
            "feed_version": fv,
            "cache_age_seconds": 0.0,
        }

    cdir = cache_dir or DEFAULT_CACHE_DIR
    cdir.mkdir(parents=True, exist_ok=True)
    zip_path = cdir / "gtfs_manhattan_current.zip"
    meta_path = cdir / "gtfs_manhattan_meta.json"
    ny_today = today_ny()

    if not force_refresh and zip_path.is_file() and meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("download_date") == ny_today:
            meta["zip_path"] = str(zip_path)
            meta["cache_age_seconds"] = round(
                max(0.0, time.time() - zip_path.stat().st_mtime), 1
            )
            return meta

    tmp_zip = zip_path.with_suffix(".zip.part")
    try:
        with requests.get(MTA_GTFS_URL, stream=True, timeout=TIMEOUT_SECONDS) as resp:
            resp.raise_for_status()
            with open(tmp_zip, "wb") as fh:
                for chunk in resp.iter_content(1 << 20):
                    if chunk:
                        fh.write(chunk)
        tmp_zip.replace(zip_path)
    except requests.RequestException as exc:
        if tmp_zip.exists():
            tmp_zip.unlink(missing_ok=True)
        raise LiveExternalError(
            f"Unable to download current Manhattan GTFS feed ({type(exc).__name__})."
        ) from exc

    digest = _sha256_file(zip_path)
    s_min, s_max, _, fv = _inspect_calendar_bounds(zip_path)
    meta = {
        "zip_path": str(zip_path),
        "source_url": MTA_GTFS_URL,
        "download_date": ny_today,
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sha256": digest,
        "service_start": s_min,
        "service_end": s_max,
        "feed_version": fv,
        "cache_age_seconds": 0.0,
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def _get_feed(zip_path: Path, digest: str, label: str) -> GTFSFeed:
    key = (str(zip_path), digest)
    if key not in _FEED_CACHE:
        _FEED_CACHE[key] = _feed_from_zip(zip_path, label)
    return _FEED_CACHE[key]


def get_schedule_for_date(
    target_date: str,
    cache_dir: Path | None = None,
    force_refresh: bool = False,
) -> tuple[pd.DataFrame, bool, dict]:
    """Compute hourly trips_starting, trips_running, and service_hours for target_date."""
    meta = ensure_current_gtfs(cache_dir=cache_dir, force_refresh=force_refresh)
    zip_path = Path(meta["zip_path"])
    s_min, s_max, added_dates, _ = _inspect_calendar_bounds(zip_path)
    compact = target_date.replace("-", "")

    in_range = (
        s_min is not None and s_max is not None and s_min <= target_date <= s_max
    ) or (compact in added_dates)
    if not in_range:
        raise ScheduleUnavailableError(
            "not available: date outside the current timetable"
        )

    feed = _get_feed(zip_path, meta["sha256"], meta["download_date"])
    target_dt = datetime.strptime(target_date, "%Y-%m-%d")
    prev_dt = target_dt - timedelta(days=1)
    if feed.get_trip_count(target_dt) == 0 and feed.get_trip_count(prev_dt) == 0:
        raise ScheduleUnavailableError(
            "not available: date outside the current timetable"
        )

    sched_df, holiday_flags = build_schedule_for_range(
        target_date, target_date, str(zip_path)
    )
    study_routes = set(load_study_route_map().values())
    sched_df = sched_df[sched_df["route"].isin(study_routes)].copy()

    # Re-use _detect_holiday_schedule directly via build_schedule_for_range, falling back safely.
    is_hol_sched = bool(
        holiday_flags.get(
            target_date, _detect_holiday_schedule(feed, target_dt, target_date)
        )
    )
    return sched_df.reset_index(drop=True), is_hol_sched, meta


def gtfs_cache_info(cache_dir: Path | None = None) -> dict | None:
    """Return cached GTFS metadata without triggering a download."""
    if is_fake_mode():
        return ensure_current_gtfs(cache_dir=cache_dir)
    cdir = cache_dir or DEFAULT_CACHE_DIR
    zip_path = cdir / "gtfs_manhattan_current.zip"
    meta_path = cdir / "gtfs_manhattan_meta.json"
    if not zip_path.is_file() or not meta_path.is_file():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["zip_path"] = str(zip_path)
    meta["cache_age_seconds"] = round(
        max(0.0, time.time() - zip_path.stat().st_mtime), 1
    )
    return meta

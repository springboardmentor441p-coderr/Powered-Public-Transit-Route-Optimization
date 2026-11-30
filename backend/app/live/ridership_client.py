"""Socrata client for recent MTA Bus Hourly Ridership (dataset gxb3-akrn).

Queries the public New York State Open Data endpoint for Manhattan routes,
maps route codes via reports/route_crosswalk.csv, applies the same validation
rules as src/clean_ridership.py, drops an incomplete latest published day
(>20% fewer route-hours than the preceding day), and caches Parquet files in
backend/runtime/cache/ for 1 hour.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

from backend.app.live.env import (
    DEFAULT_CACHE_DIR,
    FIXTURES_DIR,
    LiveExternalError,
    get_ny_app_token,
    is_fake_mode,
    today_ny,
)

ROOT = Path(__file__).resolve().parents[3]
CROSSWALK_PATH = ROOT / "reports" / "route_crosswalk.csv"
SOCRATA_URL = "https://data.ny.gov/resource/gxb3-akrn.json"
PAGE_SIZE = 50_000
TIMEOUT_SECONDS = 90
CACHE_TTL_SECONDS = 3600


def load_study_route_map(crosswalk_path: Path = CROSSWALK_PATH) -> dict[str, str]:
    """Return {raw_route_code: study_route} for all kept study routes."""
    cw = pd.read_csv(crosswalk_path, dtype=str).fillna("")
    kept = cw[cw["decision"] == "keep"]
    return {str(r): str(r) for r in kept["route_code"].tolist()}


def _is_fresh(path: Path, ttl_seconds: int = CACHE_TTL_SECONDS) -> bool:
    if not path.is_file():
        return False
    return (time.time() - path.stat().st_mtime) < ttl_seconds


def _socrata_get(params: dict[str, str | int], retries: int = 3) -> list[dict]:
    """Perform a GET against Socrata with retries and optional NY_APP_TOKEN."""
    headers: dict[str, str] = {}
    token = get_ny_app_token()
    if token:
        headers["X-App-Token"] = token

    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(
                SOCRATA_URL, params=params, headers=headers, timeout=TIMEOUT_SECONDS
            )
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(2 * attempt)
                continue
            resp.raise_for_status()
            payload = resp.json()
            if isinstance(payload, dict) and payload.get("error"):
                raise LiveExternalError(
                    f"data.ny.gov API error: {payload.get('message', 'unknown error')}"
                )
            if not isinstance(payload, list):
                raise LiveExternalError("Unexpected response format from data.ny.gov.")
            return payload
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(2 * attempt)
                continue
        except requests.HTTPError as exc:
            last_err = exc
            break
        except ValueError as exc:
            last_err = exc
            break
    raise LiveExternalError(
        f"Unable to fetch MTA ridership from data.ny.gov ({type(last_err).__name__ if last_err else 'request error'})."
    )


def _fetch_socrata_rows(start_date: str, end_date: str) -> list[dict]:
    """Query Socrata for [start_date, end_date] inclusive, matching src/fetch_ridership.py."""
    end_excl = (datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)).strftime(
        "%Y-%m-%d"
    )
    rows: list[dict] = []
    offset = 0
    while True:
        params: dict[str, str | int] = {
            "$select": "transit_timestamp, bus_route, sum(ridership) AS ridership, sum(transfers) AS transfers",
            "$where": (
                f"transit_timestamp >= '{start_date}T00:00:00' "
                f"AND transit_timestamp < '{end_excl}T00:00:00' "
                "AND starts_with(bus_route, 'M')"
            ),
            "$group": "transit_timestamp, bus_route",
            "$order": "transit_timestamp, bus_route",
            "$limit": PAGE_SIZE,
            "$offset": offset,
        }
        batch = _socrata_get(params)
        if not batch:
            break
        rows.extend(batch)
        offset += PAGE_SIZE
        if len(batch) < PAGE_SIZE:
            break
    return rows


def _clean_and_validate_rows(
    raw_rows: list[dict],
    route_map: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Validate ridership rows like src/clean_ridership.py and map to the 41 study routes."""
    cols = ["route", "date", "hour", "ridership", "transfers"]
    if not raw_rows:
        return pd.DataFrame(columns=cols)

    df = pd.DataFrame(raw_rows)
    required = {"transit_timestamp", "bus_route", "ridership", "transfers"}
    missing_cols = required - set(df.columns)
    if missing_cols:
        raise LiveExternalError(
            f"Ridership response missing required columns: {sorted(missing_cols)}"
        )

    if df[["transit_timestamp", "bus_route", "ridership", "transfers"]].isna().any().any():
        raise LiveExternalError("Null values found in live ridership data.")

    df["ts"] = pd.to_datetime(df["transit_timestamp"], errors="coerce")
    if df["ts"].isna().any():
        raise LiveExternalError("Invalid timestamp values found in live ridership data.")

    df["ridership_num"] = pd.to_numeric(df["ridership"], errors="coerce")
    df["transfers_num"] = pd.to_numeric(df["transfers"], errors="coerce")
    if df["ridership_num"].isna().any() or df["transfers_num"].isna().any():
        raise LiveExternalError("Non-numeric counts found in live ridership data.")
    if ((df["ridership_num"] % 1 != 0) | (df["transfers_num"] % 1 != 0)).any():
        raise LiveExternalError("Non-integer counts found in live ridership data.")
    if (df["ridership_num"] < 0).any() or (df["transfers_num"] < 0).any():
        raise LiveExternalError("Negative ridership or transfer counts found.")
    if (df["transfers_num"] > df["ridership_num"]).any():
        raise LiveExternalError("Transfers exceed ridership in live data.")

    rmap = route_map if route_map is not None else load_study_route_map()
    df["raw_route"] = df["bus_route"].astype(str).str.strip()
    df["route"] = df["raw_route"].map(rmap)
    df = df[df["route"].notna()].copy()
    if df.empty:
        return pd.DataFrame(columns=cols)

    df["date"] = df["ts"].dt.strftime("%Y-%m-%d")
    df["hour"] = df["ts"].dt.hour.astype("int8")
    df["ridership"] = df["ridership_num"].astype("int32")
    df["transfers"] = df["transfers_num"].astype("int32")

    if df.duplicated(["route", "date", "hour"]).any():
        raise LiveExternalError("Duplicate route-date-hour rows found in live ridership data.")

    return df[cols].sort_values(["route", "date", "hour"]).reset_index(drop=True)


def drop_incomplete_latest_day(df: pd.DataFrame) -> tuple[pd.DataFrame, str | None]:
    """Drop the latest date in df if it has >20% fewer route-hours than the day before."""
    if df.empty:
        return df, None
    counts = df.groupby("date").size().sort_index()
    if len(counts) < 2:
        return df, None
    last_date = str(counts.index[-1])
    prev_date = str(counts.index[-2])
    last_cnt = int(counts.iloc[-1])
    prev_cnt = int(counts.iloc[-2])
    if prev_cnt > 0 and last_cnt < 0.80 * prev_cnt:
        return df[df["date"] != last_date].reset_index(drop=True), last_date
    return df, None


FIXTURE_ANCHOR_TODAY = "2026-11-30"


def _load_fixture_rows() -> list[dict]:
    path = FIXTURES_DIR / "live_ridership.json"
    rows = json.loads(path.read_text(encoding="utf-8"))
    delta_days = (
        datetime.strptime(today_ny(), "%Y-%m-%d")
        - datetime.strptime(FIXTURE_ANCHOR_TODAY, "%Y-%m-%d")
    ).days
    if delta_days == 0:
        return rows
    shifted: list[dict] = []
    shift = timedelta(days=delta_days)
    for row in rows:
        ts = datetime.strptime(str(row["transit_timestamp"])[:19], "%Y-%m-%dT%H:%M:%S") + shift
        shifted.append({**row, "transit_timestamp": ts.strftime("%Y-%m-%dT%H:%M:%S.000")})
    return shifted


def published_through(
    cache_dir: Path | None = None,
    force_refresh: bool = False,
) -> str:
    """Return the latest complete YYYY-MM-DD date published in data.ny.gov gxb3-akrn."""
    cdir = cache_dir or DEFAULT_CACHE_DIR
    cdir.mkdir(parents=True, exist_ok=True)
    fake = is_fake_mode()
    if fake:
        df = _clean_and_validate_rows(_load_fixture_rows())
        df, _ = drop_incomplete_latest_day(df)
        if df.empty:
            raise LiveExternalError("No complete ridership dates found in fixture.")
        return str(df["date"].max())

    meta_path = cdir / "published_through.json"
    if not force_refresh and _is_fresh(meta_path):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("published_through"):
            return str(meta["published_through"])

    res = _socrata_get(
        {
            "$select": "max(transit_timestamp) as max_ts",
            "$where": "starts_with(bus_route, 'M')",
        }
    )
    if not res or not res[0].get("max_ts"):
        raise LiveExternalError("Could not determine latest published ridership timestamp.")
    raw_max_date = str(res[0]["max_ts"])[:10]

    check_start = (
        datetime.strptime(raw_max_date, "%Y-%m-%d") - timedelta(days=3)
    ).strftime("%Y-%m-%d")
    recent_raw = _fetch_socrata_rows(check_start, raw_max_date)
    recent_df = _clean_and_validate_rows(recent_raw)
    complete_df, dropped_day = drop_incomplete_latest_day(recent_df)
    if complete_df.empty:
        raise LiveExternalError("Latest ridership window contained no complete days.")
    pub_date = str(complete_df["date"].max())

    meta_payload = {
        "published_through": pub_date,
        "raw_max_date": raw_max_date,
        "dropped_incomplete_day": dropped_day,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    meta_path.write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
    return pub_date


def fetch_window(
    start_date: str,
    end_date: str,
    cache_dir: Path | None = None,
    force_refresh: bool = False,
) -> pd.DataFrame:
    """Return validated hourly boardings for the 41 study routes over [start_date, end_date]."""
    if start_date > end_date:
        return pd.DataFrame(columns=["route", "date", "hour", "ridership", "transfers"])

    if is_fake_mode():
        df = _clean_and_validate_rows(_load_fixture_rows())
        df, _ = drop_incomplete_latest_day(df)
        mask = (df["date"] >= start_date) & (df["date"] <= end_date)
        return df[mask].reset_index(drop=True)

    cdir = cache_dir or DEFAULT_CACHE_DIR
    cdir.mkdir(parents=True, exist_ok=True)
    cache_path = cdir / f"ridership_{start_date}_{end_date}.parquet"
    if not force_refresh and _is_fresh(cache_path):
        return pd.read_parquet(cache_path)

    # Pull 1 extra day before start_date so single-day fetches at the tail can still check completeness.
    fetch_start = (
        datetime.strptime(start_date, "%Y-%m-%d") - timedelta(days=1)
    ).strftime("%Y-%m-%d")
    raw_rows = _fetch_socrata_rows(fetch_start, end_date)
    df = _clean_and_validate_rows(raw_rows)
    df, _ = drop_incomplete_latest_day(df)
    df = df[(df["date"] >= start_date) & (df["date"] <= end_date)].reset_index(drop=True)

    tmp_path = cache_path.with_suffix(".parquet.part")
    df.to_parquet(tmp_path, index=False)
    tmp_path.replace(cache_path)
    return df


def ridership_cache_age_seconds(cache_dir: Path | None = None) -> float | None:
    """Return age in seconds of published_through cache, or None if absent."""
    if is_fake_mode():
        return 0.0
    cdir = cache_dir or DEFAULT_CACHE_DIR
    meta_path = cdir / "published_through.json"
    if not meta_path.is_file():
        return None
    return round(max(0.0, time.time() - meta_path.stat().st_mtime), 1)

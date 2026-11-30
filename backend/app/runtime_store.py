"""Small SQLite store for things the app creates while it runs.

Holds replay sessions, the forecasts each replay issues, and saved scenarios.
This is separate from app_data/, which stays read-only. The database file lives
in backend/runtime/ (gitignored) unless a different folder is passed in.

Forecast rows use a primary key of (session_id, target_date, route, hour), so a
forecast is written once and never overwritten, even if the same day is
requested again.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNTIME_DIR = ROOT / "backend" / "runtime"

SCHEMA = """
CREATE TABLE IF NOT EXISTS replay_sessions (
    session_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    clock_date TEXT NOT NULL,
    delay_days INTEGER NOT NULL,
    speed_seconds REAL NOT NULL,
    status TEXT NOT NULL,
    last_tick_wall REAL,
    model_version TEXT NOT NULL,
    schedule_snapshot TEXT NOT NULL,
    data_version TEXT NOT NULL,
    replaced_by TEXT
);

CREATE TABLE IF NOT EXISTS replay_forecasts (
    session_id TEXT NOT NULL,
    target_date TEXT NOT NULL,
    route TEXT NOT NULL,
    hour INTEGER NOT NULL,
    issued_at TEXT NOT NULL,
    saved_at_wall TEXT NOT NULL,
    latest_ridership_date_used TEXT NOT NULL,
    delay_days INTEGER NOT NULL,
    model_version TEXT NOT NULL,
    schedule_snapshot TEXT NOT NULL,
    trips_running REAL,
    trips_starting REAL,
    service_hours REAL,
    lags_available_count INTEGER,
    pred_boardings REAL,
    baseline_boardings REAL,
    status TEXT NOT NULL,
    PRIMARY KEY (session_id, target_date, route, hour)
);

CREATE TABLE IF NOT EXISTS saved_scenarios (
    scenario_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    label TEXT,
    inputs_json TEXT NOT NULL,
    result_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS live_forecasts (
    forecast_id TEXT NOT NULL,
    issued_at_utc TEXT NOT NULL,
    issued_at_ny TEXT NOT NULL,
    target_date TEXT NOT NULL,
    route TEXT NOT NULL,
    hour INTEGER NOT NULL,
    pred_boardings REAL,
    baseline_boardings REAL,
    lags_available_count INTEGER NOT NULL,
    latest_ridership_date_used TEXT,
    gtfs_download_date TEXT NOT NULL,
    gtfs_sha256 TEXT NOT NULL,
    model_version TEXT NOT NULL,
    status TEXT NOT NULL,
    trips_running REAL,
    trips_starting REAL,
    service_hours REAL,
    PRIMARY KEY (target_date, route, hour, issued_at_utc)
);

CREATE TABLE IF NOT EXISTS live_scores (
    target_date TEXT NOT NULL,
    route TEXT NOT NULL,
    scored_at_utc TEXT NOT NULL,
    actual_boardings REAL NOT NULL,
    model_abs_error REAL NOT NULL,
    baseline_abs_error REAL,
    forecast_id TEXT,
    issued_at_utc TEXT,
    pred_boardings REAL,
    baseline_boardings REAL,
    scored_hours INTEGER,
    baseline_scored_hours INTEGER,
    actual_for_baseline_eval REAL,
    PRIMARY KEY (target_date, route)
);

CREATE TABLE IF NOT EXISTS live_score_hours (
    target_date TEXT NOT NULL,
    route TEXT NOT NULL,
    hour INTEGER NOT NULL,
    forecast_id TEXT NOT NULL,
    actual_boardings REAL NOT NULL,
    pred_boardings REAL NOT NULL,
    baseline_boardings REAL,
    model_abs_error REAL NOT NULL,
    baseline_abs_error REAL,
    PRIMARY KEY (target_date, route, hour)
);
"""


class RuntimeStore:
    def __init__(self, runtime_dir: Path | None = None) -> None:
        self.runtime_dir = runtime_dir or DEFAULT_RUNTIME_DIR
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.runtime_dir / "routeranker_runtime.sqlite3"
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        """Add columns introduced after a database file was first created."""
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(replay_forecasts)").fetchall()}
        if "trips_starting" not in cols:
            self._conn.execute("ALTER TABLE replay_forecasts ADD COLUMN trips_starting REAL")

        lf_cols = {r[1] for r in self._conn.execute("PRAGMA table_info(live_forecasts)").fetchall()}
        for col_name, col_type in (
            ("trips_running", "REAL"),
            ("trips_starting", "REAL"),
            ("service_hours", "REAL"),
        ):
            if col_name not in lf_cols:
                self._conn.execute(f"ALTER TABLE live_forecasts ADD COLUMN {col_name} {col_type}")

        ls_cols = {r[1] for r in self._conn.execute("PRAGMA table_info(live_scores)").fetchall()}
        for col_name, col_type in (
            ("forecast_id", "TEXT"),
            ("issued_at_utc", "TEXT"),
            ("pred_boardings", "REAL"),
            ("baseline_boardings", "REAL"),
            ("scored_hours", "INTEGER"),
            ("baseline_scored_hours", "INTEGER"),
            ("actual_for_baseline_eval", "REAL"),
        ):
            if col_name not in ls_cols:
                self._conn.execute(f"ALTER TABLE live_scores ADD COLUMN {col_name} {col_type}")

    # ---- generic helpers -------------------------------------------------
    def execute(self, sql: str, params: tuple | dict = ()) -> None:
        with self._lock:
            self._conn.execute(sql, params)
            self._conn.commit()

    def executemany(self, sql: str, rows: list[tuple]) -> int:
        with self._lock:
            cur = self._conn.executemany(sql, rows)
            self._conn.commit()
            return cur.rowcount

    def query(self, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---- saved scenarios -------------------------------------------------
    def save_scenario(
        self, scenario_id: str, created_at: str, label: str | None, inputs: dict, result: dict
    ) -> None:
        self.execute(
            "INSERT INTO saved_scenarios (scenario_id, created_at, label, inputs_json, result_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (scenario_id, created_at, label, json.dumps(inputs), json.dumps(result)),
        )

    def list_scenarios(self) -> list[dict[str, Any]]:
        rows = self.query("SELECT * FROM saved_scenarios ORDER BY created_at DESC")
        out = []
        for r in rows:
            out.append(
                {
                    "scenario_id": r["scenario_id"],
                    "created_at": r["created_at"],
                    "label": r["label"],
                    "inputs": json.loads(r["inputs_json"]),
                    "result": json.loads(r["result_json"]),
                }
            )
        return out

    # ---- live forecasts & scoring ----------------------------------------
    def save_live_forecast(self, forecast: dict[str, Any]) -> int:
        """Insert one live forecast set once; existing rows are never overwritten."""
        pol = forecast["information_policy"]
        rows = [
            (
                forecast["forecast_id"],
                forecast["issued_at_utc"],
                forecast["issued_at_ny"],
                forecast["target_date"],
                forecast["route"],
                int(h["hour"]),
                h["pred_boardings"],
                h["baseline_boardings"],
                int(h["lags_available_count"]),
                pol["latest_ridership_date_used"],
                pol["gtfs_download_date"],
                pol["gtfs_sha256"],
                pol["model_version"],
                str(h["status"]),
                h.get("trips_running"),
                h.get("trips_starting"),
                h.get("service_hours"),
            )
            for h in forecast["hourly"]
        ]
        return self.executemany(
            "INSERT OR IGNORE INTO live_forecasts ("
            "forecast_id, issued_at_utc, issued_at_ny, target_date, route, hour, "
            "pred_boardings, baseline_boardings, lags_available_count, "
            "latest_ridership_date_used, gtfs_download_date, gtfs_sha256, "
            "model_version, status, trips_running, trips_starting, service_hours"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )

    def list_live_forecasts(
        self,
        route: str | None = None,
        target_date: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return saved live forecast sets grouped by issue, joined with scores when available."""
        sql = "SELECT * FROM live_forecasts WHERE 1=1"
        params: list[Any] = []
        if route:
            sql += " AND route = ?"
            params.append(route)
        if target_date:
            sql += " AND target_date = ?"
            params.append(target_date)
        sql += " ORDER BY issued_at_utc DESC, target_date DESC, route ASC, hour ASC"
        raw_rows = self.query(sql, tuple(params))
        if not raw_rows:
            return []

        scores_rows = self.query("SELECT * FROM live_scores")
        score_map = {(s["target_date"], s["route"]): s for s in scores_rows}

        grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for r in raw_rows:
            key = (r["forecast_id"], r["target_date"], r["route"])
            grouped.setdefault(key, []).append(r)

        out: list[dict[str, Any]] = []
        for (fid, tdate, rt), hrs in grouped.items():
            hrs_sorted = sorted(hrs, key=lambda x: int(x["hour"]))
            first = hrs_sorted[0]
            active_preds = [x["pred_boardings"] for x in hrs_sorted if x["pred_boardings"] is not None]
            active_bases = [x["baseline_boardings"] for x in hrs_sorted if x["baseline_boardings"] is not None]
            pred_total = round(sum(active_preds), 1) if active_preds else None
            base_total = round(sum(active_bases), 1) if active_bases else None
            dep_vals = [x["trips_starting"] for x in hrs_sorted if x["trips_starting"] is not None]
            dep_total = int(sum(dep_vals)) if dep_vals else None
            active_statuses = [x["status"] for x in hrs_sorted if x["status"] != "not available"]
            summary_status = active_statuses[0] if active_statuses else "not available"
            max_lags = max(int(x["lags_available_count"]) for x in hrs_sorted)
            eligible_for_scoring = str(first["issued_at_ny"]) < f"{tdate}T00:00:00"

            score = score_map.get((tdate, rt))
            is_this_scored = bool(score and score.get("forecast_id") == fid)
            out.append(
                {
                    "forecast_id": fid,
                    "issued_at_utc": first["issued_at_utc"],
                    "issued_at_ny": first["issued_at_ny"],
                    "target_date": tdate,
                    "route": rt,
                    "predicted_boardings": pred_total,
                    "baseline_boardings": base_total,
                    "scheduled_departures": dep_total,
                    "active_hours": len(active_preds),
                    "lags_available_count": max_lags,
                    "latest_ridership_date_used": first["latest_ridership_date_used"],
                    "gtfs_download_date": first["gtfs_download_date"],
                    "gtfs_sha256": first["gtfs_sha256"],
                    "model_version": first["model_version"],
                    "status": summary_status,
                    "eligible_for_official_scoring": eligible_for_scoring,
                    "scored": is_this_scored,
                    "score": (
                        {
                            "scored_at_utc": score["scored_at_utc"],
                            "actual_boardings": score["actual_boardings"],
                            "model_abs_error": score["model_abs_error"],
                            "baseline_abs_error": score["baseline_abs_error"],
                        }
                        if is_this_scored and score is not None
                        else None
                    ),
                    "hourly": hrs_sorted,
                }
            )
        return out

    def get_live_evaluation(self) -> dict[str, Any]:
        """Aggregate WAPE and route-day counts from live_scores and live_score_hours."""
        scores = self.query(
            "SELECT * FROM live_scores ORDER BY target_date DESC, route ASC"
        )
        hour_rows = self.query("SELECT * FROM live_score_hours")

        all_forecasts = self.query(
            "SELECT DISTINCT target_date, route, issued_at_ny, status FROM live_forecasts"
        )
        scored_pairs = {(s["target_date"], s["route"]) for s in scores}
        eligible_waiting = {
            (r["target_date"], r["route"])
            for r in all_forecasts
            if str(r["issued_at_ny"]) < f"{r['target_date']}T00:00:00"
            and r["status"] != "not available"
            and (r["target_date"], r["route"]) not in scored_pairs
        }
        any_waiting = {
            (r["target_date"], r["route"])
            for r in all_forecasts
            if r["status"] != "not available"
            and (r["target_date"], r["route"]) not in scored_pairs
        }

        if not hour_rows:
            return {
                "scored_route_days": 0,
                "scored_hours": 0,
                "model_wape_pct": None,
                "baseline_wape_pct": None,
                "baseline_scored_hours": 0,
                "waiting_for_published_data": len(eligible_waiting),
                "total_unscored_route_days": len(any_waiting),
                "by_route": [],
                "scores": scores,
            }

        total_actual = sum(float(h["actual_boardings"]) for h in hour_rows)
        total_model_err = sum(float(h["model_abs_error"]) for h in hour_rows)
        base_rows = [h for h in hour_rows if h["baseline_abs_error"] is not None]
        base_actual = sum(float(h["actual_boardings"]) for h in base_rows)
        base_err = sum(float(h["baseline_abs_error"]) for h in base_rows)

        by_route_map: dict[str, list[dict[str, Any]]] = {}
        for h in hour_rows:
            by_route_map.setdefault(str(h["route"]), []).append(h)

        scored_days_by_route: dict[str, int] = {}
        for s in scores:
            rt = str(s["route"])
            scored_days_by_route[rt] = scored_days_by_route.get(rt, 0) + 1

        by_route: list[dict[str, Any]] = []
        for rt in sorted(by_route_map.keys()):
            r_hrs = by_route_map[rt]
            r_act = sum(float(x["actual_boardings"]) for x in r_hrs)
            r_m_err = sum(float(x["model_abs_error"]) for x in r_hrs)
            r_base_hrs = [x for x in r_hrs if x["baseline_abs_error"] is not None]
            r_b_act = sum(float(x["actual_boardings"]) for x in r_base_hrs)
            r_b_err = sum(float(x["baseline_abs_error"]) for x in r_base_hrs)
            by_route.append(
                {
                    "route": rt,
                    "scored_days": scored_days_by_route.get(rt, 0),
                    "scored_hours": len(r_hrs),
                    "actual_boardings": round(r_act, 1),
                    "model_abs_error": round(r_m_err, 1),
                    "model_wape_pct": round(r_m_err / r_act * 100.0, 2) if r_act > 0 else None,
                    "baseline_abs_error": round(r_b_err, 1) if r_base_hrs else None,
                    "baseline_wape_pct": round(r_b_err / r_b_act * 100.0, 2)
                    if r_base_hrs and r_b_act > 0
                    else None,
                }
            )

        return {
            "scored_route_days": len(scores),
            "scored_hours": len(hour_rows),
            "model_wape_pct": round(total_model_err / total_actual * 100.0, 2)
            if total_actual > 0
            else None,
            "baseline_wape_pct": round(base_err / base_actual * 100.0, 2)
            if base_rows and base_actual > 0
            else None,
            "baseline_scored_hours": len(base_rows),
            "waiting_for_published_data": len(eligible_waiting),
            "total_unscored_route_days": len(any_waiting),
            "by_route": by_route,
            "scores": scores,
        }

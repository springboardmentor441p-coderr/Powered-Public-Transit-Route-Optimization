"""Automatic scoring for saved live forecasts once real ridership is published."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from backend.app.live import ridership_client
from backend.app.runtime_store import RuntimeStore


def score_published_live_forecasts(
    runtime: RuntimeStore,
    cache_dir: Path | None = None,
) -> dict:
    """Score unscored live forecasts whose target_date <= published_through().

    For each (target_date, route), only the earliest forecast issued before
    target_date starts (issued_at_ny < '<target_date>T00:00:00') is scored so
    later re-issues cannot alter recorded errors.
    """
    pub_date = ridership_client.published_through(cache_dir=cache_dir)

    candidates = runtime.query(
        """
        SELECT lf.target_date, lf.route
        FROM live_forecasts lf
        LEFT JOIN live_scores ls
          ON lf.target_date = ls.target_date AND lf.route = ls.route
        WHERE ls.target_date IS NULL
          AND lf.target_date <= ?
          AND lf.issued_at_ny < (lf.target_date || 'T00:00:00')
          AND lf.pred_boardings IS NOT NULL
        GROUP BY lf.target_date, lf.route
        ORDER BY lf.target_date ASC, lf.route ASC
        """,
        (pub_date,),
    )
    if not candidates:
        return {
            "published_through": pub_date,
            "scored_route_days": 0,
            "scored_hours": 0,
            "pairs": [],
        }

    target_dates = [str(c["target_date"]) for c in candidates]
    actuals_df = ridership_client.fetch_window(
        min(target_dates), max(target_dates), cache_dir=cache_dir
    )
    actual_lookup = {
        (str(r.target_date if hasattr(r, "target_date") else r.date), str(r.route), int(r.hour)): float(r.ridership)
        for r in actuals_df.itertuples(index=False)
    }

    scored_at_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    score_rows: list[tuple] = []
    hour_rows: list[tuple] = []
    scored_pairs: list[dict] = []

    for c in candidates:
        tdate = str(c["target_date"])
        route = str(c["route"])

        earliest = runtime.query(
            """
            SELECT forecast_id, issued_at_utc
            FROM live_forecasts
            WHERE target_date = ? AND route = ?
              AND issued_at_ny < ?
              AND pred_boardings IS NOT NULL
            ORDER BY issued_at_utc ASC
            LIMIT 1
            """,
            (tdate, route, f"{tdate}T00:00:00"),
        )
        if not earliest:
            continue
        fid = str(earliest[0]["forecast_id"])
        issued_utc = str(earliest[0]["issued_at_utc"])

        f_hours = runtime.query(
            """
            SELECT hour, pred_boardings, baseline_boardings
            FROM live_forecasts
            WHERE forecast_id = ? AND target_date = ? AND route = ?
              AND issued_at_utc = ? AND pred_boardings IS NOT NULL
            ORDER BY hour ASC
            """,
            (fid, tdate, route, issued_utc),
        )

        matched_actual = 0.0
        matched_pred = 0.0
        matched_model_err = 0.0
        matched_hours = 0

        base_actual = 0.0
        base_pred = 0.0
        base_err = 0.0
        base_hours = 0

        pending_hours: list[tuple] = []
        for fh in f_hours:
            hr = int(fh["hour"])
            if (tdate, route, hr) not in actual_lookup:
                continue
            act_val = actual_lookup[(tdate, route, hr)]
            pred_val = float(fh["pred_boardings"])
            m_err = abs(pred_val - act_val)

            b_raw = fh["baseline_boardings"]
            b_val = float(b_raw) if b_raw is not None else None
            b_err = abs(b_val - act_val) if b_val is not None else None

            matched_actual += act_val
            matched_pred += pred_val
            matched_model_err += m_err
            matched_hours += 1

            if b_val is not None and b_err is not None:
                base_actual += act_val
                base_pred += b_val
                base_err += b_err
                base_hours += 1

            pending_hours.append(
                (
                    tdate,
                    route,
                    hr,
                    fid,
                    round(act_val, 3),
                    round(pred_val, 3),
                    round(b_val, 3) if b_val is not None else None,
                    round(m_err, 3),
                    round(b_err, 3) if b_err is not None else None,
                )
            )

        if matched_hours == 0:
            continue

        hour_rows.extend(pending_hours)
        score_rows.append(
            (
                tdate,
                route,
                scored_at_utc,
                round(matched_actual, 2),
                round(matched_model_err, 2),
                round(base_err, 2) if base_hours > 0 else None,
                fid,
                issued_utc,
                round(matched_pred, 2),
                round(base_pred, 2) if base_hours > 0 else None,
                matched_hours,
                base_hours,
                round(base_actual, 2) if base_hours > 0 else None,
            )
        )
        scored_pairs.append({"target_date": tdate, "route": route, "forecast_id": fid})

    if hour_rows:
        runtime.executemany(
            "INSERT OR IGNORE INTO live_score_hours ("
            "target_date, route, hour, forecast_id, actual_boardings, pred_boardings, "
            "baseline_boardings, model_abs_error, baseline_abs_error"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            hour_rows,
        )
    if score_rows:
        runtime.executemany(
            "INSERT OR IGNORE INTO live_scores ("
            "target_date, route, scored_at_utc, actual_boardings, model_abs_error, "
            "baseline_abs_error, forecast_id, issued_at_utc, pred_boardings, "
            "baseline_boardings, scored_hours, baseline_scored_hours, actual_for_baseline_eval"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            score_rows,
        )

    return {
        "published_through": pub_date,
        "scored_route_days": len(score_rows),
        "scored_hours": len(hour_rows),
        "pairs": scored_pairs,
    }

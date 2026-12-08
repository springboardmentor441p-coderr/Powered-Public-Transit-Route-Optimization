"""
backend/routers/replay.py
=========================
Historical Replay Clock & Endpoints:
  - POST /api/replays
  - GET  /api/replays/{replay_id}
  - POST /api/replays/{replay_id}/control

Simulates chronological day-by-day replay over 2026-06-01 .. 2026-07-31
with an operational reporting-delay gate (default: 1-day delay) so
target-day actual rides are revealed only once permitted by the delay policy.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Optional

from fastapi import APIRouter, HTTPException

from backend.routers.forecasts import generate_route_forecasts
from backend.schemas import (
    ReplayControlRequest,
    ReplayCreateRequest,
    ReplayStateResponse,
)

REPLAY_MIN_DATE = date(2026, 6, 1)
REPLAY_MAX_DATE = date(2026, 7, 31)

router = APIRouter(prefix="/replays", tags=["replays"])


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class _ReplaySession:
    replay_id: str
    route: str
    experiment: str
    status: str  # "paused" | "running" | "completed"
    virtual_date: date
    start_date: date
    end_date: date
    playback_speed: float
    reporting_delay_days: int
    last_tick_mono: Optional[float] = None


_SESSIONS: Dict[str, _ReplaySession] = {}
_SESSIONS_LOCK = threading.Lock()


def _advance_if_running(sess: _ReplaySession) -> None:
    if sess.status != "running" or sess.last_tick_mono is None:
        return
    now = time.monotonic()
    elapsed = max(0.0, now - sess.last_tick_mono)
    days_to_advance = int(elapsed * sess.playback_speed)
    if days_to_advance >= 1:
        next_date = min(sess.end_date, sess.virtual_date + timedelta(days=days_to_advance))
        sess.virtual_date = next_date
        sess.last_tick_mono = now
        if sess.virtual_date >= sess.end_date:
            sess.status = "completed"
            sess.last_tick_mono = None


def _build_response(sess: _ReplaySession) -> ReplayStateResponse:
    fore = generate_route_forecasts(
        route=sess.route,
        experiment=sess.experiment,
        as_of_date=sess.virtual_date,
        reporting_delay_days=sess.reporting_delay_days,
        date_from=sess.start_date,
        date_to=sess.virtual_date,
    )
    latest_avail = sess.virtual_date - timedelta(days=max(0, sess.reporting_delay_days))
    v_str = str(sess.virtual_date)
    target_day = next((pt for pt in fore.data_points if pt.service_date == v_str), None)

    return ReplayStateResponse(
        replay_id=sess.replay_id,
        route=sess.route,
        experiment=sess.experiment,
        status=sess.status,
        virtual_date=v_str,
        start_date=str(sess.start_date),
        end_date=str(sess.end_date),
        playback_speed=sess.playback_speed,
        reporting_delay_days=sess.reporting_delay_days,
        latest_available_date=str(latest_avail),
        release_delay_assumption=fore.release_delay_assumption,
        model_version=fore.model_version,
        issued_at=_utc_now_iso(),
        target_day=target_day,
        timeline=fore.data_points,
    )


@router.post("", response_model=ReplayStateResponse)
def create_replay(payload: ReplayCreateRequest) -> ReplayStateResponse:
    try:
        s_date = date.fromisoformat(payload.start_date)
        e_date = date.fromisoformat(payload.end_date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid start_date or end_date; expected YYYY-MM-DD")

    if s_date < REPLAY_MIN_DATE or e_date > REPLAY_MAX_DATE or s_date > e_date:
        raise HTTPException(
            status_code=400,
            detail=f"Replay dates must satisfy {REPLAY_MIN_DATE} <= start_date <= end_date <= {REPLAY_MAX_DATE}",
        )

    speed = max(0.25, min(10.0, float(payload.playback_speed)))
    delay = max(0, min(14, int(payload.reporting_delay_days)))
    exp = "matched_service" if payload.experiment == "matched_service" else "demand_only"

    sess = _ReplaySession(
        replay_id=uuid.uuid4().hex[:12],
        route=str(payload.route),
        experiment=exp,
        status="paused",
        virtual_date=s_date,
        start_date=s_date,
        end_date=e_date,
        playback_speed=speed,
        reporting_delay_days=delay,
        last_tick_mono=None,
    )

    # Validate route exists before storing session
    resp = _build_response(sess)
    with _SESSIONS_LOCK:
        _SESSIONS[sess.replay_id] = sess
    return resp


@router.get("/{replay_id}", response_model=ReplayStateResponse)
def get_replay(replay_id: str) -> ReplayStateResponse:
    with _SESSIONS_LOCK:
        sess = _SESSIONS.get(replay_id)
        if sess is None:
            raise HTTPException(status_code=404, detail=f"Replay '{replay_id}' not found")
        _advance_if_running(sess)
        snapshot = _ReplaySession(
            replay_id=sess.replay_id,
            route=sess.route,
            experiment=sess.experiment,
            status=sess.status,
            virtual_date=sess.virtual_date,
            start_date=sess.start_date,
            end_date=sess.end_date,
            playback_speed=sess.playback_speed,
            reporting_delay_days=sess.reporting_delay_days,
            last_tick_mono=sess.last_tick_mono,
        )
    return _build_response(snapshot)


@router.post("/{replay_id}/control", response_model=ReplayStateResponse)
def control_replay(replay_id: str, payload: ReplayControlRequest) -> ReplayStateResponse:
    action = payload.action.strip().lower()
    if action not in {"start", "pause", "advance", "reset"}:
        raise HTTPException(
            status_code=400,
            detail="Unsupported replay action; expected 'start', 'pause', 'advance', or 'reset'",
        )

    with _SESSIONS_LOCK:
        sess = _SESSIONS.get(replay_id)
        if sess is None:
            raise HTTPException(status_code=404, detail=f"Replay '{replay_id}' not found")

        _advance_if_running(sess)

        if payload.playback_speed is not None:
            sess.playback_speed = max(0.25, min(10.0, float(payload.playback_speed)))
        if payload.reporting_delay_days is not None:
            sess.reporting_delay_days = max(0, min(14, int(payload.reporting_delay_days)))

        if action == "start":
            if sess.virtual_date >= sess.end_date:
                sess.status = "completed"
                sess.last_tick_mono = None
            else:
                sess.status = "running"
                sess.last_tick_mono = time.monotonic()
        elif action == "pause":
            if sess.virtual_date < sess.end_date:
                sess.status = "paused"
            sess.last_tick_mono = None
        elif action == "advance":
            step_days = max(1, int(payload.days))
            sess.virtual_date = min(sess.end_date, sess.virtual_date + timedelta(days=step_days))
            if sess.virtual_date >= sess.end_date:
                sess.status = "completed"
                sess.last_tick_mono = None
            elif sess.status == "running":
                sess.last_tick_mono = time.monotonic()
        elif action == "reset":
            sess.virtual_date = sess.start_date
            sess.status = "paused"
            sess.last_tick_mono = None

        snapshot = _ReplaySession(
            replay_id=sess.replay_id,
            route=sess.route,
            experiment=sess.experiment,
            status=sess.status,
            virtual_date=sess.virtual_date,
            start_date=sess.start_date,
            end_date=sess.end_date,
            playback_speed=sess.playback_speed,
            reporting_delay_days=sess.reporting_delay_days,
            last_tick_mono=sess.last_tick_mono,
        )

    return _build_response(snapshot)

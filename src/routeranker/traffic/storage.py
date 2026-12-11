"""Storage abstraction and in-memory development store for traffic observations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from routeranker.ingestion.schemas import DataMode, QualityFlag, TrafficObservation
from routeranker.traffic.matcher import RoadSegmentMatch


@dataclass(frozen=True)
class StoredTrafficRecord:
    """Persisted traffic observation paired with its road-segment match metadata."""

    record_id: str
    observation: TrafficObservation
    match: RoadSegmentMatch
    stored_at_utc: datetime


@dataclass(frozen=True)
class ForecastRecord:
    """Persisted traffic speed forecast record with reliability & dataset provenance."""

    forecast_id: str
    segment_id: str
    forecast_horizon_minutes: int
    predicted_speed_kmh: Optional[float]
    model_version: str
    dataset_fingerprint: str
    data_source: str
    data_mode: DataMode
    quality_flag: QualityFlag
    prediction_timestamp_utc: datetime
    created_at_utc: datetime
    training_period_utc: Optional[str] = None
    data_freshness_sec: Optional[int] = None
    confidence_note: str = "Uncertainty estimation unavailable."


class TrafficObservationStore(ABC):
    """Database-agnostic storage interface (future PostgreSQL+PostGIS+TimescaleDB target)."""

    @abstractmethod
    def save(self, observation: TrafficObservation, match: RoadSegmentMatch) -> Tuple[StoredTrafficRecord, bool]:
        """Store an observation, returning `(record, is_duplicate)`."""

    @abstractmethod
    def list_observations(
        self,
        data_mode: Optional[DataMode] = None,
        matched_only: Optional[bool] = None,
    ) -> List[StoredTrafficRecord]:
        """List stored observations ordered newest-first."""

    @abstractmethod
    def get_by_segment(self, segment_id: str) -> List[StoredTrafficRecord]:
        """Return observations matched to a specific directed `u:v:key` segment."""

    @abstractmethod
    def prune_expired(self, now_utc: Optional[datetime] = None) -> int:
        """Delete records older than retention policy and return removed count."""


class InMemoryTrafficStore(TrafficObservationStore):
    """Development/testing in-memory store with deduplication and retention pruning.

    Not a production time-series database; production deployments target PostgreSQL + PostGIS + TimescaleDB.
    """

    def __init__(self, retention_hours: int = 24) -> None:
        self.retention_hours = retention_hours
        self._records: List[StoredTrafficRecord] = []
        self._dedup_index: Dict[Tuple[str, str, float, float], StoredTrafficRecord] = {}
        self._forecasts: List[ForecastRecord] = []

    def save_forecast(self, forecast: ForecastRecord) -> ForecastRecord:
        self._forecasts.append(forecast)
        return forecast

    def list_forecasts(
        self,
        segment_id: Optional[str] = None,
        horizon_minutes: Optional[int] = None,
    ) -> List[ForecastRecord]:
        items = list(reversed(self._forecasts))
        if segment_id is not None:
            items = [f for f in items if f.segment_id == segment_id]
        if horizon_minutes is not None:
            items = [f for f in items if f.forecast_horizon_minutes == horizon_minutes]
        return items

    def _dedup_key(self, obs: TrafficObservation) -> Tuple[str, str, float, float]:
        return (
            obs.source_provider,
            obs.observed_at_utc.isoformat(),
            round(obs.latitude, 5),
            round(obs.longitude, 5),
        )

    def save(self, observation: TrafficObservation, match: RoadSegmentMatch) -> Tuple[StoredTrafficRecord, bool]:
        key = self._dedup_key(observation)
        if key in self._dedup_index:
            return self._dedup_index[key], True

        rec = StoredTrafficRecord(
            record_id=f"tr_{len(self._records) + 1}",
            observation=observation,
            match=match,
            stored_at_utc=datetime.now(timezone.utc),
        )
        self._records.append(rec)
        self._dedup_index[key] = rec
        return rec, False

    def list_observations(
        self,
        data_mode: Optional[DataMode] = None,
        matched_only: Optional[bool] = None,
    ) -> List[StoredTrafficRecord]:
        items = list(reversed(self._records))
        if data_mode is not None:
            items = [r for r in items if r.observation.data_mode == data_mode]
        if matched_only is True:
            items = [r for r in items if r.match.matched]
        elif matched_only is False:
            items = [r for r in items if not r.match.matched]
        return items

    def get_by_segment(self, segment_id: str) -> List[StoredTrafficRecord]:
        return [
            r
            for r in reversed(self._records)
            if r.match.matched and r.match.segment_id == segment_id
        ]

    def prune_expired(self, now_utc: Optional[datetime] = None) -> int:
        now = now_utc or datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=self.retention_hours)
        kept: List[StoredTrafficRecord] = []
        removed = 0
        for rec in self._records:
            if rec.observation.observed_at_utc < cutoff:
                removed += 1
                self._dedup_index.pop(self._dedup_key(rec.observation), None)
            else:
                kept.append(rec)
        self._records = kept
        return removed


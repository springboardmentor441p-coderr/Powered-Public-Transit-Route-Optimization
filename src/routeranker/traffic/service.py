"""Traffic intelligence service coordinating provider fetches, freshness, matching, and storage."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional

from routeranker.ingestion.interfaces import DisabledTrafficAdapter, TrafficProviderAdapter
from routeranker.ingestion.schemas import (
    DataMode,
    ProviderStatus,
    QualityFlag,
    TrafficObservation,
)
from routeranker.traffic.matcher import RoadSegmentMatch, RoadSegmentMatcher
from routeranker.traffic.storage import InMemoryTrafficStore, StoredTrafficRecord, TrafficObservationStore


@dataclass(frozen=True)
class TrafficStatusSnapshot:
    """Structured health and freshness status of the traffic intelligence subsystem."""

    provider: str
    provider_status: ProviderStatus
    connected: bool
    last_successful_observation_utc: Optional[datetime]
    observation_freshness_sec: Optional[int]
    is_stale: bool
    data_mode: DataMode
    error_message: Optional[str] = None


@dataclass(frozen=True)
class TrafficCoverageSummary:
    """Summary of stored traffic observations and road-segment matching quality."""

    study_area: str
    total_observations: int
    matched_road_segments: int
    unmatched_observations: int
    matching_confidence_distribution: Dict[str, int]
    freshness_ttl_sec: int
    stale_observations: int


class TrafficService:
    """Provider-independent traffic service enforcing freshness and honest unavailable states."""

    def __init__(
        self,
        adapter: Optional[TrafficProviderAdapter] = None,
        matcher: Optional[RoadSegmentMatcher] = None,
        store: Optional[TrafficObservationStore] = None,
        freshness_ttl_sec: int = 300,
    ) -> None:
        self.adapter: TrafficProviderAdapter = adapter or DisabledTrafficAdapter()
        self.matcher: RoadSegmentMatcher = matcher or RoadSegmentMatcher(graph=None)
        self.store: TrafficObservationStore = store or InMemoryTrafficStore()
        self.freshness_ttl_sec = freshness_ttl_sec

        self._last_status: ProviderStatus = (
            ProviderStatus.DISABLED
            if isinstance(self.adapter, DisabledTrafficAdapter)
            else ProviderStatus.UNAVAILABLE
        )
        self._last_error: Optional[str] = (
            "LIVE TRAFFIC UNAVAILABLE — PROVIDER NOT CONFIGURED"
            if isinstance(self.adapter, DisabledTrafficAdapter)
            else None
        )
        self._last_success_utc: Optional[datetime] = None

    def apply_freshness(
        self, obs: TrafficObservation, now_utc: Optional[datetime] = None
    ) -> TrafficObservation:
        """Mark LIVE observations as STALE when older than `freshness_ttl_sec`."""
        now = now_utc or datetime.now(timezone.utc)
        age_sec = (now - obs.observed_at_utc).total_seconds()
        if obs.data_mode == DataMode.LIVE and age_sec > self.freshness_ttl_sec:
            return obs.model_copy(update={"quality_flag": QualityFlag.STALE})
        return obs

    def ingest_observation(
        self,
        obs: TrafficObservation,
        osm_way_id: Optional[int] = None,
        now_utc: Optional[datetime] = None,
    ) -> StoredTrafficRecord:
        """Validate freshness, match to road graph (read-only), and store."""
        normalized = self.apply_freshness(obs, now_utc=now_utc)
        match: RoadSegmentMatch = self.matcher.match(
            latitude=normalized.latitude,
            longitude=normalized.longitude,
            osm_way_id=osm_way_id,
            segment_coordinates=normalized.segment_coordinates,
        )
        rec, _dup = self.store.save(normalized, match)
        if normalized.quality_flag == QualityFlag.VALID:
            self._last_success_utc = normalized.observed_at_utc
            self._last_status = ProviderStatus.OK
            self._last_error = None
        return rec

    async def refresh_point(self, latitude: float, longitude: float) -> List[StoredTrafficRecord]:
        """Fetch live traffic from configured adapter; never fabricates data on failure."""
        res = await self.adapter.fetch_traffic(latitude, longitude)
        self._last_status = res.status
        self._last_error = res.message
        if res.status != ProviderStatus.OK or not res.observations:
            return []

        stored: List[StoredTrafficRecord] = []
        for obs in res.observations:
            stored.append(self.ingest_observation(obs))
        return stored

    def get_status(self, now_utc: Optional[datetime] = None) -> TrafficStatusSnapshot:
        now = now_utc or datetime.now(timezone.utc)
        freshness_sec: Optional[int] = None
        is_stale = True
        if self._last_success_utc is not None:
            freshness_sec = max(0, int((now - self._last_success_utc).total_seconds()))
            is_stale = freshness_sec > self.freshness_ttl_sec

        if self._last_status == ProviderStatus.DISABLED:
            mode = DataMode.UNAVAILABLE
        elif self._last_status == ProviderStatus.OK and not is_stale:
            mode = DataMode.LIVE
        elif self._last_success_utc is not None and is_stale:
            mode = DataMode.HISTORICAL
        else:
            mode = DataMode.UNAVAILABLE

        return TrafficStatusSnapshot(
            provider=self.adapter.provider_name,
            provider_status=self._last_status,
            connected=self._last_status == ProviderStatus.OK,
            last_successful_observation_utc=self._last_success_utc,
            observation_freshness_sec=freshness_sec,
            is_stale=is_stale,
            data_mode=mode,
            error_message=self._last_error,
        )

    def list_observations(
        self,
        data_mode: Optional[DataMode] = None,
        matched_only: Optional[bool] = None,
        now_utc: Optional[datetime] = None,
    ) -> List[StoredTrafficRecord]:
        now = now_utc or datetime.now(timezone.utc)
        records = self.store.list_observations(data_mode=data_mode, matched_only=matched_only)
        return [
            StoredTrafficRecord(
                record_id=r.record_id,
                observation=self.apply_freshness(r.observation, now_utc=now),
                match=r.match,
                stored_at_utc=r.stored_at_utc,
            )
            for r in records
        ]

    def get_segment_traffic(
        self, segment_id: str, now_utc: Optional[datetime] = None
    ) -> List[StoredTrafficRecord]:
        now = now_utc or datetime.now(timezone.utc)
        return [
            StoredTrafficRecord(
                record_id=r.record_id,
                observation=self.apply_freshness(r.observation, now_utc=now),
                match=r.match,
                stored_at_utc=r.stored_at_utc,
            )
            for r in self.store.get_by_segment(segment_id)
        ]

    def get_coverage(self, now_utc: Optional[datetime] = None) -> TrafficCoverageSummary:
        records = self.list_observations(now_utc=now_utc)
        conf_counts = Counter(r.match.match_confidence.value for r in records)
        matched_segs = {r.match.segment_id for r in records if r.match.matched and r.match.segment_id}
        unmatched = sum(1 for r in records if not r.match.matched)
        stale = sum(1 for r in records if r.observation.quality_flag == QualityFlag.STALE)
        return TrafficCoverageSummary(
            study_area="Bengaluru Urban (point-sampled observations only)",
            total_observations=len(records),
            matched_road_segments=len(matched_segs),
            unmatched_observations=unmatched,
            matching_confidence_distribution=dict(conf_counts),
            freshness_ttl_sec=self.freshness_ttl_sec,
            stale_observations=stale,
        )


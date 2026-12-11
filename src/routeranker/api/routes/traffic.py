"""FastAPI routes for Milestone 4.2 Traffic Intelligence."""

import math
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from routeranker.api.dependencies import get_app_service
from routeranker.api.schemas import (
    PaginatedTrafficObservationsResponse,
    PaginationMeta,
    SegmentTrafficResponse,
    TrafficCoverageResponse,
    TrafficForecastResponse,
    TrafficObservationItem,
    TrafficSegmentMatchItem,
    TrafficStatusResponse,
)
from routeranker.api.services.application_service import ApplicationService
from routeranker.ingestion.schemas import DataMode
from routeranker.traffic.storage import StoredTrafficRecord

router = APIRouter(prefix="/traffic", tags=["traffic"])


def _to_obs_item(rec: StoredTrafficRecord) -> TrafficObservationItem:
    obs = rec.observation
    m = rec.match
    return TrafficObservationItem(
        record_id=rec.record_id,
        observed_at_utc=obs.observed_at_utc.isoformat(),
        received_at_utc=obs.received_at_utc.isoformat() if obs.received_at_utc else None,
        source_provider=obs.source_provider,
        data_mode=obs.data_mode.value,
        quality_flag=obs.quality_flag.value,
        latitude=obs.latitude,
        longitude=obs.longitude,
        current_speed_kmh=obs.current_speed_kmh,
        free_flow_speed_kmh=obs.free_flow_speed_kmh,
        current_travel_time_sec=obs.current_travel_time_sec,
        free_flow_travel_time_sec=obs.free_flow_travel_time_sec,
        congestion_ratio=obs.congestion_ratio,
        confidence_score=obs.confidence_score,
        road_closure=obs.road_closure,
        match=TrafficSegmentMatchItem(
            matched=m.matched,
            segment_id=m.segment_id,
            u_node_id=m.u_node_id,
            v_node_id=m.v_node_id,
            edge_key=m.edge_key,
            osm_way_id=m.osm_way_id,
            match_confidence=m.match_confidence.value,
            distance_to_edge_m=m.distance_to_edge_m,
            bearing_diff_deg=m.bearing_diff_deg,
            candidate_count=m.candidate_count,
            ambiguity_reason=m.ambiguity_reason,
        ),
    )


@router.get("/status", response_model=TrafficStatusResponse)
def get_traffic_status(svc: ApplicationService = Depends(get_app_service)):
    snap = svc.traffic_service.get_status()
    return TrafficStatusResponse(
        provider=snap.provider,
        provider_status=snap.provider_status.value,
        connected=snap.connected,
        last_successful_observation_utc=(
            snap.last_successful_observation_utc.isoformat()
            if snap.last_successful_observation_utc
            else None
        ),
        observation_freshness_sec=snap.observation_freshness_sec,
        is_stale=snap.is_stale,
        data_mode=snap.data_mode.value,
        error_message=snap.error_message,
    )


@router.get("/observations", response_model=PaginatedTrafficObservationsResponse)
def get_traffic_observations(
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    data_mode: Optional[DataMode] = Query(None),
    matched_only: Optional[bool] = Query(None),
    svc: ApplicationService = Depends(get_app_service),
):
    all_items = svc.traffic_service.list_observations(data_mode=data_mode, matched_only=matched_only)
    total = len(all_items)
    total_pages = max(1, math.ceil(total / page_size)) if total else 1
    start = (page - 1) * page_size
    page_items = [_to_obs_item(r) for r in all_items[start : start + page_size]]
    return PaginatedTrafficObservationsResponse(
        pagination=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total,
            total_pages=total_pages,
        ),
        items=page_items,
    )


@router.get("/segments/{segment_id}", response_model=SegmentTrafficResponse)
def get_segment_traffic(segment_id: str, svc: ApplicationService = Depends(get_app_service)):
    records = svc.traffic_service.get_segment_traffic(segment_id)
    if not records:
        raise HTTPException(
            status_code=404,
            detail=f"No verified traffic observations found for segment '{segment_id}'.",
        )
    return SegmentTrafficResponse(
        segment_id=segment_id,
        observation_count=len(records),
        observations=[_to_obs_item(r) for r in records],
    )


@router.get("/coverage", response_model=TrafficCoverageResponse)
def get_traffic_coverage(svc: ApplicationService = Depends(get_app_service)):
    cov = svc.traffic_service.get_coverage()
    return TrafficCoverageResponse(
        study_area=cov.study_area,
        total_observations=cov.total_observations,
        matched_road_segments=cov.matched_road_segments,
        unmatched_observations=cov.unmatched_observations,
        matching_confidence_distribution=cov.matching_confidence_distribution,
        freshness_ttl_sec=cov.freshness_ttl_sec,
        stale_observations=cov.stale_observations,
    )


@router.get("/forecast", response_model=TrafficForecastResponse)
def get_traffic_forecast(
    segment_id: str = Query(..., min_length=1),
    horizon_minutes: int = Query(15, ge=5, le=120),
    svc: ApplicationService = Depends(get_app_service),
):
    fc = svc.forecast_service.forecast_segment(segment_id=segment_id, horizon_minutes=horizon_minutes)
    return TrafficForecastResponse(
        forecast_id=fc.forecast_id,
        segment_id=fc.segment_id,
        forecast_horizon_minutes=fc.forecast_horizon_minutes,
        predicted_speed_kmh=fc.predicted_speed_kmh,
        model_version=fc.model_version,
        dataset_fingerprint=fc.dataset_fingerprint,
        data_source=fc.data_source,
        data_mode=fc.data_mode.value,
        quality_flag=fc.quality_flag.value,
        prediction_timestamp_utc=fc.prediction_timestamp_utc.isoformat(),
        training_period_utc=fc.training_period_utc,
        data_freshness_sec=fc.data_freshness_sec,
        confidence_note=fc.confidence_note,
    )


@router.get("/forecast/segments/{segment_id}", response_model=TrafficForecastResponse)
def get_segment_traffic_forecast(
    segment_id: str,
    horizon_minutes: int = Query(15, ge=5, le=120),
    svc: ApplicationService = Depends(get_app_service),
):
    return get_traffic_forecast(segment_id=segment_id, horizon_minutes=horizon_minutes, svc=svc)



"""FastAPI routes for Milestone 4.5 Real-Time Bus Tracking & Telemetry."""

import math
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from routeranker.api.dependencies import get_app_service
from routeranker.api.schemas import (
    GeoJSONFeatureCollection,
    PaginatedVehiclesResponse,
    PaginationMeta,
    UpcomingStopsResponse,
    VehicleSummaryItem,
    VehicleTrackingStatusResponse,
)
from routeranker.api.services.application_service import ApplicationService
from routeranker.ingestion.schemas import DataMode
from routeranker.vehicles.matcher import VehicleMatchStatus
from routeranker.vehicles.storage import StoredVehicleRecord

router = APIRouter(prefix="/vehicles", tags=["vehicles"])


def _to_vehicle_item(rec: StoredVehicleRecord) -> VehicleSummaryItem:
    p = rec.position
    return VehicleSummaryItem(
        vehicle_id=p.vehicle_id,
        route_id=p.route_id,
        trip_id=p.trip_id,
        direction_id=p.direction_id,
        latitude=p.latitude,
        longitude=p.longitude,
        bearing_deg=p.bearing_deg,
        speed_mps=p.speed_mps,
        observed_at_utc=p.observed_at_utc.isoformat(),
        data_mode=p.data_mode.value,
        quality_flag=p.quality_flag.value,
        matching_status=rec.road_match.status.value,
        segment_id=rec.road_match.segment_id,
        route_association_status=rec.route_association.status.value,
        next_stop_id=rec.next_stop.next_stop_id,
        next_stop_name=rec.next_stop.next_stop_name,
    )


@router.get("/status", response_model=VehicleTrackingStatusResponse)
def get_vehicles_status(svc: ApplicationService = Depends(get_app_service)):
    st = svc.vehicle_service.get_status()
    return VehicleTrackingStatusResponse(
        provider=st.provider,
        provider_status=st.provider_status.value,
        connected=st.connected,
        data_mode=st.data_mode.value,
        last_poll_utc=st.last_poll_utc.isoformat() if st.last_poll_utc else None,
        total_observed_vehicles=st.total_observed_vehicles,
        fresh_vehicles=st.fresh_vehicles,
        stale_vehicles=st.stale_vehicles,
        matched_vehicles=st.matched_vehicles,
        unmatched_vehicles=st.unmatched_vehicles,
        polling_active=st.polling_active,
        poll_interval_sec=st.poll_interval_sec,
        freshness_ttl_sec=st.freshness_ttl_sec,
        error_message=st.error_message,
    )


@router.get("/geojson", response_model=GeoJSONFeatureCollection)
def get_vehicles_geojson(
    route_id: Optional[str] = Query(None),
    svc: ApplicationService = Depends(get_app_service),
):
    return svc.vehicle_service.to_geojson(route_id=route_id)


@router.get("", response_model=PaginatedVehiclesResponse)
def list_vehicles(
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    route_id: Optional[str] = Query(None),
    trip_id: Optional[str] = Query(None),
    vehicle_id: Optional[str] = Query(None),
    data_mode: Optional[DataMode] = Query(None),
    matching_status: Optional[VehicleMatchStatus] = Query(None),
    svc: ApplicationService = Depends(get_app_service),
):
    items = svc.vehicle_service.store.list_latest(
        route_id=route_id,
        trip_id=trip_id,
        vehicle_id=vehicle_id,
        data_mode=data_mode,
        matching_status=matching_status,
    )
    total = len(items)
    total_pages = max(1, math.ceil(total / page_size)) if total else 1
    start = (page - 1) * page_size
    page_items = [_to_vehicle_item(r) for r in items[start : start + page_size]]
    return PaginatedVehiclesResponse(
        pagination=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total,
            total_pages=total_pages,
        ),
        items=page_items,
    )


@router.get("/{vehicle_id}", response_model=VehicleSummaryItem)
def get_vehicle_detail(vehicle_id: str, svc: ApplicationService = Depends(get_app_service)):
    rec = svc.vehicle_service.store.get_latest(vehicle_id)
    if rec is None:
        raise HTTPException(
            status_code=404,
            detail=f"Vehicle '{vehicle_id}' has no observed position.",
        )
    return _to_vehicle_item(rec)


@router.get("/{vehicle_id}/history", response_model=PaginatedVehiclesResponse)
def get_vehicle_history(
    vehicle_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    svc: ApplicationService = Depends(get_app_service),
):
    hist = svc.vehicle_service.store.get_history(vehicle_id)
    total = len(hist)
    total_pages = max(1, math.ceil(total / page_size)) if total else 1
    start = (page - 1) * page_size
    return PaginatedVehiclesResponse(
        pagination=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total,
            total_pages=total_pages,
        ),
        items=[_to_vehicle_item(r) for r in hist[start : start + page_size]],
    )


@router.get("/{vehicle_id}/upcoming-stops", response_model=UpcomingStopsResponse)
def get_vehicle_upcoming_stops(vehicle_id: str, svc: ApplicationService = Depends(get_app_service)):
    rec = svc.vehicle_service.store.get_latest(vehicle_id)
    if rec is None:
        return UpcomingStopsResponse(
            vehicle_id=vehicle_id,
            available=False,
            association_confidence="UNAVAILABLE",
            unavailable_reason="Vehicle telemetry unavailable.",
        )
    nxt = rec.next_stop
    return UpcomingStopsResponse(
        vehicle_id=vehicle_id,
        available=nxt.available,
        route_id=nxt.route_id,
        trip_id=nxt.trip_id,
        pattern_id=nxt.pattern_id,
        current_stop_index=nxt.current_stop_index,
        next_stop_id=nxt.next_stop_id,
        next_stop_name=nxt.next_stop_name,
        upcoming_stop_ids=nxt.upcoming_stop_ids,
        association_confidence=nxt.association_confidence,
        unavailable_reason=nxt.unavailable_reason,
    )


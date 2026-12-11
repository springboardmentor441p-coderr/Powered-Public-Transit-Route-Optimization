"""Network summary, metrics, paginated routes, and paginated/GeoJSON stops endpoints."""

import math
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException, Query

from routeranker.api.dependencies import get_app_service
from routeranker.api.schemas import (
    GeoJSONFeature,
    GeoJSONFeatureCollection,
    PaginatedRoutesResponse,
    PaginatedStopsResponse,
    PaginationMeta,
    RouteListItem,
    StopListItem,
)
from routeranker.api.services.application_service import ApplicationService

router = APIRouter(prefix="/network", tags=["Network"])


def _parse_bbox(bbox: Optional[str]) -> Optional[Tuple[float, float, float, float]]:
    if not bbox:
        return None
    parts = [p.strip() for p in bbox.split(",")]
    if len(parts) != 4:
        raise HTTPException(status_code=400, detail="bbox must be 'min_lon,min_lat,max_lon,max_lat'.")
    try:
        min_lon, min_lat, max_lon, max_lat = (float(x) for x in parts)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="bbox coordinates must be numeric.") from exc
    if min_lon > max_lon or min_lat > max_lat:
        raise HTTPException(status_code=400, detail="Invalid bbox bounds (min > max).")
    return min_lon, min_lat, max_lon, max_lat


@router.get("/summary")
def get_network_summary(service: ApplicationService = Depends(get_app_service)) -> Dict[str, Any]:
    """Return network structure and service coverage summary."""
    return {
        "network_structure": service.network_eval_summary["network_structure"],
        "service_and_coverage": service.network_eval_summary["service_and_coverage"],
        "warnings": service.network_eval_summary.get("warnings", []),
    }


@router.get("/metrics")
def get_network_metrics(service: ApplicationService = Depends(get_app_service)) -> Dict[str, Any]:
    """Return full structured evaluation metrics across all 4 evaluation dimensions."""
    return service.network_eval_summary


@router.get("/routes", response_model=PaginatedRoutesResponse)
def list_network_routes(
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    qc_decision: Optional[str] = Query(None),
    has_incomplete: Optional[bool] = Query(None),
    search: Optional[str] = Query(None),
    service: ApplicationService = Depends(get_app_service),
) -> PaginatedRoutesResponse:
    """List paginated active urban routes with optional QC and search filters."""
    items = service.route_list_sorted
    if qc_decision:
        items = [r for r in items if r["qc_decisions"].get(qc_decision, 0) > 0]
    if has_incomplete is True:
        items = [r for r in items if r["incomplete_pattern_count"] > 0]
    elif has_incomplete is False:
        items = [r for r in items if r["incomplete_pattern_count"] == 0]
    if search:
        q = search.strip().lower()
        items = [
            r
            for r in items
            if q in r["route_id"].lower() or (r.get("route_short_name") or "").lower().find(q) >= 0
        ]

    total = len(items)
    total_pages = max(1, math.ceil(total / page_size))
    start = (page - 1) * page_size
    page_items = [RouteListItem(**x) for x in items[start : start + page_size]]

    return PaginatedRoutesResponse(
        pagination=PaginationMeta(page=page, page_size=page_size, total_items=total, total_pages=total_pages),
        items=page_items,
    )


@router.get("/stops", response_model=PaginatedStopsResponse)
def list_network_stops(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    routable: Optional[bool] = Query(None),
    snap_status: Optional[str] = Query(None),
    bbox: Optional[str] = Query(None, description="min_lon,min_lat,max_lon,max_lat"),
    search: Optional[str] = Query(None),
    service: ApplicationService = Depends(get_app_service),
) -> PaginatedStopsResponse:
    """List paginated urban stops with optional routability, snap status, bbox, and search filters."""
    bounds = _parse_bbox(bbox)
    items = service.stops_sorted
    if routable is not None:
        items = [s for s in items if s["routable"] is routable]
    if snap_status:
        items = [s for s in items if s["snap_status"] == snap_status]
    if bounds is not None:
        min_lon, min_lat, max_lon, max_lat = bounds
        items = [s for s in items if min_lon <= s["lon"] <= max_lon and min_lat <= s["lat"] <= max_lat]
    if search:
        q = search.strip().lower()
        items = [s for s in items if q in s["stop_id"].lower() or q in s["stop_name"].lower()]

    total = len(items)
    total_pages = max(1, math.ceil(total / page_size))
    start = (page - 1) * page_size
    page_items = [StopListItem(**x) for x in items[start : start + page_size]]

    return PaginatedStopsResponse(
        pagination=PaginationMeta(page=page, page_size=page_size, total_items=total, total_pages=total_pages),
        items=page_items,
    )


@router.get("/stops/geojson", response_model=GeoJSONFeatureCollection)
def get_stops_geojson(
    bbox: Optional[str] = Query(None, description="min_lon,min_lat,max_lon,max_lat"),
    routable: Optional[bool] = Query(None),
    limit: int = Query(500, ge=1, le=2000),
    service: ApplicationService = Depends(get_app_service),
) -> GeoJSONFeatureCollection:
    """Return WGS84 GeoJSON FeatureCollection of stops for MapLibre."""
    bounds = _parse_bbox(bbox)
    items = service.stops_sorted
    if routable is not None:
        items = [s for s in items if s["routable"] is routable]
    if bounds is not None:
        min_lon, min_lat, max_lon, max_lat = bounds
        items = [s for s in items if min_lon <= s["lon"] <= max_lon and min_lat <= s["lat"] <= max_lat]

    selected = items[:limit]
    features = [
        GeoJSONFeature(
            id=s["stop_id"],
            geometry={"type": "Point", "coordinates": [s["lon"], s["lat"]]},
            properties={
                "stop_id": s["stop_id"],
                "stop_name": s["stop_name"],
                "snap_status": s["snap_status"],
                "terminal_classification": s["terminal_classification"],
                "routable": s["routable"],
            },
        )
        for s in selected
    ]
    return GeoJSONFeatureCollection(
        features=features,
        metadata={"crs": "EPSG:4326", "returned": len(features), "total_matching": len(items)},
    )


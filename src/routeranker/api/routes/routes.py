"""Route analysis, GeoJSON, and route-level alternatives endpoints."""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query

from routeranker.api.dependencies import get_app_service
from routeranker.api.schemas import (
    GeoJSONFeature,
    GeoJSONFeatureCollection,
    PatternDetail,
    RouteDetailResponse,
)
from routeranker.api.services.application_service import (
    ApplicationService,
    EndpointNotFoundError,
    EndpointNotRoutableError,
)

router = APIRouter(prefix="/routes", tags=["Routes"])


@router.get("/{route_id}", response_model=RouteDetailResponse)
def get_route_detail(
    route_id: str,
    service: ApplicationService = Depends(get_app_service),
) -> RouteDetailResponse:
    """Return route metadata, patterns, stop sequences, geometry, restrictions, and QC status."""
    grp = service.routes_index.get(route_id)
    if grp is None:
        raise HTTPException(status_code=404, detail=f"Route '{route_id}' not found.")

    patterns: List[PatternDetail] = []
    for pid in grp["pattern_ids"]:
        rec = service.read_pattern_revalidation_record(pid)
        if rec is None:
            continue
        qc = service.qc_by_pid.get(pid) or {}
        patterns.append(
            PatternDetail(
                pattern_id=pid,
                route_id=rec["route_id"],
                route_short_name=rec.get("route_short_name"),
                direction_id=rec.get("direction_id"),
                trip_count=int(rec.get("trip_count") or 0),
                stop_count=int(rec.get("stop_count") or 0),
                ordered_stop_ids=rec.get("ordered_stop_ids") or [],
                integration_status=rec.get("integration_status") or "UNKNOWN",
                is_complete_route=bool(rec.get("is_complete_route")),
                reconstructed_distance_m=float(rec.get("reconstructed_distance_m") or 0.0),
                total_road_edges=int(rec.get("total_road_edges") or 0),
                topology_status=rec.get("topology_status"),
                endpoint_status=rec.get("endpoint_status"),
                geometry_status=rec.get("geometry_status"),
                shape_alignment_status=rec.get("shape_alignment_status"),
                restriction_status=rec.get("restriction_status"),
                restriction_compliance_status=rec.get("restriction_compliance_status"),
                operational_status=rec.get("operational_status"),
                updated_qc_decision=qc.get("updated_qc_decision"),
                warnings=rec.get("warnings") or [],
                failure_reasons=rec.get("failure_reasons") or [],
                shape_comparison=rec.get("shape_comparison") or {},
            )
        )

    return RouteDetailResponse(
        route_id=route_id,
        route_short_name=grp.get("route_short_name"),
        pattern_count=len(patterns),
        patterns=patterns,
    )


@router.get("/{route_id}/geojson", response_model=GeoJSONFeatureCollection)
def get_route_geojson(
    route_id: str,
    pattern_id: Optional[str] = Query(None),
    service: ApplicationService = Depends(get_app_service),
) -> GeoJSONFeatureCollection:
    """Return WGS84 GeoJSON FeatureCollection for a route's reconstructed patterns."""
    grp = service.routes_index.get(route_id)
    if grp is None:
        raise HTTPException(status_code=404, detail=f"Route '{route_id}' not found.")

    target_pids = [pattern_id] if pattern_id else grp["pattern_ids"]
    features: List[GeoJSONFeature] = []
    for pid in target_pids:
        if pid not in grp["pattern_ids"]:
            raise HTTPException(status_code=404, detail=f"Pattern '{pid}' not found on route '{route_id}'.")
        feat = service.read_pattern_geojson_feature(pid)
        if feat is not None:
            props = dict(feat.get("properties") or {})
            props.pop("source_provenance", None)
            features.append(GeoJSONFeature(id=feat.get("id"), geometry=feat.get("geometry"), properties=props))

    return GeoJSONFeatureCollection(
        features=features,
        metadata={"crs": "EPSG:4326", "route_id": route_id, "pattern_count": len(features)},
    )


@router.get("/{route_id}/alternatives")
def get_route_alternatives(
    route_id: str,
    pattern_id: Optional[str] = Query(None),
    max_detour_ratio: float = Query(1.50, ge=1.0, le=3.0),
    target_candidates: int = Query(3, ge=1, le=5),
    service: ApplicationService = Depends(get_app_service),
) -> Dict[str, Any]:
    """Generate and return restriction-aware alternative O-D corridors for a route pattern."""
    grp = service.routes_index.get(route_id)
    if grp is None:
        raise HTTPException(status_code=404, detail=f"Route '{route_id}' not found.")

    pid = pattern_id or grp["pattern_ids"][0]
    if pid not in grp["pattern_ids"]:
        raise HTTPException(status_code=404, detail=f"Pattern '{pid}' not found on route '{route_id}'.")

    meta = service.pattern_meta[pid]
    sids = meta.get("ordered_stop_ids") or []
    if len(sids) < 2:
        raise HTTPException(status_code=422, detail=f"Pattern '{pid}' has fewer than 2 stops.")

    try:
        result = service.run_optimization_sync(
            origin_stop_id=sids[0],
            destination_stop_id=sids[-1],
            pattern_id=pid,
            route_id=route_id,
            max_detour_ratio=max_detour_ratio,
            target_candidates=target_candidates,
        )
    except (EndpointNotFoundError, EndpointNotRoutableError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return result


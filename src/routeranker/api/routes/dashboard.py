"""Dashboard summary endpoint."""

from fastapi import APIRouter, Depends

from routeranker.api.dependencies import get_app_service
from routeranker.api.schemas import DashboardSummaryResponse, QualityDistribution
from routeranker.api.services.application_service import ApplicationService

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse)
def get_dashboard_summary(service: ApplicationService = Depends(get_app_service)) -> DashboardSummaryResponse:
    """Return verified network-level KPIs, coverage, redundancy, and QC breakdown."""
    ev = service.network_eval_summary
    ns = ev["network_structure"]
    sc = ev["service_and_coverage"]

    return DashboardSummaryResponse(
        active_route_count=ns["total_active_routes_represented"]["value"],
        stop_count=ns["total_urban_stops"]["value"],
        scheduled_trips_per_day=ns["total_urban_trips"]["value"],
        scheduled_vehicle_kilometres_per_day=sc["scheduled_vehicle_kilometres_per_day"]["value"],
        vkt_note=(
            "Scheduled GTFS VKT across 5,589 complete non-rejected VALID patterns "
            "(includes 926 HOLD_FOR_REMEDIATION complete routes; excludes 1,579 incomplete, "
            "95 rejected, and 110 repeated-stop patterns). NOT actual operated AVL VKT, and "
            "not directly comparable to Milestone 2 shape-based VKT (1,091,488.6 km/day) due to "
            "different route populations and physical road-network routing."
        ),
        stop_coverage_pct=sc["stop_coverage"]["value"],
        route_coverage_pct=sc["route_coverage"]["value"],
        network_connectivity=ns["network_connectivity"]["value"],
        route_overlap_patterns_per_edge=sc["route_overlap"]["value"],
        corridor_redundancy_pct=sc["corridor_redundancy"]["value"],
        quality_distribution=QualityDistribution(
            ACCEPT_FOR_NETWORK_EVALUATION=service.qc_counts.get("ACCEPT_FOR_NETWORK_EVALUATION", 0),
            ACCEPT_WITH_REVIEW_FLAG=service.qc_counts.get("ACCEPT_WITH_REVIEW_FLAG", 0),
            HOLD_FOR_REMEDIATION=service.qc_counts.get("HOLD_FOR_REMEDIATION", 0),
            REJECT_INVALID_SOURCE_DATA=service.qc_counts.get("REJECT_INVALID_SOURCE_DATA", 0),
            HOLD_COMPLETE_SUBSET=service.hold_complete_count,
            HOLD_INCOMPLETE_SUBSET=service.hold_incomplete_count,
        ),
        metric_definitions={
            "stop_coverage": sc["stop_coverage"]["calculation_method"],
            "route_coverage": sc["route_coverage"]["calculation_method"],
            "corridor_redundancy": sc["corridor_redundancy"]["calculation_method"],
            "scheduled_vehicle_kilometres_per_day": sc["scheduled_vehicle_kilometres_per_day"]["calculation_method"],
        },
        data_quality_warnings=list(ev.get("warnings") or []) + list(ev.get("limitations") or []),
    )


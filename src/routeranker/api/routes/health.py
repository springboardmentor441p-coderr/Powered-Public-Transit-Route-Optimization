"""Health check endpoint."""

from fastapi import APIRouter, Depends

from routeranker.api.dependencies import get_app_service
from routeranker.api.schemas import HealthResponse
from routeranker.api.services.application_service import ApplicationService

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse)
def get_health(service: ApplicationService = Depends(get_app_service)) -> HealthResponse:
    """Return backend readiness across dataset indexes, road graph, and optimization engine."""
    status = "ok" if service.dataset_ready else "degraded"
    return HealthResponse(
        status=status,
        backend_version=service.BACKEND_VERSION,
        dataset_ready=service.dataset_ready,
        road_graph_ready=service.road_graph_ready,
        optimization_engine_ready=service.optimization_engine_ready,
        active_patterns_loaded=len(service.pattern_meta),
        urban_stops_loaded=len(service.stops_by_id),
    )


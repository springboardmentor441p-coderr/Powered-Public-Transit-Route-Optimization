"""Controlled deterministic FastAPI backend launcher for Milestone 4.8.3 browser E2E tests.

Loads read-only Bengaluru dataset indexes in lazy mode (no 1.52M-node PBF load),
attaches a small deterministic directed MultiDiGraph for real O-D predictive
optimization execution, and isolates scenario persistence to a temporary directory.
"""

from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import networkx as nx
import uvicorn

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.config import TurnRestrictionConfig
from routeranker.road_router import RoutingEndpoint
from routeranker.scenarios.storage import FileNetworkScenarioStore
from routeranker.turn_restrictions import TurnRestrictionIndex


def build_e2e_app():
    tmp_scn_dir = Path(tempfile.mkdtemp(prefix="routeranker_e2e_scn_"))
    svc = ApplicationService(load_graph=False)
    svc.initialize()

    # Isolate network scenario persistence from production outputs/
    svc.network_scenarios.clear()
    svc.network_evaluations.clear()
    svc.network_scenario_store = FileNetworkScenarioStore(tmp_scn_dir)

    # Small deterministic directed road graph fixture (preserves directionality & bus_accessible)
    g = nx.MultiDiGraph()
    g.add_node(1, lat=12.9700, lon=77.5900)
    g.add_node(2, lat=12.9710, lon=77.5950)
    g.add_node(3, lat=12.9720, lon=77.6000)
    g.add_node(4, lat=12.9680, lon=77.5950)
    g.add_edge(1, 2, key=0, length_m=400.0, osm_way_id=10, bus_accessible=True, highway="primary", oneway=True)
    g.add_edge(2, 3, key=0, length_m=400.0, osm_way_id=20, bus_accessible=True, highway="primary", oneway=True)
    g.add_edge(1, 4, key=0, length_m=500.0, osm_way_id=30, bus_accessible=True, highway="secondary", oneway=True)
    g.add_edge(4, 3, key=0, length_m=500.0, osm_way_id=31, bus_accessible=True, highway="secondary", oneway=True)

    turn_idx = TurnRestrictionIndex(
        restrictions=[],
        config=TurnRestrictionConfig(enforce_turn_restrictions=True),
    )

    class _DeterministicE2EResolver:
        def resolve_stop(self, stop_id: str) -> SimpleNamespace:
            if stop_id in ("20623", "S1"):
                return SimpleNamespace(
                    routable=True,
                    endpoint=RoutingEndpoint.from_graph_node(1, stop_id),
                    rejection_reason=None,
                    snap_status="SNAP_OK",
                )
            if stop_id in ("20686", "S3"):
                return SimpleNamespace(
                    routable=True,
                    endpoint=RoutingEndpoint.from_graph_node(3, stop_id),
                    rejection_reason=None,
                    snap_status="SNAP_OK",
                )
            return SimpleNamespace(
                routable=False,
                endpoint=None,
                rejection_reason="Stop not mapped in deterministic E2E graph fixture.",
                snap_status="UNMAPPED",
            )

    svc.set_routing_components(g, turn_idx, _DeterministicE2EResolver())  # type: ignore[arg-type]
    app = create_app(service=svc)
    app.state._e2e_tmp_dir = tmp_scn_dir
    return app, tmp_scn_dir


if __name__ == "__main__":
    app, tmp_dir = build_e2e_app()
    try:
        uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


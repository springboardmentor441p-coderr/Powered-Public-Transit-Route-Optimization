"""Shared application service managing dataset indexes, road graph, optimizer, and scenarios."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid

import networkx as nx

from routeranker.config import DiversePathConfig, TurnRestrictionConfig
from routeranker.gtfs_road_integrator import StopEndpointResolver
from routeranker.ingestion.avl_adapter import AuthorizedBmtcAvlAdapter, GtfsRtVehiclePositionsAdapter
from routeranker.ingestion.config import IngestionConfig
from routeranker.ingestion.interfaces import DisabledAVLAdapter, DisabledTrafficAdapter
from routeranker.ingestion.traffic_adapter import TomTomFlowTrafficAdapter
from routeranker.models.arrival import ArrivalTimePredictor
from routeranker.models.demand import DemandForecastService
from routeranker.models.traffic import TrafficForecastService
from routeranker.optimization import (
    CandidateRouteInput,
    DirectedEdgeSpec,
    ObjectiveId,
    OptimizationProfile,
    PredictiveCandidateEvaluator,
    PredictiveOptimizationRequest,
    PredictiveOptimizationService,
)
from routeranker.network_evaluator import NetworkEvaluator
from routeranker.network_optimizer import (
    ControlledNetworkOptimizer,
    RankingCriteria,
    RouteOptimizationResult,
    ScenarioManager,
)
from routeranker.road_graph import RoadGraphBuilder
from routeranker.traffic import RoadSegmentMatcher, TrafficService
from routeranker.turn_restrictions import TurnRestrictionIndex, load_turn_restrictions_from_pbf
from routeranker.vehicles import (
    InMemoryVehicleStore,
    RouteStopAssociator,
    VehicleRoadMatcher,
    VehicleTrackingService,
)

logger = logging.getLogger(__name__)


class DuplicateScenarioExecutionError(RuntimeError):
    """Raised when a scenario evaluation is already running."""


class EndpointNotFoundError(LookupError):
    """Raised when a requested stop ID is not found in urban stop index."""


class EndpointNotRoutableError(ValueError):
    """Raised when a requested stop ID is non-routable."""


class ApplicationService:
    """Singleton service initialized once in FastAPI lifespan."""

    BACKEND_VERSION = "1.0.0"

    def __init__(
        self,
        outputs_dir: Path = Path("outputs"),
        pbf_path: Path = Path("dataset/processed/bengaluru_roads.osm.pbf"),
        load_graph: Optional[bool] = None,
    ) -> None:
        self.outputs_dir = Path(outputs_dir)
        self.reval_dir = self.outputs_dir / "restriction_aware_revalidation"
        self.eval_dir = self.outputs_dir / "network_evaluation"
        self.pbf_path = Path(pbf_path)

        if load_graph is None:
            lazy_val = os.environ.get(
                "ROUTERANKER_LAZY_GRAPH",
                os.environ.get("ROUTERANKER_LAZY_LOAD_GRAPH", "0"),
            )
            load_graph = lazy_val != "1"
        self._load_graph_on_init = load_graph

        self.dataset_ready = False
        self.road_graph_ready = False
        self.optimization_engine_ready = False

        self.network_eval_summary: Dict[str, Any] = {}
        self.qc_by_pid: Dict[str, Dict[str, Any]] = {}
        self.qc_counts: Counter = Counter()
        self.hold_complete_count = 0
        self.hold_incomplete_count = 0

        # Lightweight indexes for O(1) lookup without holding 3.6M edges in memory
        self.routes_index: Dict[str, Dict[str, Any]] = {}
        self.route_list_sorted: List[Dict[str, Any]] = []
        self.pattern_to_route: Dict[str, str] = {}
        self.pattern_meta: Dict[str, Dict[str, Any]] = {}
        self.reval_file_offsets: Dict[str, int] = {}
        self.geom_file_offsets: Dict[str, int] = {}

        self.stops_by_id: Dict[str, Dict[str, Any]] = {}
        self.stops_sorted: List[Dict[str, Any]] = []

        self.graph: Optional[nx.MultiDiGraph] = None
        self.turn_index: Optional[TurnRestrictionIndex] = None
        self.resolver: Optional[StopEndpointResolver] = None
        self.scenario_manager: Optional[ScenarioManager] = None
        self.network_scenarios: Dict[str, Any] = {}
        self.network_evaluations: Dict[str, Any] = {}
        self.network_baseline_routes: Dict[str, Any] = {}
        self.network_scenario_store: Optional[Any] = None

        ing_cfg = IngestionConfig.from_env()
        if ing_cfg.traffic_provider == "tomtom" and ing_cfg.tomtom_api_key:
            t_adapter = TomTomFlowTrafficAdapter(
                api_key=ing_cfg.tomtom_api_key,
                base_url=ing_cfg.tomtom_traffic_base_url,
                zoom=ing_cfg.tomtom_traffic_zoom,
                timeout_sec=ing_cfg.request_timeout_sec,
            )
        else:
            t_adapter = DisabledTrafficAdapter()
        self.traffic_service = TrafficService(
            adapter=t_adapter,
            matcher=RoadSegmentMatcher(graph=None),
            freshness_ttl_sec=ing_cfg.observation_freshness_ttl_sec,
        )
        self.forecast_service = TrafficForecastService(
            store=self.traffic_service.store,  # shared store
            allowed_history_dir=self.outputs_dir / "traffic_history",
        )
        self.demand_service = DemandForecastService(
            allowed_history_dir=self.outputs_dir / "demand_history",
        )
        if ing_cfg.transit_avl_provider == "bmtc_gtfs_rt" and ing_cfg.bmtc_gtfs_rt_vehicle_url:
            avl_adapter = GtfsRtVehiclePositionsAdapter(
                feed_url=ing_cfg.bmtc_gtfs_rt_vehicle_url,
                api_key=ing_cfg.bmtc_api_key,
                timeout_sec=ing_cfg.avl_request_timeout_sec,
            )
        elif ing_cfg.transit_avl_provider == "bmtc_avl_api" and ing_cfg.bmtc_avl_base_url and ing_cfg.bmtc_avl_api_key:
            avl_adapter = AuthorizedBmtcAvlAdapter(
                base_url=ing_cfg.bmtc_avl_base_url,
                api_key=ing_cfg.bmtc_avl_api_key,
                timeout_sec=ing_cfg.avl_request_timeout_sec,
            )
        else:
            avl_adapter = DisabledAVLAdapter()

        self.vehicle_service = VehicleTrackingService(
            adapter=avl_adapter,
            matcher=VehicleRoadMatcher(graph=None, freshness_ttl_sec=ing_cfg.avl_position_freshness_ttl_sec),
            associator=RouteStopAssociator(freshness_ttl_sec=ing_cfg.avl_position_freshness_ttl_sec),
            store=InMemoryVehicleStore(retention_hours=ing_cfg.avl_history_retention_hours),
            freshness_ttl_sec=ing_cfg.avl_position_freshness_ttl_sec,
            poll_interval_sec=ing_cfg.avl_poll_interval_sec,
        )
        self.arrival_predictor = ArrivalTimePredictor(
            freshness_ttl_sec=ing_cfg.avl_position_freshness_ttl_sec
        )
        self.predictive_optimizer = PredictiveOptimizationService(
            evaluator=PredictiveCandidateEvaluator(
                traffic_service=self.traffic_service,
                forecast_service=self.forecast_service,
                demand_service=self.demand_service,
                vehicle_service=self.vehicle_service,
                allow_simulated_evidence=False,
            )
        )

        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="routeranker-job")
        self._shutting_down = False
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._jobs_lock = threading.Lock()
        self._active_scenarios: Set[str] = set()
        self._scenario_lock = threading.Lock()

    def initialize(self) -> None:
        """Load persisted evaluation/revalidation indexes and (optionally) the road graph."""
        t0 = time.perf_counter()
        required = [
            self.eval_dir / "network_evaluation_summary.json",
            self.reval_dir / "pattern_revalidation_results.jsonl",
            self.reval_dir / "pattern_geometry.geojsonl",
            self.reval_dir / "updated_pattern_quality_index.jsonl",
            self.outputs_dir / "stop_snap_results.csv",
            self.outputs_dir / "terminal_access_results.csv",
        ]
        missing = [p.name for p in required if not p.exists()]
        if missing:
            raise FileNotFoundError(f"Required backend dataset files missing: {missing}")

        self.network_eval_summary = json.loads(
            (self.eval_dir / "network_evaluation_summary.json").read_text(encoding="utf-8")
        )

        # 1. Load QC index
        with open(self.reval_dir / "updated_pattern_quality_index.jsonl", "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                pid = rec["pattern_id"]
                self.qc_by_pid[pid] = rec
                dec = rec["updated_qc_decision"]
                self.qc_counts[dec] += 1
                if dec == "HOLD_FOR_REMEDIATION":
                    if rec.get("new_topology_status") == "COMPLETE_TOPOLOGY":
                        self.hold_complete_count += 1
                    else:
                        self.hold_incomplete_count += 1

        # 2. Index revalidation JSONL by byte offset
        route_groups: Dict[str, Dict[str, Any]] = {}
        reval_path = self.reval_dir / "pattern_revalidation_results.jsonl"
        with open(reval_path, "rb") as fb:
            while True:
                offset = fb.tell()
                raw = fb.readline()
                if not raw:
                    break
                s = raw.decode("utf-8").strip()
                if not s:
                    continue
                rec = json.loads(s)
                pid = rec["pattern_id"]
                rid = str(rec["route_id"])
                self.reval_file_offsets[pid] = offset
                self.pattern_to_route[pid] = rid
                qc_dec = (self.qc_by_pid.get(pid) or {}).get("updated_qc_decision", "UNKNOWN")
                self.pattern_meta[pid] = {
                    "pattern_id": pid,
                    "route_id": rid,
                    "route_short_name": rec.get("route_short_name"),
                    "direction_id": rec.get("direction_id"),
                    "trip_count": int(rec.get("trip_count") or 0),
                    "stop_count": int(rec.get("stop_count") or 0),
                    "ordered_stop_ids": rec.get("ordered_stop_ids") or [],
                    "is_complete_route": bool(rec.get("is_complete_route")),
                    "topology_status": rec.get("topology_status"),
                    "updated_qc_decision": qc_dec,
                }

                grp = route_groups.setdefault(
                    rid,
                    {
                        "route_id": rid,
                        "route_short_name": rec.get("route_short_name"),
                        "pattern_ids": [],
                        "pattern_count": 0,
                        "complete_pattern_count": 0,
                        "incomplete_pattern_count": 0,
                        "total_trips": 0,
                        "qc_decisions": Counter(),
                    },
                )
                grp["pattern_ids"].append(pid)
                grp["pattern_count"] += 1
                if rec.get("is_complete_route"):
                    grp["complete_pattern_count"] += 1
                else:
                    grp["incomplete_pattern_count"] += 1
                grp["total_trips"] += int(rec.get("trip_count") or 0)
                grp["qc_decisions"][qc_dec] += 1

        self.routes_index = route_groups
        self.route_list_sorted = sorted(
            [
                {
                    "route_id": g["route_id"],
                    "route_short_name": g["route_short_name"],
                    "pattern_count": g["pattern_count"],
                    "complete_pattern_count": g["complete_pattern_count"],
                    "incomplete_pattern_count": g["incomplete_pattern_count"],
                    "total_trips": g["total_trips"],
                    "qc_decisions": dict(g["qc_decisions"]),
                }
                for g in route_groups.values()
            ],
            key=lambda x: x["route_id"],
        )

        # 3. Index GeoJSONL by byte offset
        geom_path = self.reval_dir / "pattern_geometry.geojsonl"
        with open(geom_path, "rb") as gb:
            while True:
                offset = gb.tell()
                raw = gb.readline()
                if not raw:
                    break
                s = raw.decode("utf-8").strip()
                if not s:
                    continue
                feat = json.loads(s)
                pid = feat.get("id") or (feat.get("properties") or {}).get("pattern_id")
                if pid:
                    self.geom_file_offsets[str(pid)] = offset

        # 4. Load urban stops index
        term_map: Dict[str, Dict[str, str]] = {}
        with open(self.outputs_dir / "terminal_access_results.csv", "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                term_map[r["stop_id"]] = r

        with open(self.outputs_dir / "stop_snap_results.csv", "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                sid = r["stop_id"]
                tr = term_map.get(sid)
                if tr is not None:
                    routable = tr.get("routable") == "True"
                    term_cls = tr.get("access_classification")
                else:
                    routable = r.get("matching_status") in ("HIGH_CONFIDENCE", "MEDIUM_CONFIDENCE")
                    term_cls = None
                item = {
                    "stop_id": sid,
                    "stop_name": r.get("stop_name") or "",
                    "lat": float(r["stop_lat"]),
                    "lon": float(r["stop_lon"]),
                    "snap_status": r.get("matching_status") or "",
                    "terminal_classification": term_cls,
                    "routable": routable,
                }
                self.stops_by_id[sid] = item
        self.stops_sorted = [self.stops_by_id[k] for k in sorted(self.stops_by_id.keys())]

        self.scenario_manager = ScenarioManager(
            storage_dir=self.eval_dir / "scenarios",
            evaluator=NetworkEvaluator(),
        )
        self.vehicle_service.associator = RouteStopAssociator(
            pattern_meta=self.pattern_meta,
            stops_by_id=self.stops_by_id,
            freshness_ttl_sec=self.vehicle_service.freshness_ttl_sec,
        )
        self.arrival_predictor.stops_by_id = self.stops_by_id
        self.ensure_network_scenario_store()
        self.dataset_ready = True

        # 5. Load shared road graph + via-way turn index if enabled
        if self._load_graph_on_init:
            self.ensure_routing_engine_loaded()

        logger.info(
            f"ApplicationService initialized in {round(time.perf_counter() - t0, 2)}s "
            f"(routes={len(self.routes_index)}, stops={len(self.stops_by_id)}, graph_ready={self.road_graph_ready})"
        )

    def ensure_routing_engine_loaded(self) -> None:
        """Load the shared 1.52M-node road graph, via-way restriction index, and resolver once."""
        if self.road_graph_ready and self.optimization_engine_ready:
            return
        if not self.pbf_path.exists():
            raise FileNotFoundError("OSM PBF dataset required for routing engine is unavailable.")
        t_cfg = TurnRestrictionConfig(enforce_turn_restrictions=True, enforce_via_way_restrictions=True)
        t_idx = load_turn_restrictions_from_pbf(self.pbf_path, config=t_cfg)
        graph, _, _, _ = RoadGraphBuilder().build_from_pbf(self.pbf_path)
        t_idx.validate_against_graph(graph)
        resolver = StopEndpointResolver.from_csv_files(graph)
        self.set_routing_components(graph, t_idx, resolver)

    def set_routing_components(
        self,
        graph: nx.MultiDiGraph,
        turn_index: TurnRestrictionIndex,
        resolver: StopEndpointResolver,
    ) -> None:
        """Attach pre-initialized routing components (used at startup and in unit tests)."""
        self.graph = graph
        self.turn_index = turn_index
        self.resolver = resolver
        self.road_graph_ready = True
        self.optimization_engine_ready = True
        self.traffic_service.matcher = RoadSegmentMatcher(graph=graph)
        self.vehicle_service.matcher = VehicleRoadMatcher(
            graph=graph,
            freshness_ttl_sec=self.vehicle_service.freshness_ttl_sec,
        )

    def shutdown(self) -> None:
        self._shutting_down = True
        self._executor.shutdown(wait=False, cancel_futures=True)

    # -------------------------------------------------------------------------
    # O(1) File-Seek Readers
    # -------------------------------------------------------------------------

    def read_pattern_revalidation_record(self, pattern_id: str) -> Optional[Dict[str, Any]]:
        offset = self.reval_file_offsets.get(pattern_id)
        if offset is None:
            return None
        with open(self.reval_dir / "pattern_revalidation_results.jsonl", "rb") as f:
            f.seek(offset)
            return json.loads(f.readline().decode("utf-8"))

    def read_pattern_geojson_feature(self, pattern_id: str) -> Optional[Dict[str, Any]]:
        offset = self.geom_file_offsets.get(pattern_id)
        if offset is None:
            return None
        with open(self.reval_dir / "pattern_geometry.geojsonl", "rb") as f:
            f.seek(offset)
            return json.loads(f.readline().decode("utf-8"))

    # -------------------------------------------------------------------------
    # Optimization & Background Job Helpers
    # -------------------------------------------------------------------------

    def run_optimization_sync(
        self,
        origin_stop_id: str,
        destination_stop_id: str,
        pattern_id: Optional[str] = None,
        route_id: Optional[str] = None,
        max_detour_ratio: float = 1.50,
        target_candidates: int = 3,
        detour_weight: float = 0.60,
        diversity_weight: float = 0.40,
    ) -> Dict[str, Any]:
        """Execute controlled optimization synchronously using shared graph & turn index."""
        if origin_stop_id not in self.stops_by_id:
            raise EndpointNotFoundError(f"Origin stop '{origin_stop_id}' not found.")
        if destination_stop_id not in self.stops_by_id:
            raise EndpointNotFoundError(f"Destination stop '{destination_stop_id}' not found.")

        self.ensure_routing_engine_loaded()
        assert self.graph is not None and self.resolver is not None

        ep1 = self.resolver.resolve_stop(origin_stop_id)
        ep2 = self.resolver.resolve_stop(destination_stop_id)
        if not ep1.routable or ep1.endpoint is None:
            raise EndpointNotRoutableError(
                f"Origin stop '{origin_stop_id}' is non-routable ({ep1.rejection_reason or ep1.snap_status})."
            )
        if not ep2.routable or ep2.endpoint is None:
            raise EndpointNotRoutableError(
                f"Destination stop '{destination_stop_id}' is non-routable ({ep2.rejection_reason or ep2.snap_status})."
            )

        optimizer = ControlledNetworkOptimizer(
            graph=self.graph,
            turn_index=self.turn_index,
            diverse_config=DiversePathConfig(
                target_candidate_count=target_candidates,
                max_detour_ratio=max_detour_ratio,
                use_geodesic_astar=True,
            ),
            ranking_criteria=RankingCriteria(
                detour_weight=detour_weight,
                diversity_weight=diversity_weight,
                max_detour_ratio=max_detour_ratio,
            ),
        )
        res = optimizer.optimize_od_pair(
            pattern_id=pattern_id or f"OD_{origin_stop_id}_TO_{destination_stop_id}",
            route_id=route_id or "CUSTOM_OD",
            route_short_name="CUSTOM",
            origin=ep1.endpoint,
            destination=ep2.endpoint,
        )

        # Build WGS84 GeoJSON FeatureCollection for MapLibre
        features: List[Dict[str, Any]] = []
        for alt in res.alternatives:
            coords = [
                [round(float(self.graph.nodes[n]["lon"]), 7), round(float(self.graph.nodes[n]["lat"]), 7)]
                for n in alt.ordered_nodes
                if n in self.graph
            ]
            features.append(
                {
                    "type": "Feature",
                    "id": alt.candidate_id,
                    "geometry": {"type": "LineString", "coordinates": coords} if len(coords) >= 2 else None,
                    "properties": {
                        "rank": alt.rank,
                        "candidate_id": alt.candidate_id,
                        "distance_m": alt.distance_m,
                        "detour_ratio": alt.detour_ratio,
                        "symmetric_overlap_with_baseline": alt.symmetric_overlap_with_baseline,
                        "score": alt.score,
                        "is_baseline_equivalent": alt.detour_ratio == 1.0 and alt.symmetric_overlap_with_baseline >= 0.9999,
                    },
                }
            )

        alt_items = [
            {
                "rank": a.rank,
                "candidate_id": a.candidate_id,
                "distance_m": a.distance_m,
                "detour_ratio": a.detour_ratio,
                "symmetric_overlap_with_baseline": a.symmetric_overlap_with_baseline,
                "unique_corridor_distance_m": a.unique_corridor_distance_m,
                "turn_restrictions_enforced": a.turn_restrictions_enforced,
                "restriction_compliant": a.restriction_compliant,
                "score": a.score,
                "ranking_explanation": (
                    f"Score={a.score} from detour_weight={detour_weight}*(detour {a.detour_ratio}-1) "
                    f"+ diversity_weight={diversity_weight}*(overlap {a.symmetric_overlap_with_baseline})"
                ),
                "osm_way_ids": a.osm_way_ids,
                "ordered_nodes": a.ordered_nodes,
                "directed_edges": [
                    {
                        "u": e.source_node,
                        "v": e.target_node,
                        "key": e.edge_key,
                        "length_m": e.length_m,
                        "bus_accessible": e.bus_accessible,
                        "osm_way_id": e.osm_way_id,
                    }
                    for e in a.ordered_edges
                ],
                "warnings": a.warnings,
            }
            for a in res.alternatives
        ]

        return {
            "status": res.status,
            "origin_stop_id": origin_stop_id,
            "destination_stop_id": destination_stop_id,
            "baseline_distance_m": res.baseline_distance_m,
            "baseline_edge_count": res.baseline_edge_count,
            "baseline_preserved": res.baseline_preserved,
            "baseline_ordered_nodes": res.baseline_ordered_nodes,
            "baseline_directed_edges": [
                {
                    "u": e.source_node,
                    "v": e.target_node,
                    "key": e.edge_key,
                    "length_m": e.length_m,
                    "bus_accessible": e.bus_accessible,
                    "osm_way_id": e.osm_way_id,
                }
                for e in res.baseline_ordered_edges
            ],
            "alternatives": alt_items,
            "geojson": {
                "type": "FeatureCollection",
                "features": features,
                "metadata": {"crs": "EPSG:4326"},
            },
            "restriction_warnings": res.warnings,
            "failure_reason": res.failure_reason,
        }

    def run_predictive_optimization_sync(
        self,
        origin_stop_id: str,
        destination_stop_id: str,
        candidate_count: int = 3,
        forecast_horizon_minutes: int = 15,
        profile: str = "BALANCED",
        custom_weights: Optional[Dict[str, float]] = None,
        max_detour_ratio: float = 1.50,
        route_id: Optional[str] = None,
        require_live_evidence: bool = False,
    ) -> Dict[str, Any]:
        """Run predictive multi-objective optimization reusing the existing O-D router."""
        base_res = self.run_optimization_sync(
            origin_stop_id=origin_stop_id,
            destination_stop_id=destination_stop_id,
            route_id=route_id,
            max_detour_ratio=max_detour_ratio,
            target_candidates=candidate_count,
        )

        cand_inputs: List[CandidateRouteInput] = []
        alts = base_res.get("alternatives") or []
        for alt in alts:
            directed_edges = [
                DirectedEdgeSpec(
                    u=int(e["u"]),
                    v=int(e["v"]),
                    key=int(e["key"]),
                    length_m=float(e["length_m"]),
                    bus_accessible=bool(e.get("bus_accessible", True)),
                )
                for e in (alt.get("directed_edges") or [])
            ]
            cand_inputs.append(
                CandidateRouteInput(
                    candidate_id=alt["candidate_id"],
                    ordered_nodes=list(alt.get("ordered_nodes") or []),
                    edges=directed_edges,
                    distance_m=float(alt["distance_m"]),
                    detour_ratio=float(alt["detour_ratio"]),
                    baseline_overlap=float(alt["symmetric_overlap_with_baseline"]),
                    restriction_compliant=bool(alt.get("restriction_compliant", True)),
                    route_id=route_id,
                )
            )

        parsed_weights: Optional[Dict[ObjectiveId, float]] = None
        if custom_weights:
            parsed_weights = {ObjectiveId(k): float(v) for k, v in custom_weights.items()}

        baseline_edges = [
            DirectedEdgeSpec(
                u=int(e["u"]),
                v=int(e["v"]),
                key=int(e["key"]),
                length_m=float(e["length_m"]),
                bus_accessible=bool(e.get("bus_accessible", True)),
            )
            for e in (base_res.get("baseline_directed_edges") or [])
        ]
        baseline_in = CandidateRouteInput(
            candidate_id="baseline",
            ordered_nodes=list(base_res.get("baseline_ordered_nodes") or []),
            edges=baseline_edges,
            distance_m=float(base_res["baseline_distance_m"]),
            detour_ratio=1.0,
            route_id=route_id,
        )
        req = PredictiveOptimizationRequest(
            origin_stop_id=origin_stop_id,
            destination_stop_id=destination_stop_id,
            candidate_count=candidate_count,
            forecast_horizon_minutes=forecast_horizon_minutes,
            profile=OptimizationProfile(profile),
            custom_weights=parsed_weights,
            max_detour_ratio=max_detour_ratio,
            route_id=route_id,
            require_live_evidence=require_live_evidence,
        )
        p_res = self.predictive_optimizer.optimize_candidates(
            request=req,
            baseline_candidate=baseline_in,
            candidates=cand_inputs,
        )

        dist_by_cid = {c.candidate_id: c.distance_m for c in cand_inputs}
        base_dist = p_res.baseline.candidate.distance_m if p_res.baseline else None
        cand_items = []
        for rc in p_res.ranking.ranked_candidates:
            p_cand = p_res.pareto.results[rc.candidate_id]
            objs_dict = {
                oid.value: {
                    "objective_id": ov.objective_id.value,
                    "raw_value": ov.raw_value,
                    "unit": ov.unit,
                    "direction": ov.direction.value,
                    "data_source": ov.data_source,
                    "data_mode": ov.data_mode.value,
                    "quality_status": ov.quality_status.value,
                    "observed_at_utc": ov.observed_at_utc.isoformat() if ov.observed_at_utc else None,
                    "available": ov.available,
                    "unavailable_reason": ov.unavailable_reason,
                    "normalized_value": ov.normalized_value,
                    "weight": ov.weight,
                    "weighted_contribution": ov.weighted_contribution,
                }
                for oid, ov in rc.objectives.items()
            }
            c_dist = dist_by_cid.get(rc.candidate_id, 0.0)
            cand_items.append(
                {
                    "rank": rc.rank,
                    "candidate_id": rc.candidate_id,
                    "distance_m": c_dist,
                    "predicted_travel_time_sec": rc.objectives[ObjectiveId.PREDICTED_TRAVEL_TIME].raw_value,
                    "traffic_exposure": rc.objectives[ObjectiveId.TRAFFIC_EXPOSURE].raw_value,
                    "operational_risk_score": rc.objectives[ObjectiveId.OPERATIONAL_RISK].raw_value or 0.0,
                    "demand_suitability": rc.objectives[ObjectiveId.PASSENGER_DEMAND_SUITABILITY].raw_value,
                    "vehicle_suitability": rc.objectives[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY].raw_value,
                    "weighted_score": rc.weighted_score,
                    "pareto_status": p_cand.status.value,
                    "pareto_explanation": p_cand.explanation,
                    "delta_distance_m": round(c_dist - base_dist, 2) if base_dist is not None else None,
                    "applied_weights": {k.value: v for k, v in rc.applied_weights.items()},
                    "excluded_objectives": {k.value: v for k, v in rc.excluded_objectives.items()},
                    "objectives": objs_dict,
                    "explanation": rc.explanation,
                }
            )

        return {
            "optimization_id": p_res.optimization_id,
            "timestamp_utc": p_res.timestamp_utc.isoformat(),
            "profile": p_res.profile.value,
            "forecast_horizon_minutes": p_res.forecast_horizon_minutes,
            "evaluation_mode": p_res.evaluation_mode,
            "production_evidence_backed": p_res.production_evidence_backed,
            "baseline_distance_m": base_dist,
            "baseline_predicted_travel_time_sec": (
                p_res.baseline.objectives[ObjectiveId.PREDICTED_TRAVEL_TIME].raw_value
                if p_res.baseline
                else None
            ),
            "baseline_operational_risk_score": (
                p_res.baseline.objectives[ObjectiveId.OPERATIONAL_RISK].raw_value
                if p_res.baseline
                else None
            ),
            "candidates": cand_items,
            "pareto_non_dominated_ids": p_res.pareto.non_dominated_ids,
            "pareto_dominated_ids": p_res.pareto.dominated_ids,
            "rejected_candidates": p_res.rejected_candidates,
            "missing_evidence": p_res.missing_evidence,
            "warnings": p_res.warnings,
            "geojson": base_res.get("geojson"),
        }

    def evaluate_scenario_sync(self, scenario_id: str) -> Dict[str, Any]:
        """Evaluate a persisted scenario across its selected pattern IDs."""
        assert self.scenario_manager is not None
        with self._scenario_lock:
            if scenario_id in self._active_scenarios:
                raise DuplicateScenarioExecutionError(f"Scenario '{scenario_id}' is already being evaluated.")
            self._active_scenarios.add(scenario_id)

        try:
            scn = self.scenario_manager.get_scenario(scenario_id)
            self.ensure_routing_engine_loaded()
            assert self.graph is not None and self.resolver is not None

            crit_dict = scn.get("ranking_criteria") or {}
            crit = RankingCriteria(
                detour_weight=float(crit_dict.get("detour_weight", 0.60)),
                diversity_weight=float(crit_dict.get("diversity_weight", 0.40)),
                max_detour_ratio=float(crit_dict.get("max_detour_ratio", 1.50)),
            )
            optimizer = ControlledNetworkOptimizer(
                graph=self.graph,
                turn_index=self.turn_index,
                diverse_config=DiversePathConfig(
                    target_candidate_count=3,
                    max_detour_ratio=crit.max_detour_ratio,
                    use_geodesic_astar=True,
                ),
                ranking_criteria=crit,
            )

            opt_results: List[RouteOptimizationResult] = []
            for pid in scn.get("selected_pattern_ids") or []:
                meta = self.pattern_meta.get(pid)
                if meta is None:
                    opt_results.append(
                        RouteOptimizationResult(
                            pattern_id=pid,
                            route_id="UNKNOWN",
                            route_short_name="UNKNOWN",
                            baseline_distance_m=0.0,
                            baseline_edge_count=0,
                            baseline_preserved=True,
                            status="INFEASIBLE",
                            failure_reason=f"Pattern '{pid}' not found in Task 3.6.6 population.",
                        )
                    )
                    continue
                sids = meta.get("ordered_stop_ids") or []
                if len(sids) < 2:
                    opt_results.append(
                        RouteOptimizationResult(
                            pattern_id=pid,
                            route_id=meta["route_id"],
                            route_short_name=meta.get("route_short_name") or "",
                            baseline_distance_m=0.0,
                            baseline_edge_count=0,
                            baseline_preserved=True,
                            status="INFEASIBLE",
                            failure_reason="Pattern has fewer than 2 stops.",
                        )
                    )
                    continue
                ep1 = self.resolver.resolve_stop(sids[0])
                ep2 = self.resolver.resolve_stop(sids[-1])
                if not ep1.routable or ep1.endpoint is None or not ep2.routable or ep2.endpoint is None:
                    opt_results.append(
                        RouteOptimizationResult(
                            pattern_id=pid,
                            route_id=meta["route_id"],
                            route_short_name=meta.get("route_short_name") or "",
                            baseline_distance_m=0.0,
                            baseline_edge_count=0,
                            baseline_preserved=True,
                            status="INFEASIBLE",
                            failure_reason="Origin or destination terminal stop is non-routable.",
                        )
                    )
                    continue
                opt_results.append(
                    optimizer.optimize_od_pair(
                        pid, meta["route_id"], meta.get("route_short_name") or "", ep1.endpoint, ep2.endpoint
                    )
                )

            evaluated = self.scenario_manager.evaluate_scenario(scenario_id, opt_results)
            return evaluated.to_dict()
        finally:
            with self._scenario_lock:
                self._active_scenarios.discard(scenario_id)

    def ensure_network_scenario_store(self) -> Any:
        """Initialize file-based network scenario store and recover persisted records."""
        if self.network_scenario_store is None:
            from routeranker.scenarios.storage import FileNetworkScenarioStore

            store = FileNetworkScenarioStore(self.eval_dir / "network_scenarios")
            scns, evals = store.load_all()
            if not self.network_scenarios:
                self.network_scenarios.update(scns)
            if not self.network_evaluations:
                self.network_evaluations.update(evals)
            self.network_scenario_store = store
        return self.network_scenario_store

    def get_network_baseline_routes(self) -> Dict[str, Any]:
        """Build or return cached immutable NetworkRouteSpec baseline map from pattern_meta."""
        if self.network_baseline_routes:
            return self.network_baseline_routes
        from routeranker.scenarios.models import NetworkRouteSpec

        built: Dict[str, NetworkRouteSpec] = {}
        for pid, meta in list(self.pattern_meta.items())[:250]:
            rid = str(meta.get("route_id") or pid)
            if rid in built:
                continue
            sids = [str(s) for s in (meta.get("ordered_stop_ids") or [])]
            if len(sids) < 2:
                continue
            built[rid] = NetworkRouteSpec(
                route_id=rid,
                pattern_id=pid,
                route_short_name=str(meta.get("route_short_name") or rid),
                ordered_stop_ids=sids,
                ordered_nodes=[0, 1],
                edges=[DirectedEdgeSpec(u=0, v=1, key=0, length_m=max(1.0, float(meta.get("distance_m") or 1000.0)))],
                distance_m=max(1.0, float(meta.get("distance_m") or 1000.0)),
                scheduled_trips_per_day=float(meta.get("trips_per_day") or 10.0),
                is_complete_topology=bool(meta.get("is_complete_route", True)),
                terminal_verified=True,
                restriction_compliant=True,
            )
        self.network_baseline_routes = built
        return built

    def submit_background_job(self, job_type: str, fn, *args, **kwargs) -> str:
        """Submit a long-running optimization/scenario job to the single-worker executor."""
        if self._shutting_down:
            raise RuntimeError("Service is shutting down; cannot accept new background jobs.")
        with self._jobs_lock:
            pending_cnt = sum(1 for j in self._jobs.values() if j["status"] in ("PENDING", "RUNNING"))
            if pending_cnt >= 50:
                raise RuntimeError("Background job queue limit reached (50 active/pending jobs).")
            # Bound retained job history to most recent 500 entries
            if len(self._jobs) >= 500:
                oldest_keys = list(self._jobs.keys())[:100]
                for k in oldest_keys:
                    if self._jobs[k]["status"] in ("COMPLETED", "FAILED"):
                        self._jobs.pop(k, None)
            job_id = f"JOB_{uuid.uuid4().hex[:10]}"
            self._jobs[job_id] = {
                "job_id": job_id,
                "job_type": job_type,
                "status": "PENDING",
                "created_at_utc": datetime.now(timezone.utc).isoformat(),
                "completed_at_utc": None,
                "result": None,
                "error": None,
            }

        def _runner() -> None:
            with self._jobs_lock:
                self._jobs[job_id]["status"] = "RUNNING"
            try:
                res = fn(*args, **kwargs)
                with self._jobs_lock:
                    self._jobs[job_id]["status"] = "COMPLETED"
                    self._jobs[job_id]["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
                    self._jobs[job_id]["result"] = res
            except Exception as exc:
                logger.exception("Background job %s (%s) failed", job_id, job_type)
                with self._jobs_lock:
                    self._jobs[job_id]["status"] = "FAILED"
                    self._jobs[job_id]["completed_at_utc"] = datetime.now(timezone.utc).isoformat()
                    self._jobs[job_id]["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"

        self._executor.submit(_runner)
        return job_id

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._jobs_lock:
            return dict(self._jobs[job_id]) if job_id in self._jobs else None


"""Physical road network construction module for RouteRanker.

Extracts, parses, and builds a directed spatial multigraph (networkx.MultiDiGraph)
from an OpenStreetMap PBF extract, enforcing directionality, computing geodesic lengths,
applying bus-access policies, and auditing turn restrictions.
"""

import gzip
import json
import logging
import math
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import networkx as nx
import osmium
import psutil

from routeranker.road_access import AccessRule, RoadAccessDecision, RoadAccessPolicy

logger = logging.getLogger(__name__)


def geodesic_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate the great-circle geodesic distance between two points in meters using Haversine formula."""
    r_earth_m = 6371008.8
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r_earth_m * c


def parse_directionality(tags: Dict[str, str], highway: str) -> Tuple[bool, bool]:
    """Parse OSM tags to determine one-way status and orientation.

    Returns:
        (is_oneway, is_reversed):
            - is_oneway: True if edge is directional (forward or reverse only); False if bidirectional.
            - is_reversed: True if permitted travel direction is opposite to digitized OSM node order.
    """
    oneway_val = tags.get("oneway", "").strip().lower()

    # Explicit oneway forward
    if oneway_val in ("yes", "1", "true"):
        return True, False

    # Explicit bidirectional
    if oneway_val in ("no", "0", "false"):
        return False, False

    # Explicit reverse oneway
    if oneway_val in ("-1", "reverse"):
        return True, True

    # Roundabouts and circular junctions default to oneway forward unless explicitly overridden
    junction_val = tags.get("junction", "").strip().lower()
    if junction_val in ("roundabout", "circular"):
        return True, False

    # Motorways and motorway ramps are dual-carriageway directional expressways by OSM standard
    if highway in ("motorway", "motorway_link"):
        return True, False

    # Default for standard public roads
    return False, False


@dataclass
class TurnRestriction:
    """Structured record for an OSM turn restriction relation."""

    relation_id: int
    restriction_type: str
    from_way_id: Optional[int] = None
    via_node_id: Optional[int] = None
    via_way_id: Optional[int] = None
    to_way_id: Optional[int] = None
    is_complete: bool = False
    is_supported: bool = False  # True if from/via_node/to structure is routing-enforceable
    tags: Dict[str, str] = field(default_factory=dict)


@dataclass
class RoadGraphSummary:
    """Comprehensive summary of the constructed physical road network."""

    pbf_source: str
    total_osm_ways_scanned: int
    retained_ways_count: int
    excluded_ways_count: int
    total_nodes: int
    total_directed_edges: int
    bus_accessible_edges: int
    restricted_access_edges: int
    oneway_edges: int
    bidirectional_edges: int
    parallel_edge_pairs: int
    total_road_length_km: float
    bus_accessible_length_km: float
    weakly_connected_components: int
    strongly_connected_components: int
    largest_scc_nodes: int
    largest_scc_edges: int
    largest_scc_node_pct: float
    highway_breakdown: Dict[str, int]
    bus_accessible_by_highway: Dict[str, int]
    exclusion_reasons: Dict[str, int]
    total_turn_restrictions: int
    turn_restrictions_by_type: Dict[str, int]
    enforceable_turn_restrictions: int
    complex_way_via_restrictions: int
    incomplete_turn_restrictions: int
    parsing_duration_sec: float
    peak_memory_mb: float


class RoadNetworkHandler(osmium.SimpleHandler):
    """Streaming pyosmium handler populating a NetworkX MultiDiGraph and restriction index."""

    def __init__(
        self,
        graph: nx.MultiDiGraph,
        policy: RoadAccessPolicy,
        bus_only: bool = False,
    ):
        super().__init__()
        self.graph = graph
        self.policy = policy
        self.bus_only = bus_only

        # Accounting counters
        self.ways_scanned = 0
        self.ways_retained = 0
        self.ways_excluded = 0
        self.edges_added = 0
        self.highway_counts: Dict[str, int] = {}
        self.bus_accessible_highway_counts: Dict[str, int] = {}
        self.exclusion_reasons: Dict[str, int] = {}
        self.audit_conflicts: List[Dict[str, Any]] = []

        # Turn restriction index
        self.turn_restrictions: List[TurnRestriction] = []

    def way(self, w: osmium.osm.Way) -> None:
        """Process an OSM way, evaluate accessibility, and extract edge segments."""
        self.ways_scanned += 1
        tags = dict(w.tags)
        hw = tags.get("highway")

        # Evaluate drivability and bus accessibility
        decision = self.policy.evaluate(tags)

        # Audit conflicting or irregular tags (capped to prevent memory growth)
        if decision.is_conflict and len(self.audit_conflicts) < 1000:
            self.audit_conflicts.append(
                {
                    "way_id": w.id,
                    "tags": tags,
                    "rule": decision.rule.value,
                    "reason": decision.reason,
                    "audit_notes": decision.audit_notes,
                }
            )

        # Determine whether to include this way in the graph
        include_way = decision.is_drivable
        if self.bus_only and not decision.bus_accessible:
            include_way = False

        if not include_way:
            self.ways_excluded += 1
            reason_key = decision.rule.value
            self.exclusion_reasons[reason_key] = self.exclusion_reasons.get(reason_key, 0) + 1
            return

        # Way is retained
        self.ways_retained += 1
        self.highway_counts[hw] = self.highway_counts.get(hw, 0) + 1
        if decision.bus_accessible:
            self.bus_accessible_highway_counts[hw] = self.bus_accessible_highway_counts.get(hw, 0) + 1

        # Extract node coordinates
        nodes: List[Tuple[int, float, float]] = []
        for n in w.nodes:
            try:
                nodes.append((n.ref, n.lat, n.lon))
            except (osmium.InvalidLocationError, KeyError):
                continue

        if len(nodes) < 2:
            return

        # Directionality analysis
        is_oneway, is_reversed = parse_directionality(tags, hw)
        sequence = list(reversed(nodes)) if is_reversed else nodes

        # Base attributes preserved on all edges from this way
        base_attrs: Dict[str, Any] = {
            "highway": hw,
            "osm_way_id": w.id,
            "oneway": is_oneway,
            "bus_accessible": decision.bus_accessible,
            "access_rule": decision.rule.value,
            "access_reason": decision.reason,
            "access": tags.get("access"),
            "vehicle": tags.get("vehicle"),
            "motor_vehicle": tags.get("motor_vehicle"),
            "bus": tags.get("bus"),
            "psv": tags.get("psv"),
            "service": tags.get("service"),
            "bridge": tags.get("bridge"),
            "tunnel": tags.get("tunnel"),
            "junction": tags.get("junction"),
            "maxspeed": tags.get("maxspeed"),
            "surface": tags.get("surface"),
            "name": tags.get("name"),
        }

        # Build consecutive node-to-node edge segments
        for i in range(len(sequence) - 1):
            u_id, u_lat, u_lon = sequence[i]
            v_id, v_lat, v_lon = sequence[i + 1]

            # Register nodes if not present
            if u_id not in self.graph:
                self.graph.add_node(u_id, lat=u_lat, lon=u_lon)
            if v_id not in self.graph:
                self.graph.add_node(v_id, lat=v_lat, lon=v_lon)

            # Compute geodesic length in meters
            dist_m = round(geodesic_distance_m(u_lat, u_lon, v_lat, v_lon), 2)

            # Add forward directed edge
            fwd_attrs = dict(base_attrs)
            fwd_attrs["length_m"] = dist_m
            self.graph.add_edge(u_id, v_id, **fwd_attrs)
            self.edges_added += 1

            # Add reverse edge if bidirectional
            if not is_oneway:
                rev_attrs = dict(base_attrs)
                rev_attrs["length_m"] = dist_m
                rev_attrs["oneway"] = False
                self.graph.add_edge(v_id, u_id, **rev_attrs)
                self.edges_added += 1

    def relation(self, r: osmium.osm.Relation) -> None:
        """Process an OSM relation to extract turn restriction attributes."""
        rel_type = r.tags.get("type")
        if rel_type != "restriction":
            return

        restr_kind = r.tags.get("restriction", "unknown")
        from_w: Optional[int] = None
        to_w: Optional[int] = None
        via_n: Optional[int] = None
        via_w: Optional[int] = None

        for m in r.members:
            if m.role == "from" and m.type == "w":
                from_w = m.ref
            elif m.role == "to" and m.type == "w":
                to_w = m.ref
            elif m.role == "via":
                if m.type == "n":
                    via_n = m.ref
                elif m.type == "w":
                    via_w = m.ref

        is_complete = from_w is not None and to_w is not None and (via_n is not None or via_w is not None)
        is_supported = from_w is not None and to_w is not None and via_n is not None

        restriction = TurnRestriction(
            relation_id=r.id,
            restriction_type=restr_kind,
            from_way_id=from_w,
            via_node_id=via_n,
            via_way_id=via_w,
            to_way_id=to_w,
            is_complete=is_complete,
            is_supported=is_supported,
            tags=dict(r.tags),
        )
        self.turn_restrictions.append(restriction)


class RoadGraphBuilder:
    """Builder class orchestrating the physical road network construction."""

    def __init__(
        self,
        policy: Optional[RoadAccessPolicy] = None,
        bus_only: bool = False,
    ):
        self.policy = policy or RoadAccessPolicy()
        self.bus_only = bus_only

    def build_from_pbf(
        self, pbf_path: Union[str, Path]
    ) -> Tuple[nx.MultiDiGraph, RoadGraphSummary, List[Dict[str, Any]], List[TurnRestriction]]:
        """Stream OSM PBF and construct the NetworkX MultiDiGraph."""
        pbf_path = Path(pbf_path)
        if not pbf_path.exists():
            raise FileNotFoundError(f"OSM PBF file not found: {pbf_path}")

        proc = psutil.Process(os.getpid())
        mem_start_mb = proc.memory_info().rss / (1024 * 1024)
        logger.info(f"Starting RoadGraph construction from {pbf_path} (Initial RSS: {mem_start_mb:.1f} MB)...")

        graph = nx.MultiDiGraph()
        graph.graph["name"] = "RouteRanker_Bengaluru_Physical_Road_Graph"
        graph.graph["crs"] = "EPSG:4326"
        graph.graph["pbf_source"] = str(pbf_path)
        graph.graph["bus_only"] = self.bus_only

        handler = RoadNetworkHandler(graph=graph, policy=self.policy, bus_only=self.bus_only)

        t0 = time.time()
        # Parse PBF with location caching enabled
        handler.apply_file(str(pbf_path), locations=True)
        parse_duration = time.time() - t0

        mem_end_mb = proc.memory_info().rss / (1024 * 1024)
        logger.info(
            f"Parsing finished in {parse_duration:.2f}s: {graph.number_of_nodes()} nodes, "
            f"{graph.number_of_edges()} edges (RSS: {mem_end_mb:.1f} MB)."
        )

        # Calculate graph topological and metric properties
        summary = self._compute_summary(graph, handler, str(pbf_path), parse_duration, mem_end_mb)

        return graph, summary, handler.audit_conflicts, handler.turn_restrictions

    def _compute_summary(
        self,
        graph: nx.MultiDiGraph,
        handler: RoadNetworkHandler,
        pbf_source: str,
        duration: float,
        peak_mem: float,
    ) -> RoadGraphSummary:
        """Compute structured metrics on the assembled road graph."""
        total_nodes = graph.number_of_nodes()
        total_edges = graph.number_of_edges()

        bus_accessible_edges = 0
        restricted_edges = 0
        oneway_count = 0
        bidirectional_count = 0
        total_len_m = 0.0
        bus_len_m = 0.0

        for u, v, k, d in graph.edges(keys=True, data=True):
            length = d.get("length_m", 0.0)
            total_len_m += length
            if d.get("bus_accessible"):
                bus_accessible_edges += 1
                bus_len_m += length
            else:
                restricted_edges += 1

            if d.get("oneway"):
                oneway_count += 1
            else:
                bidirectional_count += 1

        # Count parallel edges
        edge_keys_count = 0
        for u in graph.nodes():
            for v in graph[u]:
                if len(graph[u][v]) > 1:
                    edge_keys_count += len(graph[u][v]) - 1

        # Connected component analysis
        weak_components = nx.number_weakly_connected_components(graph)
        strong_components = nx.number_strongly_connected_components(graph)

        # Largest strongly connected component
        largest_scc_nodes = 0
        largest_scc_edges = 0
        largest_scc_pct = 0.0
        if total_nodes > 0:
            largest_scc = max(nx.strongly_connected_components(graph), key=len)
            largest_scc_nodes = len(largest_scc)
            largest_scc_pct = round((largest_scc_nodes / total_nodes) * 100.0, 2)
            subgraph = graph.subgraph(largest_scc)
            largest_scc_edges = subgraph.number_of_edges()

        # Turn restrictions metrics
        tr_by_type: Dict[str, int] = {}
        enforceable_tr = 0
        way_via_tr = 0
        incomplete_tr = 0

        for tr in handler.turn_restrictions:
            tr_by_type[tr.restriction_type] = tr_by_type.get(tr.restriction_type, 0) + 1
            if tr.is_supported:
                enforceable_tr += 1
            elif tr.via_way_id is not None:
                way_via_tr += 1
            if not tr.is_complete:
                incomplete_tr += 1

        return RoadGraphSummary(
            pbf_source=pbf_source,
            total_osm_ways_scanned=handler.ways_scanned,
            retained_ways_count=handler.ways_retained,
            excluded_ways_count=handler.ways_excluded,
            total_nodes=total_nodes,
            total_directed_edges=total_edges,
            bus_accessible_edges=bus_accessible_edges,
            restricted_access_edges=restricted_edges,
            oneway_edges=oneway_count,
            bidirectional_edges=bidirectional_count,
            parallel_edge_pairs=edge_keys_count,
            total_road_length_km=round(total_len_m / 1000.0, 2),
            bus_accessible_length_km=round(bus_len_m / 1000.0, 2),
            weakly_connected_components=weak_components,
            strongly_connected_components=strong_components,
            largest_scc_nodes=largest_scc_nodes,
            largest_scc_edges=largest_scc_edges,
            largest_scc_node_pct=largest_scc_pct,
            highway_breakdown=handler.highway_counts,
            bus_accessible_by_highway=handler.bus_accessible_highway_counts,
            exclusion_reasons=handler.exclusion_reasons,
            total_turn_restrictions=len(handler.turn_restrictions),
            turn_restrictions_by_type=tr_by_type,
            enforceable_turn_restrictions=enforceable_tr,
            complex_way_via_restrictions=way_via_tr,
            incomplete_turn_restrictions=incomplete_tr,
            parsing_duration_sec=round(duration, 2),
            peak_memory_mb=round(peak_mem, 2),
        )

    @staticmethod
    def stream_write_graphml_gz(graph: nx.MultiDiGraph, output_path: Union[str, Path]) -> None:
        """Write MultiDiGraph to a gzip-compressed GraphML file using streaming I/O.

        Does not build an in-memory XML DOM tree, ensuring O(1) memory overhead during serialization.
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        logger.info(f"Streaming MultiDiGraph ({graph.number_of_nodes()} nodes, {graph.number_of_edges()} edges) to {output_path}...")
        with gzip.open(output_path, "wt", encoding="utf-8") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n')
            f.write(
                '<graphml xmlns="http://graphml.graphdrawing.org/xmlns" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
                'xsi:schemaLocation="http://graphml.graphdrawing.org/xmlns '
                'http://graphml.graphdrawing.org/xmlns/1.0/graphml.xsd">\n'
            )
            # Keys declaration
            f.write('  <key id="d0" for="node" attr.name="lat" attr.type="double"/>\n')
            f.write('  <key id="d1" for="node" attr.name="lon" attr.type="double"/>\n')
            f.write('  <key id="d2" for="edge" attr.name="length_m" attr.type="double"/>\n')
            f.write('  <key id="d3" for="edge" attr.name="highway" attr.type="string"/>\n')
            f.write('  <key id="d4" for="edge" attr.name="osm_way_id" attr.type="long"/>\n')
            f.write('  <key id="d5" for="edge" attr.name="oneway" attr.type="boolean"/>\n')
            f.write('  <key id="d6" for="edge" attr.name="bus_accessible" attr.type="boolean"/>\n')
            f.write('  <key id="d7" for="edge" attr.name="name" attr.type="string"/>\n')
            f.write('  <key id="d8" for="edge" attr.name="access_rule" attr.type="string"/>\n')

            f.write('  <graph id="RoadNetwork" edgedefault="directed">\n')

            # Write nodes
            for n, d in graph.nodes(data=True):
                lat = d.get("lat", 0.0)
                lon = d.get("lon", 0.0)
                f.write(f'    <node id="{n}">\n')
                f.write(f'      <data key="d0">{lat}</data>\n')
                f.write(f'      <data key="d1">{lon}</data>\n')
                f.write('    </node>\n')

            # Write edges
            for u, v, k, d in graph.edges(keys=True, data=True):
                length = d.get("length_m", 0.0)
                hw = d.get("highway", "")
                wid = d.get("osm_way_id", 0)
                oneway_str = "true" if d.get("oneway") else "false"
                bus_str = "true" if d.get("bus_accessible") else "false"
                name = d.get("name") or ""
                rule = d.get("access_rule") or ""

                f.write(f'    <edge id="e_{u}_{v}_{k}" source="{u}" target="{v}">\n')
                f.write(f'      <data key="d2">{length}</data>\n')
                f.write(f'      <data key="d3">{hw}</data>\n')
                f.write(f'      <data key="d4">{wid}</data>\n')
                f.write(f'      <data key="d5">{oneway_str}</data>\n')
                f.write(f'      <data key="d6">{bus_str}</data>\n')
                if name:
                    # Escape basic XML chars in name
                    clean_name = name.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
                    f.write(f'      <data key="d7">{clean_name}</data>\n')
                if rule:
                    f.write(f'      <data key="d8">{rule}</data>\n')
                f.write('    </edge>\n')

            f.write('  </graph>\n')
            f.write('</graphml>\n')

        logger.info(f"Graph serialization complete: {output_path} ({output_path.stat().st_size / (1024*1024):.2f} MB)")


def run_road_graph_pipeline(
    pbf_path: Union[str, Path] = "dataset/processed/bengaluru_roads.osm.pbf",
    output_dir: Union[str, Path] = "outputs",
    serialize_graph: bool = False,
) -> Tuple[nx.MultiDiGraph, RoadGraphSummary]:
    """Execute the end-to-end Task 3.2 road graph construction and export summary artifacts."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    builder = RoadGraphBuilder()
    graph, summary, audit_conflicts, turn_restrictions = builder.build_from_pbf(pbf_path)

    # 1. Export outputs/road_graph_summary.json
    summary_path = output_dir / "road_graph_summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(asdict(summary), f, indent=2)
    logger.info(f"Saved road graph summary: {summary_path}")

    # 2. Export outputs/road_access_audit.json
    audit_path = output_dir / "road_access_audit.json"
    audit_data = {
        "pbf_source": str(pbf_path),
        "total_conflicts_recorded": len(audit_conflicts),
        "sample_conflicts": audit_conflicts[:100],
        "total_turn_restrictions": len(turn_restrictions),
        "sample_turn_restrictions": [asdict(tr) for tr in turn_restrictions[:100]],
    }
    with open(audit_path, "w", encoding="utf-8") as f:
        json.dump(audit_data, f, indent=2)
    logger.info(f"Saved road access audit: {audit_path}")

    # 3. Optional serialization
    if serialize_graph:
        graphml_path = output_dir / "bengaluru_road_graph.graphml.gz"
        builder.stream_write_graphml_gz(graph, graphml_path)

    return graph, summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    run_road_graph_pipeline()


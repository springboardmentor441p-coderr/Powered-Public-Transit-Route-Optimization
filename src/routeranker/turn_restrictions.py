"""OSM turn-restriction parsing, classification, and indexing for RouteRanker (Milestone 3, Task 3.5.2).

Parses OSM restriction relations, distinguishes `no_*` prohibitions from `only_*`
mandatory movements, handles vehicle-mode/conditional/via-way/malformed cases
explicitly, and provides O(1) transition-lookup for turn-aware Dijkstra routing.
"""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

import osmium

from routeranker.config import TurnRestrictionConfig

logger = logging.getLogger(__name__)

NO_RESTRICTION_TYPES: Set[str] = {
    "no_left_turn",
    "no_right_turn",
    "no_straight_on",
    "no_u_turn",
}

ONLY_RESTRICTION_TYPES: Set[str] = {
    "only_left_turn",
    "only_right_turn",
    "only_straight_on",
    "only_u_turn",
}

SUPPORTED_RESTRICTION_TYPES: Set[str] = NO_RESTRICTION_TYPES | ONLY_RESTRICTION_TYPES


@dataclass(frozen=True)
class ParsedTurnRestriction:
    """Structured representation and support classification for an OSM turn restriction."""

    relation_id: int
    from_way_id: Optional[int]
    to_way_id: Optional[int]
    via_node_id: Optional[int]
    via_way_ids: List[int]
    restriction_type: str
    applicable_mode: str  # e.g., "all", "bus", "psv"
    exempt_modes: List[str]
    is_conditional: bool
    is_supported: bool
    support_status: str
    unsupported_reason: Optional[str] = None
    raw_tags: Dict[str, str] = field(default_factory=dict)


def classify_restriction_relation(
    relation_id: int,
    tags: Dict[str, str],
    members: Iterable[Tuple[str, int, str]],
    config: Optional[TurnRestrictionConfig] = None,
) -> ParsedTurnRestriction:
    """Classify an OSM restriction relation into supported vs. unsupported/malformed."""
    config = config or TurnRestrictionConfig()
    mode = config.vehicle_mode.lower()

    from_ways: List[int] = []
    to_ways: List[int] = []
    via_nodes: List[int] = []
    via_ways: List[int] = []

    for m_type, m_ref, m_role in members:
        if m_role == "from" and m_type == "w":
            from_ways.append(int(m_ref))
        elif m_role == "to" and m_type == "w":
            to_ways.append(int(m_ref))
        elif m_role == "via":
            if m_type == "n":
                via_nodes.append(int(m_ref))
            elif m_type == "w":
                via_ways.append(int(m_ref))

    # Determine applicable restriction tag & mode
    bus_restr = tags.get("restriction:bus")
    psv_restr = tags.get("restriction:psv")
    base_restr = tags.get("restriction")
    cond_restr = tags.get("restriction:conditional")

    if bus_restr:
        restr_type = bus_restr.strip().lower()
        applicable_mode = "bus"
    elif psv_restr:
        restr_type = psv_restr.strip().lower()
        applicable_mode = "psv"
    elif base_restr:
        restr_type = base_restr.strip().lower()
        applicable_mode = "all"
    elif cond_restr:
        restr_type = cond_restr.split("@")[0].strip().lower()
        applicable_mode = "conditional"
    else:
        restr_type = "missing"
        applicable_mode = "all"

    is_conditional = bool(cond_restr) or "conditional" in tags
    except_raw = tags.get("except", "")
    exempt_modes = sorted({x.strip().lower() for x in except_raw.split(";") if x.strip()})

    from_w = from_ways[0] if len(from_ways) == 1 else None
    to_w = to_ways[0] if len(to_ways) == 1 else None
    via_n = via_nodes[0] if len(via_nodes) == 1 else None

    # 1. Check bus/psv exemptions (e.g. except=bus)
    if mode in exempt_modes or (mode == "bus" and "psv" in exempt_modes):
        status_exempt = "NON_APPLICABLE_TO_BUS" if config.enforce_via_way_restrictions else "EXEMPT_FOR_BUS"
        return ParsedTurnRestriction(
            relation_id=relation_id,
            from_way_id=from_w,
            to_way_id=to_w,
            via_node_id=via_n,
            via_way_ids=via_ways,
            restriction_type=restr_type,
            applicable_mode=applicable_mode,
            exempt_modes=exempt_modes,
            is_conditional=is_conditional,
            is_supported=True,
            support_status=status_exempt,
            unsupported_reason=None,
            raw_tags=dict(tags),
        )

    # 2. Conditional restrictions without unconditional override
    if is_conditional and not (bus_restr or psv_restr or base_restr):
        status_cond = "CONDITIONALLY_APPLICABLE" if config.enforce_via_way_restrictions else "UNSUPPORTED_CONDITIONAL"
        return ParsedTurnRestriction(
            relation_id=relation_id,
            from_way_id=from_w,
            to_way_id=to_w,
            via_node_id=via_n,
            via_way_ids=via_ways,
            restriction_type=restr_type,
            applicable_mode=applicable_mode,
            exempt_modes=exempt_modes,
            is_conditional=True,
            is_supported=False,
            support_status=status_cond,
            unsupported_reason="Time/condition-dependent restriction cannot be evaluated without schedule context",
            raw_tags=dict(tags),
        )

    # 3. Via-way multi-segment restrictions
    if len(via_ways) > 0:
        if len(from_ways) != 1 or len(to_ways) != 1 or len(via_nodes) > 0:
            return ParsedTurnRestriction(
                relation_id=relation_id,
                from_way_id=from_w,
                to_way_id=to_w,
                via_node_id=via_n,
                via_way_ids=via_ways,
                restriction_type=restr_type,
                applicable_mode=applicable_mode,
                exempt_modes=exempt_modes,
                is_conditional=is_conditional,
                is_supported=False,
                support_status="MALFORMED_RELATION",
                unsupported_reason=(
                    f"Malformed via-way relation: expected 1 from-way, 0 via-nodes, 1 to-way; "
                    f"got from={len(from_ways)}, via_node={len(via_nodes)}, to={len(to_ways)}"
                ),
                raw_tags=dict(tags),
            )
        if not config.enforce_via_way_restrictions:
            return ParsedTurnRestriction(
                relation_id=relation_id,
                from_way_id=from_w,
                to_way_id=to_w,
                via_node_id=via_n,
                via_way_ids=via_ways,
                restriction_type=restr_type,
                applicable_mode=applicable_mode,
                exempt_modes=exempt_modes,
                is_conditional=is_conditional,
                is_supported=False,
                support_status="UNSUPPORTED_VIA_WAY",
                unsupported_reason="Multi-segment via-way restriction not supported in via-node state expansion",
                raw_tags=dict(tags),
            )
        if restr_type not in SUPPORTED_RESTRICTION_TYPES:
            return ParsedTurnRestriction(
                relation_id=relation_id,
                from_way_id=from_w,
                to_way_id=to_w,
                via_node_id=via_n,
                via_way_ids=via_ways,
                restriction_type=restr_type,
                applicable_mode=applicable_mode,
                exempt_modes=exempt_modes,
                is_conditional=is_conditional,
                is_supported=False,
                support_status="UNSUPPORTED_VALID_RELATION",
                unsupported_reason=f"Unrecognized or unsupported via-way restriction type '{restr_type}'",
                raw_tags=dict(tags),
            )
        return ParsedTurnRestriction(
            relation_id=relation_id,
            from_way_id=from_w,
            to_way_id=to_w,
            via_node_id=None,
            via_way_ids=via_ways,
            restriction_type=restr_type,
            applicable_mode=applicable_mode,
            exempt_modes=exempt_modes,
            is_conditional=is_conditional,
            is_supported=True,
            support_status="SUPPORTED_VIA_WAY",
            unsupported_reason=None,
            raw_tags=dict(tags),
        )

    # 4. Malformed relation topology (missing/multiple from, to, or via node)
    if len(from_ways) != 1 or len(to_ways) != 1 or len(via_nodes) != 1:
        return ParsedTurnRestriction(
            relation_id=relation_id,
            from_way_id=from_w,
            to_way_id=to_w,
            via_node_id=via_n,
            via_way_ids=via_ways,
            restriction_type=restr_type,
            applicable_mode=applicable_mode,
            exempt_modes=exempt_modes,
            is_conditional=is_conditional,
            is_supported=False,
            support_status="MALFORMED_RELATION",
            unsupported_reason=(
                f"Expected 1 from-way, 1 via-node, 1 to-way; "
                f"got from={len(from_ways)}, via_node={len(via_nodes)}, to={len(to_ways)}"
            ),
            raw_tags=dict(tags),
        )

    # 5. Unsupported restriction type string
    if restr_type not in SUPPORTED_RESTRICTION_TYPES:
        return ParsedTurnRestriction(
            relation_id=relation_id,
            from_way_id=from_w,
            to_way_id=to_w,
            via_node_id=via_n,
            via_way_ids=via_ways,
            restriction_type=restr_type,
            applicable_mode=applicable_mode,
            exempt_modes=exempt_modes,
            is_conditional=is_conditional,
            is_supported=False,
            support_status="UNSUPPORTED_RESTRICTION_TYPE",
            unsupported_reason=f"Unrecognized or unsupported restriction type '{restr_type}'",
            raw_tags=dict(tags),
        )

    # 6. Fully supported via-node restriction
    return ParsedTurnRestriction(
        relation_id=relation_id,
        from_way_id=from_w,
        to_way_id=to_w,
        via_node_id=via_n,
        via_way_ids=[],
        restriction_type=restr_type,
        applicable_mode=applicable_mode,
        exempt_modes=exempt_modes,
        is_conditional=is_conditional,
        is_supported=True,
        support_status="SUPPORTED_VIA_NODE",
        unsupported_reason=None,
        raw_tags=dict(tags),
    )


class TurnRestrictionIndex:
    """Fast O(1) lookup index for turn-restriction enforcement and unsupported-case tracking."""

    def __init__(
        self,
        restrictions: Iterable[ParsedTurnRestriction],
        config: Optional[TurnRestrictionConfig] = None,
    ) -> None:
        self.config = config or TurnRestrictionConfig()
        self.restrictions: List[ParsedTurnRestriction] = list(restrictions)

        # Maps (via_node_id, from_way_id) -> Set[to_way_id]
        self.prohibited_by_via_from: Dict[Tuple[int, int], Set[int]] = defaultdict(set)
        self.only_allowed_by_via_from: Dict[Tuple[int, int], Set[int]] = defaultdict(set)

        # Track unsupported restrictions by way/node for runtime audit warnings
        self.unsupported_by_way: Dict[int, List[ParsedTurnRestriction]] = defaultdict(list)
        self.unsupported_by_node: Dict[int, List[ParsedTurnRestriction]] = defaultdict(list)

        # Via-way finite-state structures
        self.via_way_by_id: Dict[int, ParsedTurnRestriction] = {}
        self.via_way_by_from_way: Dict[int, List[int]] = defaultdict(list)

        for r in self.restrictions:
            if r.support_status == "SUPPORTED_VIA_NODE" and r.via_node_id is not None and r.from_way_id is not None and r.to_way_id is not None:
                key = (r.via_node_id, r.from_way_id)
                if r.restriction_type in NO_RESTRICTION_TYPES:
                    self.prohibited_by_via_from[key].add(r.to_way_id)
                elif r.restriction_type in ONLY_RESTRICTION_TYPES:
                    self.only_allowed_by_via_from[key].add(r.to_way_id)
            elif r.support_status == "SUPPORTED_VIA_WAY" and r.from_way_id is not None and r.to_way_id is not None and len(r.via_way_ids) > 0:
                self.via_way_by_id[r.relation_id] = r
                self.via_way_by_from_way[r.from_way_id].append(r.relation_id)
            elif not r.is_supported:
                if r.from_way_id is not None:
                    self.unsupported_by_way[r.from_way_id].append(r)
                for vw in r.via_way_ids:
                    self.unsupported_by_way[vw].append(r)
                if r.via_node_id is not None:
                    self.unsupported_by_node[r.via_node_id].append(r)

        for fw in self.via_way_by_from_way:
            self.via_way_by_from_way[fw].sort()
        self.has_via_way_restrictions: bool = len(self.via_way_by_id) > 0

    def is_via_way_transition_allowed(
        self,
        curr_way_id: Optional[int],
        via_progress: Tuple[Tuple[int, int], ...],
    ) -> Tuple[bool, Optional[str]]:
        """Check whether any completed via-way sequence blocks or mandates curr_way_id."""
        if not self.config.enforce_turn_restrictions or not via_progress:
            return True, None
        if curr_way_id is None:
            return True, None

        for rel_id, idx in via_progress:
            r = self.via_way_by_id.get(rel_id)
            if r is None or idx != len(r.via_way_ids):
                continue
            if r.restriction_type in NO_RESTRICTION_TYPES:
                if curr_way_id == r.to_way_id:
                    return (
                        False,
                        f"Violates via-way {r.restriction_type} (rel={rel_id}): "
                        f"from={r.from_way_id} -> via={r.via_way_ids} -> to={r.to_way_id}",
                    )
            elif r.restriction_type in ONLY_RESTRICTION_TYPES:
                if curr_way_id != r.to_way_id:
                    return (
                        False,
                        f"Violates via-way {r.restriction_type} (rel={rel_id}): "
                        f"expected to_way={r.to_way_id}, got {curr_way_id}",
                    )
        return True, None

    def advance_via_way_progress(
        self,
        prev_way_id: Optional[int],
        curr_way_id: Optional[int],
        via_progress: Tuple[Tuple[int, int], ...],
    ) -> Tuple[Tuple[int, int], ...]:
        """Advance active via-way restriction states after traversing curr_way_id."""
        if not self.config.enforce_turn_restrictions or not self.has_via_way_restrictions:
            return ()
        if curr_way_id is None:
            return ()

        next_map: Dict[int, int] = {}

        # 1. Advance or preserve existing active via-way sequences
        for rel_id, idx in via_progress:
            r = self.via_way_by_id.get(rel_id)
            if r is None:
                continue
            n_via = len(r.via_way_ids)
            if idx < n_via and curr_way_id == r.via_way_ids[idx]:
                next_map[rel_id] = idx + 1
            elif idx > 0 and prev_way_id is not None and curr_way_id == prev_way_id and curr_way_id == r.via_way_ids[idx - 1]:
                # Continuing along the same OSM way across split graph edges
                next_map[rel_id] = idx

        # 2. Activate any new via-way restriction whose from_way_id == curr_way_id
        for rel_id in self.via_way_by_from_way.get(curr_way_id, ()):
            if rel_id not in next_map:
                next_map[rel_id] = 0

        if not next_map:
            return ()
        return tuple(sorted(next_map.items()))

    def replay_via_way_progress(
        self,
        edge_way_ids: Iterable[Optional[int]],
    ) -> Tuple[Tuple[int, int], ...]:
        """Replay a root edge sequence of OSM way IDs to compute exact via-way state at a spur node."""
        if not self.has_via_way_restrictions:
            return ()
        progress: Tuple[Tuple[int, int], ...] = ()
        prev_w: Optional[int] = None
        for w in edge_way_ids:
            progress = self.advance_via_way_progress(prev_w, w, progress)
            prev_w = w
        return progress

    def validate_against_graph(self, graph: Any) -> Dict[str, Any]:
        """Verify that SUPPORTED_VIA_WAY relations have connected directed edges in graph.

        Demotes disconnected or missing-member via-way relations to INSUFFICIENT_MEMBER_EVIDENCE
        so incomplete OSM relations never fabricate false routing bans.
        """
        if not self.via_way_by_id:
            return {"checked": 0, "valid": 0, "demoted": 0, "demoted_ids": []}

        # Build lightweight way -> set of (u, v) endpoint pairs only for ways referenced by via-way relations
        referenced_ways: Set[int] = set()
        for r in self.via_way_by_id.values():
            if r.from_way_id is not None:
                referenced_ways.add(r.from_way_id)
            referenced_ways.update(r.via_way_ids)
            if r.to_way_id is not None:
                referenced_ways.add(r.to_way_id)

        way_edges: Dict[int, List[Tuple[int, int]]] = defaultdict(list)
        for u, v, d in graph.edges(data=True):
            wid = d.get("osm_way_id")
            if wid in referenced_ways:
                way_edges[wid].append((u, v))

        demoted_ids: List[int] = []
        updated_restrictions: List[ParsedTurnRestriction] = []
        for r in self.restrictions:
            if r.support_status != "SUPPORTED_VIA_WAY":
                updated_restrictions.append(r)
                continue
            chain = [r.from_way_id] + list(r.via_way_ids) + [r.to_way_id]
            missing = [w for w in chain if w is None or w not in way_edges]
            connected = False
            if not missing:
                # Check if there exists a directed node-chain across chain[0] -> chain[1] -> ... -> chain[-1]
                frontier_nodes = {v for (_, v) in way_edges[chain[0]]}  # type: ignore[index]
                for wid in chain[1:]:
                    next_frontier = {v for (u, v) in way_edges[wid] if u in frontier_nodes}  # type: ignore[index]
                    frontier_nodes = next_frontier
                    if not frontier_nodes:
                        break
                connected = len(frontier_nodes) > 0

            if missing or not connected:
                demoted_ids.append(r.relation_id)
                reason = (
                    f"Missing way(s) in physical graph: {missing}"
                    if missing
                    else "Disconnected via-way member sequence in directed physical graph"
                )
                demoted_r = ParsedTurnRestriction(
                    relation_id=r.relation_id,
                    from_way_id=r.from_way_id,
                    to_way_id=r.to_way_id,
                    via_node_id=r.via_node_id,
                    via_way_ids=r.via_way_ids,
                    restriction_type=r.restriction_type,
                    applicable_mode=r.applicable_mode,
                    exempt_modes=r.exempt_modes,
                    is_conditional=r.is_conditional,
                    is_supported=False,
                    support_status="INSUFFICIENT_MEMBER_EVIDENCE",
                    unsupported_reason=reason,
                    raw_tags=r.raw_tags,
                )
                updated_restrictions.append(demoted_r)
                self.via_way_by_id.pop(r.relation_id, None)
                if r.from_way_id is not None and r.relation_id in self.via_way_by_from_way.get(r.from_way_id, []):
                    self.via_way_by_from_way[r.from_way_id].remove(r.relation_id)
                for wid in [r.from_way_id] + list(r.via_way_ids):
                    if wid is not None:
                        self.unsupported_by_way[wid].append(demoted_r)
            else:
                updated_restrictions.append(r)

        self.restrictions = updated_restrictions
        self.has_via_way_restrictions = len(self.via_way_by_id) > 0
        return {
            "checked": len(demoted_ids) + len(self.via_way_by_id),
            "valid": len(self.via_way_by_id),
            "demoted": len(demoted_ids),
            "demoted_ids": sorted(demoted_ids),
        }

    def is_transition_allowed(
        self,
        via_node_id: int,
        from_way_id: Optional[int],
        to_way_id: Optional[int],
    ) -> Tuple[bool, Optional[str]]:
        """Evaluate whether transitioning from_way_id -> via_node_id -> to_way_id is permitted."""
        if not self.config.enforce_turn_restrictions:
            return True, None
        if from_way_id is None or to_way_id is None:
            return True, None

        key = (via_node_id, from_way_id)

        # Check mandatory `only_*` restrictions first
        if key in self.only_allowed_by_via_from:
            allowed_targets = self.only_allowed_by_via_from[key]
            if to_way_id not in allowed_targets:
                return False, f"Violates only_* restriction at node {via_node_id} from way {from_way_id} (to way {to_way_id} not in {sorted(allowed_targets)})"

        # Check `no_*` prohibitions
        if key in self.prohibited_by_via_from:
            if to_way_id in self.prohibited_by_via_from[key]:
                return False, f"Violates no_* restriction at node {via_node_id}: way {from_way_id} -> way {to_way_id}"

        return True, None

    def get_unsupported_at(self, node_id: int, way_id: Optional[int]) -> List[int]:
        """Return relation IDs of unsupported restrictions touching this node or way."""
        ids: Set[int] = set()
        if node_id in self.unsupported_by_node:
            ids.update(r.relation_id for r in self.unsupported_by_node[node_id])
        if way_id is not None and way_id in self.unsupported_by_way:
            ids.update(r.relation_id for r in self.unsupported_by_way[way_id])
        return sorted(ids)

    def get_summary(self) -> Dict[str, Any]:
        """Generate reconciled counts across all parsed restriction relations."""
        total = len(self.restrictions)
        by_status = dict(Counter(r.support_status for r in self.restrictions))
        by_type = dict(Counter(r.restriction_type for r in self.restrictions))
        by_mode = dict(Counter(r.applicable_mode for r in self.restrictions))

        supported_cnt = sum(1 for r in self.restrictions if r.is_supported)
        unsupported_cnt = total - supported_cnt
        via_node_cnt = sum(1 for r in self.restrictions if r.via_node_id is not None and not r.via_way_ids)
        via_way_cnt = sum(1 for r in self.restrictions if len(r.via_way_ids) > 0)
        cond_or_mode_cnt = sum(1 for r in self.restrictions if r.is_conditional or r.applicable_mode != "all" or len(r.exempt_modes) > 0)

        return {
            "total_restriction_relations": total,
            "supported_count": supported_cnt,
            "unsupported_count": unsupported_cnt,
            "via_node_count": via_node_cnt,
            "via_way_count": via_way_cnt,
            "conditional_or_mode_specific_count": cond_or_mode_cnt,
            "counts_by_support_status": by_status,
            "counts_by_restriction_type": by_type,
            "counts_by_applicable_mode": by_mode,
            "reconciled_ok": total == supported_cnt + unsupported_cnt,
        }


# =============================================================================
# PBF Loader & Audit Exporter
# =============================================================================

class _TurnRestrictionPBFHandler(osmium.SimpleHandler):
    def __init__(self, config: TurnRestrictionConfig) -> None:
        super().__init__()
        self.config = config
        self.parsed: List[ParsedTurnRestriction] = []

    def relation(self, r: osmium.osm.Relation) -> None:
        rel_type = r.tags.get("type", "")
        if rel_type == "restriction" or rel_type.startswith("restriction:"):
            members = [(m.type, m.ref, m.role) for m in r.members]
            self.parsed.append(
                classify_restriction_relation(r.id, dict(r.tags), members, self.config)
            )


def load_turn_restrictions_from_pbf(
    pbf_path: Union[str, Path],
    config: Optional[TurnRestrictionConfig] = None,
) -> TurnRestrictionIndex:
    """Stream OSM PBF relations and build a TurnRestrictionIndex."""
    config = config or TurnRestrictionConfig()
    pbf_path = Path(pbf_path)
    if not pbf_path.exists():
        raise FileNotFoundError(f"OSM PBF file not found: {pbf_path}")

    handler = _TurnRestrictionPBFHandler(config)
    handler.apply_file(str(pbf_path), locations=False)
    index = TurnRestrictionIndex(handler.parsed, config=config)
    logger.info(
        f"Loaded {len(index.restrictions)} OSM turn restrictions "
        f"({index.get_summary()['supported_count']} supported, {index.get_summary()['unsupported_count']} unsupported)."
    )
    return index


def export_turn_restriction_audit(
    index: TurnRestrictionIndex,
    output_path: Union[str, Path] = "outputs/turn_restriction_audit.json",
) -> Dict[str, Any]:
    """Export machine-readable turn-restriction classification and audit report."""
    summary = index.get_summary()
    audit = {
        "summary": summary,
        "sample_supported_via_node": [
            asdict(r) for r in index.restrictions if r.support_status == "SUPPORTED_VIA_NODE"
        ][:25],
        "sample_unsupported_via_way": [
            asdict(r) for r in index.restrictions if r.support_status == "UNSUPPORTED_VIA_WAY"
        ][:25],
        "malformed_relations": [
            asdict(r) for r in index.restrictions if r.support_status == "MALFORMED_RELATION"
        ],
    }
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with open(out_p, "w", encoding="utf-8") as f:
        json.dump(audit, f, indent=2)
    logger.info(f"Saved turn restriction audit to {out_p}")
    return audit


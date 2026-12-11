/**
 * Centralized presentation-layer mapping for backend identifiers, metric keys,
 * baseline references, and status enums. Preserves all backend API contracts
 * while presenting transit-planner-friendly labels and formatted values.
 */

const METRIC_LABELS: Record<string, string> = {
  // Corridor pattern scenario metrics
  patterns_evaluated: "Routes Evaluated",
  patterns_with_diverse_alternatives: "Routes with Alternative Paths",
  mean_best_alternative_detour_ratio: "Average Detour Ratio",
  mean_corridor_overlap_with_baseline: "Average Route Overlap",
  mean_best_alternative_distance_delta_m: "Average Additional Distance (m)",
  baseline_network_mutated: "Baseline Network",

  // Network-level scenario metrics
  unique_stops_served: "Unique Stops Served",
  stop_coverage_ratio: "Stop Coverage Ratio",
  route_coverage_count: "Routes Covered",
  unserved_stops_count: "Unserved Stops",
  newly_served_stops: "Newly Served Stops",
  lost_stop_coverage: "Lost Stop Coverage",
  weakly_connected_components: "Weakly Connected Components",
  strongly_connected_components: "Strongly Connected Components",
  largest_component_ratio: "Largest Connected Component Share",
  reachability_pairs_ratio: "Stop-Pair Reachability",
  disconnected_route_segments_count: "Disconnected Route Segments",
  route_count: "Active Routes",
  pattern_count: "Route Patterns",
  scheduled_trips: "Scheduled Trips",
  scheduled_vkt_km: "Scheduled Vehicle-km",
  average_route_length_km: "Average Route Length (km)",
  median_route_length_km: "Median Route Length (km)",
  mean_route_overlap_ratio: "Average Route Overlap",
  corridor_redundancy_ratio: "Corridor Redundancy Ratio",
  incomplete_route_patterns: "Incomplete Route Patterns",
  road_access_uncertainty_ratio: "Road Access Uncertainty",
  terminal_access_issues: "Terminal Access Issues",
  turn_restriction_compliant_ratio: "Turn-Restriction Compliance",
  route_geometry_quality_ratio: "Route Geometry Quality",

  // Predictive optimization objectives
  predicted_travel_time: "Predicted Travel Time",
  travel_time: "Predicted Travel Time",
  route_distance: "Route Distance",
  distance: "Route Distance",
  traffic_exposure: "Traffic Exposure",
  operational_risk: "Operational Risk",
  passenger_demand: "Passenger Demand",
  vehicle_availability: "Vehicle Availability",
};

const BASELINE_LABELS: Record<string, string> = {
  Task_3_6_6_Restriction_Aware_Revalidation: "Current Network",
  Task_3_6_6_Baseline: "Current Network Baseline",
};

const EVIDENCE_QUALITY_LABELS: Record<string, string> = {
  SCHEDULE_AND_TOPOLOGY_DERIVED: "Schedule & Topology Derived",
  STATIC_EVALUATION: "Schedule & Topology Baseline",
  PREDICTIVE_EVIDENCE_BACKED: "Predictive Evidence Active",
  DEGRADED_FALLBACK: "Limited Evidence Mode",
};

function humanizeSnakeCase(raw: string): string {
  return raw
    .replaceAll("_", " ")
    .trim()
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function formatMetricLabel(key: string): string {
  if (METRIC_LABELS[key]) return METRIC_LABELS[key];
  return humanizeSnakeCase(key);
}

export function formatMetricValue(key: string, value: unknown): string {
  if (value === null || value === undefined) return "Unavailable";

  if (key === "baseline_network_mutated" && typeof value === "boolean") {
    return value ? "Modified" : "Preserved (Unchanged)";
  }
  if (typeof value === "boolean") {
    return value ? "Yes" : "No";
  }
  if (Array.isArray(value)) {
    return `${value.length.toLocaleString()} stops`;
  }
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return "Unavailable";
    const formatted = Number.isInteger(value)
      ? value.toLocaleString()
      : value.toLocaleString(undefined, { maximumFractionDigits: 4 });
    if (key.endsWith("_delta_m") || key.endsWith("_distance_m")) {
      const sign = value > 0 && key.includes("delta") ? "+" : "";
      return `${sign}${formatted} m`;
    }
    if (key.endsWith("_km")) {
      return `${formatted} km`;
    }
    if (key.includes("detour_ratio")) {
      return `${formatted}x`;
    }
    return formatted;
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  return String(value);
}

export function formatDeltaValue(delta: number | null | undefined): string {
  if (delta === null || delta === undefined || !Number.isFinite(delta)) {
    return "Unavailable";
  }
  const formatted = Number.isInteger(delta)
    ? delta.toLocaleString()
    : delta.toLocaleString(undefined, { maximumFractionDigits: 4 });
  return delta > 0 ? `+${formatted}` : formatted;
}

export function formatBaselineReference(raw?: string | null): string {
  if (!raw) return "Current Network";
  if (BASELINE_LABELS[raw]) return BASELINE_LABELS[raw];
  if (/^task[_\s]+\d/i.test(raw)) {
    return "Current Network";
  }
  return humanizeSnakeCase(raw);
}

export function formatEvidenceQuality(raw?: string | null): string {
  if (!raw) return "Schedule & Topology Derived";
  if (EVIDENCE_QUALITY_LABELS[raw]) return EVIDENCE_QUALITY_LABELS[raw];
  return humanizeSnakeCase(raw.toLowerCase());
}

export function sanitizePlannerText(text?: string | null): string {
  if (!text) return "";
  return text
    .replace(/Task[_\s]+\d+(?:[._]\d+)*(?:[_\s]+Restriction[_\s]+Aware[_\s]+Revalidation|[_\s]+Baseline|[_\s]+population)?/gi, "active route network")
    .replace(/Milestone\s+\d+(?:\.\d+)*/gi, "Platform Analysis")
    .replace(/Phase\s+\d+(?:\.\d+)*/gi, "Analysis Stage");
}


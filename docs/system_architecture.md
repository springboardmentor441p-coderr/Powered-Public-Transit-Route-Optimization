# RouteRanker — System Architecture

![RouteRanker System Architecture](architecture/routeranker_system_architecture.png)

> Vector diagram: [routeranker_system_architecture.svg](architecture/routeranker_system_architecture.svg)

---

## 1. High-Level Overview

RouteRanker is organized into four cohesive layers:

1. **Data Ingestion & Spatial Indexing (`src/routeranker/`)**: Parses BMTC GTFS feeds (`routes`, `trips`, `stops`, `stop_times`, `shapes`, `calendar`), filters to a 50 km Bengaluru urban bounding radius, and constructs a directed physical road network (`networkx.MultiDiGraph`) from OpenStreetMap PBF extracts using `pyosmium`.
2. **Graph Routing, Restrictions & Optimization (`src/routeranker/`)**:
   - **Road Access & Snapping (`road_access.py`, `stop_snapper.py`, `terminal_access.py`)**: Enforces one-way and bus-accessibility rules (`2,619,851` bus-accessible directed edges out of `3,152,206` total edges) and snaps transit stops to routable endpoints with explicit terminal ingress/egress validation.
   - **Turn-Restriction Engine (`turn_restrictions.py`, `road_router.py`)**: Enforces `415` active graph-validated OSM turn restrictions (`229` via-node, `186` via-way) using edge-aware routing state.
   - **Corridor Diversity (`k_shortest_paths.py`, `diverse_path_generator.py`, `candidate_filter.py`)**: Generates Yen's K-shortest paths and filters alternatives using Jaccard corridor overlap and detour ratio limits while preserving exact `(u, v, key)` directed edge sequences.
   - **Predictive Multi-Objective Optimization (`optimization/`)**: Evaluates candidate routes over segment-level evidence, normalizes heterogeneous objectives (`predicted_travel_time`, `route_distance`, `traffic_exposure`, `operational_risk`, `passenger_demand`, `vehicle_availability`), computes Pareto dominance (`NON_DOMINATED`, `DOMINATED`, `INCOMPARABLE`), and supports six optimization profiles (`BALANCED`, `FASTEST`, `SHORTEST`, `LOW_RISK`, `TRAFFIC_RESILIENT`, `DEMAND_AWARE`).
   - **Network-Level Scenario Engine (`scenarios/`)**: Applies transactional `ADD_ROUTE`, `REMOVE_ROUTE`, `REPLACE_ROUTE`, and `MODIFY_ROUTE` operations against an immutable baseline protected by SHA-256 fingerprinting, computes schedule-derived and topology-derived deltas, and persists scenarios atomically (`FileNetworkScenarioStore`).
3. **Predictive Intelligence Subsystems (`src/routeranker/{ingestion,traffic,demand,vehicles,features,models}/`)**:
   - Provider-agnostic adapters (`TrafficProviderAdapter`, `AVLProviderAdapter`, `WeatherProviderAdapter`, `RidershipImportAdapter`) with strict provenance (`LIVE`, `HISTORICAL`, `FORECAST`, `SIMULATED_NOT_LIVE`, `UNAVAILABLE`).
   - Chronological feature engineering (`Asia/Kolkata` calendar features) and baseline ML pipelines (`TravelTimePredictor`, `TrafficForecastService`, `DemandForecastService`, `ArrivalTimePredictor`) that return `INSUFFICIENT_TRAINING_DATA` or `DISABLED` when external feeds or historical archives are absent.
4. **API & Interactive Web Platform (`src/routeranker/api/`, `frontend/`)**:
   - **FastAPI (`1.0.0`)**: Exposes `/api/v1/*` REST/GeoJSON endpoints with lazy road-graph loading (`ROUTERANKER_LAZY_GRAPH=1`), bounded async optimization job execution, path-traversal protection, and sanitized error responses.
   - **Next.js (`16.4.6`) + MapLibre GL JS (`6.20.0`)**: Separates the public product website (`/`) from the 9-module internal planner workspace (`/app/*`) with centralized display-layer mapping (`frontend/src/lib/displayMapping.ts`).

---

## 2. Key Architectural Invariants

- **Data Provenance:** `SIMULATED_NOT_LIVE` records are never promoted to `LIVE`; missing observations remain `None` rather than `0.0`; schedule-derived metrics (`scheduled_trips`, `scheduled_vkt_km`) are explicitly distinguished from observed operations.
- **Edge Identity Preservation:** Candidate routes preserve exact `(u, v, key)` MultiDiGraph edge tuples from path generation through API serialization and predictive evaluation.
- **Baseline Immutability:** Network scenario operations operate on isolated copies and validate SHA-256 baseline fingerprints before evaluation.
- **External Data Boundary:** When commercial traffic API keys (`TOMTOM_API_KEY`), BMTC GTFS-RT/AVL feeds, or historical AFCS/APC ridership datasets are not configured, predictive modules remain disabled/unavailable without outbound network calls or fabricated data.


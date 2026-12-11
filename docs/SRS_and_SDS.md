# RouteRanker — Software Requirements Specification (SRS) & Software Design Specification (SDS)

## 1. System Purpose & Scope
RouteRanker is an AI-powered public transit network evaluation, routing, and decision-support platform designed for transit planners and network analysts (applied to Bengaluru BMTC GTFS + OpenStreetMap physical road data). It is **not** a passenger navigation app.

---

## 2. Functional Requirements (SRS)
- **FR-1 (GTFS & OSM Ingestion)**: Load, validate, and urban-filter BMTC GTFS feeds (`4,364` active routes, `7,494` patterns, `9,669` urban stops) and build a directed `nx.MultiDiGraph` (`1,521,822` nodes, `3,152,206` directed edges) from OSM PBF (`osmium`).
- **FR-2 (Stop Snapping & Terminal Access)**: Snap transit stops to bus-accessible road edges with explicit terminal ingress/egress validation.
- **FR-3 (Restriction-Aware Directed Routing)**: Compute shortest paths and K-shortest / diversity-filtered corridor alternatives while enforcing one-way directionality, bus-access rules, via-node restrictions, and via-way turn restrictions.
- **FR-4 (Predictive Intelligence Boundaries)**: Integrate provider adapters and ML forecasting pipelines for Traffic (`TrafficService`, `TrafficForecastService`), Travel Time (`TravelTimePredictor`), Passenger Demand (`DemandForecastService`), and Vehicle Tracking/ETA (`VehicleTrackingService`, `ArrivalTimePredictor`), preserving explicit `DISABLED`, `UNAVAILABLE`, or `INSUFFICIENT_TRAINING_DATA` states when live/historical data is absent.
- **FR-5 (Predictive Multi-Objective Optimization)**: Evaluate O-D candidate corridors using exact `(u, v, key)` directed edges, configurable profiles (`BALANCED`, `FASTEST`, `SHORTEST`, `LOW_RISK`, `TRAFFIC_RESILIENT`, `DEMAND_AWARE`), min-max/reference-range normalization, Pareto dominance, and engineering operational-risk indicators.
- **FR-6 (Network-Level Scenario Optimization)**: Support transactional `ADD_ROUTE`, `REMOVE_ROUTE`, `REPLACE_ROUTE`, and `MODIFY_ROUTE` operations, SHA-256 baseline fingerprinting, hard constraints, schedule-derived vs topology-derived metrics, atomic persistence, and multi-scenario Pareto comparison.
- **FR-7 (Web UI & Geospatial Visualization)**: Provide a Next.js App Router workspace (`/app/*`) with 9 operational views, MapLibre GL JS rendering, and WGS84 GeoJSON overlays.

---

## 3. Non-Functional Requirements
- **NFR-1 (Data Provenance)**: `SIMULATED_NOT_LIVE` must never be promoted to `LIVE`; missing data must never be substituted with `0.0`.
- **NFR-2 (Performance & Memory)**: Lazy road-graph loading (`ROUTERANKER_LAZY_GRAPH=1`, `~15.5s` startup, `~145 MB` RSS) and O(1) byte-offset JSONL readers for read-only workflows.
- **NFR-3 (Security & Reliability)**: Strict path-traversal validation (`^[A-Za-z0-9_-]{1,64}$` + `.resolve().is_relative_to(...)`), bounded request sizes, sanitized `500` errors, atomic file writes (`os.replace`), and graceful `ThreadPoolExecutor` shutdown.

---

## 4. Software Design Specification (SDS)
- **Backend Layers**:
  - `src/routeranker/` core domain & graph algorithms (`road_graph.py`, `road_router.py`, `turn_restrictions.py`, `k_shortest_paths.py`, `diverse_path_generator.py`, `network_evaluator.py`, `network_optimizer.py`).
  - `src/routeranker/{ingestion,traffic,demand,vehicles,features,models,optimization,scenarios}/` modular services.
  - `src/routeranker/api/` FastAPI REST layer (`main.py`, `dependencies.py`, `schemas.py`, `services/application_service.py`, `routes/*.py`).
- **Frontend Layers**:
  - `frontend/src/types/api.ts` & `frontend/src/lib/api.ts` typed API client.
  - `frontend/src/components/{AppShell,MapLibreView,UiPrimitives}.tsx` shared UI & map components.
  - `frontend/src/app/app/*` 9 App Router pages + `/` public product landing site.
- **Architecture & Testing Reference**: See [system_architecture.md](system_architecture.md), [database_design.md](database_design.md), [api_integration_contract.md](api_integration_contract.md), and [testing_and_validation.md](testing_and_validation.md).


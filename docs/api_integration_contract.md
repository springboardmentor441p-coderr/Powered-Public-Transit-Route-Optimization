# RouteRanker FastAPI Backend — Frontend Integration Contract

## 1. Base URL & Interactive Docs

- **Base URL:** `http://127.0.0.1:8000/api/v1`
- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **OpenAPI JSON:** `http://127.0.0.1:8000/openapi.json`
- **CORS Allowed Origins:** `http://localhost:3000`, `http://127.0.0.1:3000`

### Local Startup Command
```powershell
$env:PYTHONPATH="src"; uvicorn routeranker.api.main:app --host 127.0.0.1 --port 8000
```
*(Optional fast-boot mode for UI/read-only testing without loading the 1.52M-node PBF graph at startup: set `$env:ROUTERANKER_LAZY_GRAPH="1"` — the graph will then load on first optimization request.)*

---

## 2. Standard Error Format

All `4xx` / `5xx` errors return:
```json
{
  "error_code": "HTTP_404",
  "message": "Route 'R9999' not found.",
  "detail": null
}
```
Validation errors (`422`) return `"error_code": "VALIDATION_ERROR"` with Pydantic field details in `"detail"`. Local filesystem paths are never exposed.

---

## 3. Pagination & GeoJSON Conventions

- **Pagination query params:** `page` (`>= 1`), `page_size` (`1..200` for routes, `1..500` for stops).
- **Pagination metadata:**
```json
{
  "page": 1,
  "page_size": 25,
  "total_items": 4364,
  "total_pages": 175
}
```
- **GeoJSON (MapLibre):** All GeoJSON responses use **WGS84 (`EPSG:4326`)** `[longitude, latitude]` coordinates in standard `FeatureCollection` format.

---

## 4. Endpoints Reference

### 4.1 Health
- **`GET /api/v1/health`**
  - Returns `status` (`"ok"` / `"degraded"`), `backend_version`, `dataset_ready`, `road_graph_ready`, `optimization_engine_ready`, `active_patterns_loaded`, `urban_stops_loaded`.

### 4.2 Dashboard
- **`GET /api/v1/dashboard/summary`**
  - Returns verified network KPIs, coverage, connectivity, overlap/redundancy, `metric_definitions` (exact formulas & denominators), `vkt_note`, and explicit `quality_distribution`:
    - `ACCEPT_FOR_NETWORK_EVALUATION` (`6`)
    - `ACCEPT_WITH_REVIEW_FLAG` (`4,657`)
    - `HOLD_FOR_REMEDIATION` (`2,505` = `926` complete + `1,579` incomplete)
    - `REJECT_INVALID_SOURCE_DATA` (`95`)
    - `operational_status`: `"NOT_OPERATIONALLY_VALIDATED"`
  - **VKT Integrity:** `scheduled_vehicle_kilometres_per_day` (`807,384.19 veh-km/day`) is **scheduled GTFS VKT** across `5,589` complete non-rejected `VALID` patterns (including `926` `HOLD_FOR_REMEDIATION` complete routes), **not** actual operated AVL VKT, and is not directly comparable to Milestone 2 shape-based VKT (`1,091,488.6 km/day`).

### 4.3 Network Exploration
- **`GET /api/v1/network/summary`**: Network structure & service coverage metrics.
- **`GET /api/v1/network/metrics`**: Complete 4-dimension `NetworkEvaluationReport`.
- **`GET /api/v1/network/routes?page=1&page_size=25&qc_decision=&has_incomplete=&search=`**: Paginated active routes.
- **`GET /api/v1/network/stops?page=1&page_size=50&routable=&snap_status=&bbox=min_lon,min_lat,max_lon,max_lat&search=`**: Paginated urban stops.
- **`GET /api/v1/network/stops/geojson?bbox=&routable=&limit=500`**: MapLibre WGS84 `FeatureCollection` of stops.

### 4.4 Route Analysis
- **`GET /api/v1/routes/{route_id}`**: Route metadata, all patterns, stop sequences, topology/geometry/restriction statuses, QC decisions, and warnings.
- **`GET /api/v1/routes/{route_id}/geojson?pattern_id=`**: MapLibre WGS84 `FeatureCollection` (`LineString` / `MultiLineString` / `null` for incomplete).
- **`GET /api/v1/routes/{route_id}/alternatives?pattern_id=&max_detour_ratio=1.5&target_candidates=3`**: Restriction-aware alternative corridors between the pattern's origin and destination terminals.

### 4.5 Optimization & Async Jobs
- **`POST /api/v1/optimization/evaluate`**
  - Request:
```json
{
  "origin_stop_id": "20623",
  "destination_stop_id": "20686",
  "max_detour_ratio": 1.5,
  "target_candidates": 3,
  "detour_weight": 0.6,
  "diversity_weight": 0.4,
  "async_mode": false
}
```
  - Sync (`async_mode: false`): Returns `200 OK` with `baseline_distance_m`, `baseline_edge_count`, `baseline_preserved: true`, ranked `alternatives` (detour ratio, symmetric overlap, score, `ranking_explanation`), and `geojson` (`FeatureCollection`).
  - Async (`async_mode: true`): Returns `202 Accepted` with `job_id`. Poll **`GET /api/v1/optimization/jobs/{job_id}`** (`PENDING` -> `RUNNING` -> `COMPLETED` / `FAILED`).

### 4.6 Scenario Workflow
1. **`POST /api/v1/scenarios`** (`201 Created`): Create scenario with `scenario_name`, `selected_pattern_ids`, and ranking weights.
2. **`GET /api/v1/scenarios`** / **`GET /api/v1/scenarios/{scenario_id}`**: List or retrieve scenarios.
3. **`POST /api/v1/scenarios/{scenario_id}/evaluate`**: Runs optimization across selected patterns (`409 Conflict` if already evaluating; supports `async_mode: true`).
4. **`GET /api/v1/scenarios/{scenario_id}/comparison?against_scenario_id=`**: Compares evaluated scenario against baseline (or another scenario).


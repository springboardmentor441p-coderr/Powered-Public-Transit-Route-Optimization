# RouteRanker — Database & Persistence Design

## 1. Dual Persistence Architecture
RouteRanker separates **local zero-infrastructure persistence** (used out-of-the-box for single-node development and testing) from the **production PostgreSQL + PostGIS schema**:

### Local Development / Single-Node Stores
- **Traffic, Demand, & Vehicle Stores**: `InMemoryTrafficStore`, `InMemoryVehicleStore`, and `DemandForecastService` JSONL/in-memory stores with UTC `datetime` normalization, deduplication keys, freshness TTL (`300s` traffic / `120s` AVL), and retention pruning (`24h`).
- **Corridor & Network Scenario Stores**:
  - `ScenarioManager` (`outputs/network_evaluation/scenarios/*.json`)
  - `FileNetworkScenarioStore` (`outputs/network_evaluation/network_scenarios/{scenarios,evaluations}/*.json`)
  - Uses `atomic_write_json` (temp file + `os.replace`), `threading.Lock`, regex + `is_relative_to` path-traversal guards, `overwrite=False` duplicate protection, and safe corrupt-JSON skipping on startup recovery.
- **Dataset Indexes**: Precomputed byte-offset indexes over `pattern_revalidation_results.jsonl` and `pattern_geometry.geojsonl` for O(1) pattern retrieval.

### Production PostgreSQL + PostGIS Schema
Defined in `db/migrations/001_initial_schema.sql` (PostgreSQL 15+ with PostGIS 3+; TimescaleDB optional for hypertable partitioning on `observed_at_utc` / `bucket_utc`):
1. `data_source_metadata` — provider status, data mode, freshness TTL, retention hours.
2. `model_metadata` — ML model versions, dataset fingerprints, chronological validation status.
3. `traffic_observations` — point `GEOGRAPHY(Point, 4326)`, `u:v:key` segment match, deduplication constraint, GIST + `(segment_id, observed_at_utc DESC)` indexes.
4. `historical_traffic_records` — aggregated segment time series.
5. `traffic_forecasts` — 15/30/60-min predicted speeds linked to `model_metadata`.
6. `passenger_demand_observations` — ETM/AFCS/APC boardings, alightings, and load by route/stop/bucket.
7. `demand_forecasts` — route/stop forecasts linked to `model_metadata`.
8. `vehicle_positions` — GTFS-RT / AVL telemetry with `GEOGRAPHY(Point, 4326)` and deviation tracking.
9. `eta_observations` — stop-level arrival predictions with `eta_method` and provenance.
10. `optimization_jobs` — async job state (`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`) and JSONB payloads.
11. `network_scenarios` — scenario operations, constraints, baseline SHA-256 fingerprint, and evaluation JSONB.


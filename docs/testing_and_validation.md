# RouteRanker — Testing & Validation Summary

## 1. Automated Test Coverage

### Python Backend & Algorithmic Suite (`pytest tests/ -q`)
- **Result:** **268 passed, 6 warnings** (exit code `0`).
- **Scope Covered:**
  - GTFS ingestion, 50 km Bengaluru urban filtering, and route pattern extraction.
  - Directed OSM road graph construction, bus-access filtering, stop snapping, and terminal ingress/egress.
  - Via-node and via-way turn-restriction enforcement (`415` active restrictions across `7,263` `VALID` patterns).
  - Yen's K-shortest paths, Jaccard corridor diversity, and `(u, v, key)` directed edge preservation.
  - Predictive ingestion schemas, TomTom/AVL disabled-provider safety, traffic/demand `INSUFFICIENT_TRAINING_DATA` handling, and ETA prediction.
  - Multi-objective normalization, Pareto comparability, and static/predictive evaluation fallback.
  - Network-level scenario transactional operations, SHA-256 baseline fingerprinting, and atomic persistence recovery.
  - FastAPI endpoint contracts, security path-traversal guards, bounded request limits, and graceful executor shutdown.

### Frontend Static Analysis & Production Build
- **ESLint (`cd frontend; npm run lint`):** **0 errors** (exit code `0`).
- **Next.js Production Build (`cd frontend; npm run build`):** All **13/13** App Router routes compiled and prerendered cleanly (`/` and `/app/{dashboard,explorer,routes,optimization,scenarios,reports,traffic,demand,vehicles}`).

### Browser End-to-End Verification (`cd frontend; npm run test:e2e`)
- **Playwright Chromium Suite:** **7 passed** against the real FastAPI backend (`tests/e2e_backend_server.py`) and Next.js production server (`npm run start`), verified across Desktop (`1440×900`), Tablet (`1024×768`), and Mobile (`375×812`) viewports with zero unhandled JS errors or horizontal overflow:
  1. All 9 `/app/*` pages render cleanly across desktop, tablet, and mobile viewports.
  2. **Network Explorer:** MapLibre GL JS canvas initializes, loads Bengaluru stops/routes, selects routes, and resizes cleanly.
  3. **Route Analysis:** Inspects Route `1030` pattern details and GeoJSON geometry.
  4. **Optimization Studio:** Submits live `POST /api/v1/optimization/predictive` requests to FastAPI and renders `Schedule & Topology Baseline`, effective weights, excluded objectives, and `Optimal Trade-off` Pareto rankings.
  5. **Error Handling:** Verifies safe `404` (unknown stop) and `422` (invalid scenario operation) error displays without stack-trace leakage.
  6. **Network Scenarios:** Creates, validates, evaluates against baseline (`Scheduled Vehicle-km`), and confirms persistence across page reload.
  7. **Predictive Modules:** Verifies explicit `Feed Not Connected` / `Historical data unavailable` states on Traffic, Demand, and Vehicles without fake live data.

---

## 2. Database Migration & Security Audit

- **Database Schema (`db/migrations/001_initial_schema.sql`):** Validated structurally (`11` tables, `GEOGRAPHY(Point, 4326)` spatial columns, GIST and time-series indexes, foreign keys, and deduplication constraints). Live PostgreSQL/PostGIS execution was not run in this local environment because local JSON/in-memory stores are used for single-node execution.
- **Security Controls:** Path-traversal regex (`^[A-Za-z0-9_-]{1,64}$`) and `.resolve().is_relative_to(...)` enforcement on scenario persistence, bounded request sizes (`operations <= 200`, `scenario_ids <= 50`), sanitized `500` errors, masked secret summaries, and restricted CORS (`localhost:3000`, `127.0.0.1:3000`).

---

## 3. External Data Limitations

- **Traffic:** No commercial traffic API key (`TOMTOM_API_KEY` / HERE) or historical speed archive is configured; Traffic Intelligence reports `Feed Not Connected` / `Historical data unavailable`.
- **Passenger Demand:** No authorized BMTC ETM/AFCS/APC ridership dataset is included; Passenger Demand reports `Historical data unavailable`. Scheduled GTFS trips are never treated as actual passenger counts.
- **Live Vehicle Telemetry:** No authorized BMTC GTFS-RT/AVL feed is connected; Live Bus Tracking reports `Feed Not Connected`.


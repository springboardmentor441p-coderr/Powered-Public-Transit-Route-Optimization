# RouteRanker — AI-Powered Public Transit Network Optimization

Geospatial transit analytics, turn-restriction-aware directed road routing, multi-objective route optimization, and network-level scenario evaluation for the **Bengaluru BMTC** bus network (`4,364` active routes, `9,669` urban stops, `57,256` daily scheduled trips) and **OpenStreetMap** physical road graph (`1,521,822` nodes, `3,152,206` directed edges).

> **Operational Scope & Data Notice:** All baseline network evaluations are derived from static BMTC GTFS schedules and OpenStreetMap road topology (`NOT_OPERATIONALLY_VALIDATED`). Live external feeds (traffic speeds, passenger boarding/alighting counts, and BMTC AVL/GPS vehicle telemetry) are disabled by default until authorized operator credentials and datasets are configured.

---

## 1. Problem Statement

Urban bus networks operate across thousands of stops and complex street networks with one-way corridors and turn restrictions. Transit planners commonly lack an integrated decision-support workspace that:
- Reconciles static GTFS schedules with physical, bus-accessible directed road geometry.
- Enforces real-world via-node and via-way turn restrictions during route reconstruction.
- Generates diverse, non-overlapping corridor alternatives for origin-destination pairs.
- Evaluates network-level modifications against an immutable baseline with reproducible metrics and transparent data-availability boundaries.

---

## 2. Main Features

- **GTFS & OSM Network Modeling:** 50 km Bengaluru urban filtering (`4,364` routes, `7,494` patterns, `7,263` `VALID`), `1.52M`-node / `3.15M`-edge directed `MultiDiGraph`, and multi-tier bus-stop snapping with terminal ingress/egress validation.
- **Turn-Restriction-Aware Routing:** Enforces `415` active graph-validated OSM turn restrictions (`229` via-node, `186` via-way) across all `VALID` patterns.
- **Multi-Objective Optimization:** Generates Yen's K-shortest paths and Jaccard-diverse corridor alternatives with Pareto dominance ranking (`NON_DOMINATED`, `DOMINATED`, `INCOMPARABLE`) and six configurable profiles (`BALANCED`, `FASTEST`, `SHORTEST`, `LOW_RISK`, `TRAFFIC_RESILIENT`, `DEMAND_AWARE`).
- **Network-Level Scenario Evaluation:** Transactional `ADD_ROUTE`, `REMOVE_ROUTE`, `REPLACE_ROUTE`, and `MODIFY_ROUTE` operations, SHA-256 baseline fingerprinting, schedule/topology deltas, and atomic JSON persistence.
- **Predictive Intelligence Readiness:** Provider-agnostic ingestion adapters and ML forecasting pipelines for Traffic (`TrafficService`), Passenger Demand (`DemandForecastService`), and Live Bus Tracking / ETA (`VehicleTrackingService`, `ArrivalTimePredictor`), preserving explicit `Feed Not Connected` / `Historical data unavailable` states when feeds are offline.
- **Public Website & 9-Module Planner App:** Public product landing page (`/`) paired with an internal Next.js + MapLibre GL JS planning workspace (`/app/*`).

---

## 3. Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend & Routing** | Python `3.13`, FastAPI `0.141+`, Uvicorn, Pydantic v2, NetworkX, Shapely, `pyosmium`, `scikit-learn`, `numpy`, `psutil` |
| **Frontend & Mapping** | Next.js `16.4.6` (App Router, Turbopack), React `19.3.0`, TypeScript, Tailwind CSS, MapLibre GL JS `6.20.0`, Recharts, Lucide React |
| **Persistence & Testing** | Atomic JSON / JSONL stores, PostgreSQL + PostGIS schema (`db/migrations/001_initial_schema.sql`), `pytest`, `httpx`, ESLint, Playwright Chromium |

---

## 4. Architecture & Documentation

![RouteRanker System Architecture](docs/architecture/routeranker_system_architecture.png)

- [System Architecture](docs/system_architecture.md)
- [Software Requirements & Design Specification (SRS & SDS)](docs/SRS_and_SDS.md)
- [Database & Persistence Design](docs/database_design.md)
- [REST & GeoJSON API Integration Contract](docs/api_integration_contract.md)
- [User, Configuration & Deployment Guide](docs/user_and_deployment_guide.md)
- [Testing & Validation Summary](docs/testing_and_validation.md)
- [Final Project Completion Report](docs/FINAL_PROJECT_COMPLETION_REPORT.md)

---

## 5. Repository Structure

```text
Powered-Public-Transit-Route-Optimization/
├── dataset/
│   ├── bmtc/                          # BMTC GTFS feed (*.txt)
│   └── processed/                     # bengaluru_roads.osm.pbf
├── db/
│   └── migrations/                    # 001_initial_schema.sql (PostgreSQL + PostGIS)
├── docs/                              # Architecture, SRS/SDS, DB, API, Deployment & Testing docs
├── frontend/
│   ├── e2e/                           # Playwright Chromium E2E suite
│   └── src/                           # Public site (/), 9 planner modules (/app/*), MapLibre & API client
├── outputs/                           # Baseline network metrics, quality reports, scenarios & demo video
├── src/routeranker/                   # Core routing, optimization, scenarios, predictive modules & FastAPI
├── tests/                             # Python unit & API integration tests (pytest)
├── requirements.txt                   # Backend Python dependencies
├── .env.example                       # Environment variable template
├── run_pipeline.py                    # Offline GTFS + OSM pipeline CLI
└── README.md
```

---

## 6. Installation & Setup

### Prerequisites
- Python `3.11+` (verified on `3.13.3`)
- Node.js `20+` and npm (verified on Node `24.11.0`)
- RAM: `4–6 GB` free for full-graph Normal Mode (`~3.69 GB` RSS); `~145 MB` RSS for Lazy Mode

### 1. Backend Environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env -ErrorAction SilentlyContinue
```

### 2. Frontend Environment
```powershell
cd frontend
npm install
npx playwright install chromium   # optional: required only for browser E2E tests
cd ..
```
Ensure `frontend/.env.local` points to the backend:
```env
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
```

---

## 7. Startup & Application Access

Run the backend and frontend in two separate PowerShell terminals:

### Terminal 1 — FastAPI Backend (`http://127.0.0.1:8000`)
- **Lazy Mode** *(fast ~15s startup, ~145 MB RAM; loads road graph on first routing request)*:
```powershell
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "src"
$env:ROUTERANKER_LAZY_GRAPH = "1"
uvicorn routeranker.api.main:app --host 127.0.0.1 --port 8000
```
- **Normal Mode** *(preloads full 3.15M-edge road graph at startup for immediate O-D optimization)*:
```powershell
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "src"
$env:ROUTERANKER_LAZY_GRAPH = "0"
uvicorn routeranker.api.main:app --host 127.0.0.1 --port 8000
```

### Terminal 2 — Next.js Frontend (`http://127.0.0.1:3000`)
```powershell
cd frontend
npm run build
npm run start
```

### Application URLs
- **Public Product Website:** `http://127.0.0.1:3000/`
- **Planner Application:** `http://127.0.0.1:3000/app/dashboard` (`/explorer`, `/routes`, `/optimization`, `/scenarios`, `/reports`, `/traffic`, `/demand`, `/vehicles`)
- **FastAPI Swagger Docs:** `http://127.0.0.1:8000/docs`

---

## 8. Testing Instructions

```powershell
# 1. Python backend & algorithmic suite (268 tests)
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "src"
pytest tests/ -q

# 2. Frontend lint & production build
cd frontend
npm run lint
npm run build

# 3. Real browser E2E suite (Playwright Chromium; ensure ports 8000 & 3000 are free)
npm run test:e2e
```

---

## 9. Known Limitations

- **External Data Dependencies:** Live traffic speeds (`TOMTOM_API_KEY` / HERE), historical traffic archives, BMTC ETM/AFCS/APC ridership datasets, and live BMTC GTFS-RT/AVL feeds are not bundled. Dependent modules report explicit unavailable states and never fabricate live data.
- **Single-Node Local Persistence:** Default runtime stores scenarios as atomic JSON files and keeps async optimization jobs in memory; production PostgreSQL + PostGIS schema is provided in `db/migrations/001_initial_schema.sql`.
- **Deployment Security Boundary:** Designed as a local planning workstation without built-in authentication; multi-user deployment requires an authenticated reverse proxy.

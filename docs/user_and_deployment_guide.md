# RouteRanker — User, Configuration & Deployment Guide

## 1. Installation (Clean Development Environment)

### Backend (Python 3.11+)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Frontend (Node.js 20+)
```powershell
cd frontend
npm install
npx playwright install chromium   # optional: for browser E2E tests
```

---

## 2. Configuration (`.env`)
Copy `.env.example` to `.env` (never commit real API keys). Key settings:
- `ROUTERANKER_LAZY_GRAPH=1`: Fast startup (`~15.5s`, `~145 MB` RSS) skipping the 1.52M-node OSM PBF until routing is explicitly requested. Set `0` for eager full-graph O-D optimization.
- `TRAFFIC_PROVIDER=none` / `TOMTOM_API_KEY`: Disabled by default; performs zero outbound calls when `none`.
- `TRANSIT_AVL_PROVIDER=none` / `BMTC_*`: Disabled by default; requires authorized BMTC GTFS-RT/AVL credentials.
- `OBSERVATION_FRESHNESS_TTL_SEC=300`, `AVL_POSITION_FRESHNESS_TTL_SEC=120`.
- `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000` (configured in `frontend/.env.local`).

---

## 3. Startup Commands (Local Production Mode)

```powershell
# Terminal 1 — FastAPI Backend
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "src"
$env:ROUTERANKER_LAZY_GRAPH = "1"
uvicorn routeranker.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — Next.js Production Frontend
cd frontend
npm run build
npm run start
```
Open `http://127.0.0.1:3000/app/dashboard`.

---

## 4. Application Sections (User Guide)
1. **Executive Dashboard (`/app/dashboard`)**: Baseline KPIs (`4,364` routes, `9,669` urban stops, `807,384.19` scheduled veh-km/day) and QC gate distribution.
2. **Network Explorer (`/app/explorer`)**: Interactive MapLibre map of stops & routes with search and routable filtering.
3. **Route Analysis (`/app/routes`)**: Pattern inspection, 7-dimension validation matrix, stop sequence, and GeoJSON overlay.
4. **Optimization Studio (`/app/optimization`)**: Standard Diversity and Predictive Multi-Objective (`BALANCED`, `FASTEST`, `SHORTEST`, `LOW_RISK`, `TRAFFIC_RESILIENT`, `DEMAND_AWARE`) O-D routing.
5. **Scenarios (`/app/scenarios`)**: Corridor Pattern Scenarios and Network-Level Scenarios with `ADD_ROUTE` / `REMOVE_ROUTE` / `REPLACE_ROUTE` / `MODIFY_ROUTE`, baseline comparison, and Pareto status.
6. **Reports (`/app/reports`)**: Quality-gate and turn-restriction audit tables with CSV export.
7. **Traffic (`/app/traffic`)**, **Demand (`/app/demand`)**, **Vehicles (`/app/vehicles`)**: Live provider status, model validation status, and explicit `DISABLED` / `INSUFFICIENT_TRAINING_DATA` indicators.

---

## 5. Security Boundary
RouteRanker is configured as a **local single-user planning workbench** (CORS restricted to `localhost:3000` / `127.0.0.1:3000`, no built-in user authentication). Before exposing on any shared network, place behind an authenticated reverse proxy (TLS + OIDC/JWT) and migrate persistence to PostgreSQL+PostGIS (`db/migrations/001_initial_schema.sql`).


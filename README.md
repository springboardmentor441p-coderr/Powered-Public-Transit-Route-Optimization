# RouteRanker

**Bus demand review, hourly forecasting, live monitoring, and transit scenario planning for Manhattan, New York.**

> **Scope note:** Planning research application built for an internship study covering **41 Manhattan bus routes**. It does not dispatch buses or claim proven crowding reductions, reliable arrival predictions, or operational cost savings — published boardings count riders getting on a bus rather than simultaneous on-board occupancy.

---

## Architecture

Layered modular architecture separating the interactive dashboard, FastAPI serving endpoints, runtime SQLite persistence, and external live adapters from the offline `src/` training pipeline. Runtime dependencies point strictly downward from UI to FastAPI routers, domain loaders/calculators, and stores: **React UI → Vite Proxy → FastAPI Routers → Domain Services & Loaders → Read-Only Artifacts / SQLite / External APIs**.

```mermaid
graph TD
    subgraph UI["UI / Interface Layer"]
        Dashboard["React 18 + TypeScript (10 Planner Tabs)"] --> ApiClient["Typed API Client (frontend/src/api.ts)"]
        ApiClient --> Proxy["Vite Dev Proxy (/api -> :8000)"]
    end

    subgraph App["Application / Domain Logic"]
        Proxy --> Routers["FastAPI Routers (backend/app/routers/)"]
        Routers --> Loader["Startup AppData Loader (data.py)"]
        Routers --> ReplayForecast["Replay & Live Forecast Builders (forecasting.py, live/)"]
        Routers --> ScenarioCalc["Scenario Arithmetic (src/recommend_adjustments.py)"]
    end

    subgraph Data["Data / Infrastructure Layer"]
        Loader --> AppData[("app_data/ (46 Committed Tables)")]
        ReplayForecast --> FrozenModel["Frozen Forecaster (models/final_forecaster.joblib)"]
        ReplayForecast --> RuntimeDB[("RuntimeStore SQLite & Cache (backend/runtime/)")]
        ScenarioCalc --> AppData
        ScenarioCalc --> RuntimeDB
        ReplayForecast --> ExternalFeeds["data.ny.gov Socrata / Current GTFS / MTA Bus Time"]
    end

    classDef layer fill:#2e3440,stroke:#81a1c1,stroke-width:2px,color:#d8dee9;
    class Dashboard,ApiClient,Proxy,Routers,Loader,ReplayForecast,ScenarioCalc,AppData,FrozenModel,RuntimeDB,ExternalFeeds layer;
```

### 1. Core Architectural Layers

* **Frontend UI & Typed Client (`frontend/`)**: Single-page React 18, TypeScript, Tailwind CSS, Recharts, and Leaflet interface implementing 10 planner workspaces (`Overview & Network`, `Route Detail`, `Compare Routes`, `Review & Ranking`, `Route Groups`, `Forecasts & Evaluation`, `Replay`, `Live`, `Scenarios`, and `GTFS Upload`), coupled via `frontend/src/api.ts` and a shared `ContextBar` (`historical`, `replay`, or `live` mode).
* **FastAPI Routers & Pydantic Schemas (`backend/app/routers/`, `schemas.py`)**: Handles HTTP routing, strict route membership checks (`41` study routes), query validation, replay date capping, structured JSON responses, and Zip-Slip/symlink validation for uploaded GTFS archives (`gtfs.py`).
* **Domain Calculators & Forecast Builders (`forecasting.py`, `backend/app/live/`, `src/`)**: Runs virtual-clock historical forecasts (`Replay`), builds NY-time today/tomorrow forecasts (`Live`), performs automatic retrospective scoring (`scoring.py`), and reuses `compute_cell_scenario_effect` directly from [`src/recommend_adjustments.py`](src/recommend_adjustments.py) so scenario math stays aligned with batch exports.
* **Committed Read-Only Store (`backend/app/data.py`, `app_data/`)**: Loads `46` committed CSV, JSON, and Parquet summary tables (`~2.56 MB`) once at FastAPI startup (`AppDataStore`). The running backend never touches raw `data/` or `data/processed/test_features.parquet`.
* **Runtime SQLite Store & Live Adapters (`backend/app/runtime_store.py`, `backend/app/live/`)**: Thread-safe SQLite database (`routeranker_runtime.sqlite3`) persisting replay clocks/forecasts, saved scenarios, issued live forecasts, and scored evaluations, alongside isolated HTTP clients (`ridership_client.py`, `gtfs_client.py`, `bustime_client.py`) backed by TTL caches in `backend/runtime/cache/`.

---

```
Powered-Public-Transit-Route-Optimization/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI entrypoint, CORS, lifespan loader & RuntimeStore init
│   │   ├── data.py                  # Startup loader (AppDataStore) reading 46 committed app_data/ files
│   │   ├── forecasting.py           # Read-only loader for models/final_forecaster.joblib & replay lag masking
│   │   ├── runtime_store.py         # Thread-safe SQLite store (replays, scenarios, live forecasts & scores)
│   │   ├── schemas.py               # Pydantic response/request contracts
│   │   ├── routers/
│   │   │   ├── overview.py          # /api/overview, /api/network/daily, /api/network/hourly
│   │   │   ├── routes.py            # /api/routes, /api/routes/{route}, /forecast, /groups
│   │   │   ├── history.py           # /api/routes/{route}/daily, /api/compare, /api/rankings
│   │   │   ├── review.py            # /api/review (Aug-Oct cell screening & threshold metadata)
│   │   │   ├── evaluation.py        # /api/evaluation (validation, single test run, October check)
│   │   │   ├── replay.py            # /api/replays/* (18-31 Oct virtual clock & delayed observations)
│   │   │   ├── live.py              # /api/live/* (status, issue/list forecasts, vehicles, auto-score)
│   │   │   ├── scenarios.py         # /api/scenarios/* (budget-neutral plan, cell, single-day, saved)
│   │   │   └── gtfs.py              # /api/gtfs/upload (Zip-Slip/symlink-safe GTFS .zip auditor)
│   │   └── live/
│   │       ├── env.py               # Server-side .env/env loader, America/New_York clock & custom errors
│   │       ├── ridership_client.py  # data.ny.gov Socrata gxb3-akrn client & 1h Parquet cache
│   │       ├── gtfs_client.py       # Daily Manhattan gtfs_m.zip downloader, SHA-256 & schedule builder
│   │       ├── bustime_client.py    # MTA Bus Time SIRI client (per-route MTA NYCT_<route>, 30s cache)
│   │       ├── live_forecast.py     # Builds today/tomorrow forecasts & baseline flags with frozen model
│   │       └── scoring.py           # Scores earliest pre-00:00 live forecasts once actuals publish
│   ├── runtime/                     # Gitignored SQLite DB & cache/ (safe to delete to reset state)
│   └── tests/
│       ├── test_api.py              # Core FastAPI summary, route, scenario & GTFS upload tests
│       ├── test_replay_and_history.py # Replay leakage bounds, compare routes, rankings & day scenarios
│       ├── test_live.py             # Live status, forecast/scoring immutability & Bus Time mocked tests
│       └── fixtures/                # Offline JSON/GTFS fixtures used when LIVE_FAKE_DATA=1
│
├── frontend/
│   ├── src/
│   │   ├── App.tsx                  # 10-tab shell & global replay/live state management
│   │   ├── api.ts                   # Typed fetch wrappers & interfaces for all FastAPI routes
│   │   ├── main.tsx & index.css     # Vite entry & Tailwind styles
│   │   └── components/              # 17 modular UI panels & pages:
│   │       ├── ContextBar.tsx       # Global mode (historical/replay/live), route, dates & banners
│   │       ├── OverviewPage.tsx     # Study splits, network daily/hourly charts & network map
│   │       ├── NetworkMapPanel.tsx  # Leaflet network map + OpenStreetMap basemap tiles
│   │       ├── RouteDetailPage.tsx  # Route profile, hourly/daily demand vs service & diagnostics
│   │       ├── RouteDailyPanel.tsx  # Chosen-window daily observed boardings & service-hour breakdown
│   │       ├── ComparePage.tsx      # 2-4 route side-by-side comparison & shared stop overlap
│   │       ├── ReviewListPage.tsx   # Aug-Oct route × day_group × time_band review screening
│   │       ├── RankingSection.tsx   # Named performance ranking & minimum-day sensitivity check
│   │       ├── RouteGroupsPage.tsx  # K-Means (k=3) groups, PCA view, k=2 vs k=3 & DBSCAN check
│   │       ├── EvaluationPage.tsx   # Val, single logged Aug-Sep test run & unseen October check
│   │       ├── ForecastIssuePanel.tsx # Dated forecast card under virtual replay
│   │       ├── ReplayPage.tsx       # Replay clock controls (18-31 Oct, delay 1/7/14/21d, speed)
│   │       ├── LivePage.tsx         # NY today/tomorrow forecasts, Bus Time vehicles & live scores
│   │       ├── ScenariosPage.tsx    # Step 9 budget-neutral plan, corridor merge & time-band tool
│   │       ├── DayScenarioPanel.tsx # Single-day what-if scenario calculator & saved history
│   │       ├── GtfsUploadPage.tsx   # Upload inspector, integrity audit & study-route overlap
│   │       └── PageHeader.tsx       # Reusable section header & provenance subtitle
│   ├── e2e/                         # Playwright E2E spec (app.spec.ts) & sample_gtfs.zip
│   ├── package.json
│   ├── playwright.config.ts
│   └── vite.config.ts               # Dev/preview server & /api proxy to 127.0.0.1:8000
│
├── src/                             # Offline reproducible data, modeling & export pipeline
│   ├── fetch_ridership.py           # Downloads MTA hourly ridership dataset
│   ├── fetch_gtfs.py                # Downloads historical Manhattan GTFS feeds
│   ├── clean_ridership.py           # Cleans raw ridership & documents kept/dropped route reasons
│   ├── check_gtfs_integrity.py      # Validates GTFS feeds & builds gtfs_versions register
│   ├── build_schedule.py            # Computes hourly trips_starting, trips_running & service_hours
│   ├── build_route_crosswalk.py     # Maps 41 study routes vs 5 excluded codes
│   ├── build_matched_table.py       # Matches ridership + schedules; flags storms/holidays/outages
│   ├── build_route_profiles.py      # GTFS route lengths, shapes, stops & stop exclusivity
│   ├── build_source_register.py     # Generates source register & data quality provenance
│   ├── eda_patterns.py              # Network & route temporal demand patterns
│   ├── eda_route_overlap.py         # Stop-level pairwise route corridor overlap
│   ├── prepare_modeling_features.py # Builds lag/calendar/schedule features & chronological splits
│   ├── build_features.py            # Core hourly modeling feature builder
│   ├── build_clustering_table.py    # 9 Jan-May features for route segmentation
│   ├── evaluate_baselines.py        # 4-week moving average & Rule B baselines
│   ├── evaluate.py                  # Shared WAPE / MAE / PR-AUC / calibration metrics
│   ├── train_forecasting.py         # Tunes & exports HistGradientBoosting Poisson forecaster
│   ├── train_classification.py      # High-demand hour classifier benchmark
│   ├── train_clustering.py          # K-Means (k=3) + M35 outlier + DBSCAN cross-check
│   ├── run_final_test.py            # Audit-logged single Aug-Sep test evaluation (DO NOT RE-RUN)
│   ├── predict.py                   # Operational October forecast checks & reusable GTFS schedule helper
│   ├── build_review_list.py         # Config-driven Step 7 review screening
│   ├── recommend_adjustments.py     # Step 8/9 scenario logic (`compute_cell_scenario_effect`)
│   └── export_app_data.py           # Builds the 46 committed summary files in app_data/
│
├── app_data/                        # 46 committed summary tables/JSON/Parquet (~2.56 MB)
├── models/                          # Preprocessor, frozen Step 5 models, clustering bundle & model_cards.json
├── configs/
│   └── optimization_thresholds.json # Step 6-9 thresholds, lag cutoffs & reallocation rules
├── reports/                         # Data quality & Milestone 1-3 reports, figures/app/ & test_runs.log
├── notebooks/
│   └── routeranker.ipynb            # Consolidated read-only analysis notebook
├── tests/                           # Offline pipeline, artifact & milestone pytest suite
├── data/                            # Gitignored raw/ & processed/ parquet datasets (rebuilt via src/)
├── .env.example                     # Empty template for MTA_BUSTIME_API_KEY & NY_APP_TOKEN
├── requirements.txt                 # Pinned Python 3.12+ dependencies
└── README.md
```

---

## Architecture Principles & Safeguards

| Principle / Pattern | Where applied |
|---|---|
| **Read vs. Runtime Separation** | Static evidence loads read-only from `app_data/` (`AppDataStore` in `backend/app/data.py`); mutable replay sessions, saved scenarios, live forecasts, and scores live separately in SQLite (`RuntimeStore`) |
| **Offline Training vs. Online Serving** | All fitting happens offline in `src/`; `backend/app/forecasting.py` and `live_forecast.py` load `models/final_forecaster.joblib` read-only via `@lru_cache` and never refit or read `test_features.parquet` |
| **DRY Scenario Logic** | `backend/app/routers/scenarios.py` imports `compute_cell_scenario_effect` directly from [`src/recommend_adjustments.py`](src/recommend_adjustments.py) so API results match Step 8/9 CSV exports verbatim |
| **Temporal Leakage Prevention** | `replay.py` and `forecasting.py` blank lags newer than `clock_date - delay_days` (`1, 7, 14, 21` days) and cap historical queries at the virtual replay date |
| **Audit-Logged Test Discipline** | [`src/run_final_test.py`](src/run_final_test.py) scored the Aug–Sep test split once (`2026-11-13`), creating the permanent 1-line audit record in [`reports/test_runs.log`](reports/test_runs.log) |
| **Write-Once Immutable Predictions** | Composite primary keys on `replay_forecasts` and `live_forecasts` ensure forecasts are written once per issue; `scoring.py` scores only the earliest forecast issued before `00:00` NY time |
| **Adapter Isolation & Graceful Fallback** | All external APIs live under `backend/app/live/` with TTL caches, `LIVE_FAKE_DATA=1` fixture mode, and non-fatal `"not configured"` Bus Time reporting when keys are unset |
| **Safe Archive Inspection** | `backend/app/routers/gtfs.py` enforces `50 MB` upload / `300 MB` uncompressed limits and rejects Unix symlinks or Zip-Slip path traversal before reading uploaded `.zip` schedules |

---

## System Control & Data Flows

### 1. API Request & Evidence Flow (Clean Serving Boundary)

```
[Planner React Tab + ContextBar]
                 │
                 ▼  (Vite /api proxy)
     [FastAPI Router Layer]
  (Validates route, dates, day_type, schema)
                 │
        ┌─────────┴──────────┬────────────────────────┐
        ▼                    ▼                        ▼
  [Read Queries]     [Scenario Engine]       [GTFS Upload Audit]
(overview, routes,   (src/recommend_         (50MB/300MB cap, Zip-Slip
 review, eval)        adjustments.py)         & symlink verification)
        │                    │
        ▼                    ▼
 [AppDataStore]      [RuntimeStore SQLite]
(46 committed        (saved_scenarios, replays,
 app_data/ files)     live_forecasts & scores)
```

### 2. Offline Data & Modeling Pipeline (`src/`)

```
[MTA Ridership API + 6 Manhattan GTFS Snapshots]
                 │
                 ▼
[clean_ridership.py + check_gtfs_integrity.py + build_schedule.py]
  └── Kept 268,632 / 301,392 Jan-Sep raw rows; 41 routes (5 excluded with reasons)
                 │
                 ▼
[build_matched_table.py]
  ├── Matched Study Table: 233,227 Jan-Sep route-hours across 264 valid study dates
  └── Flags storms, public holidays, DST transition, overnight trips & >=20% outages
                 │
                 ▼
[prepare_modeling_features.py] ──► Date-based Splits (no random leakage):
  ├── Train (Jan-May):  125,445 rows   ──► Feature prep & baseline thresholds
  ├── Val   (Jun-Jul):   54,046 rows   ──► Model selection (HistGradientBoosting Poisson)
  ├── Test  (Aug-Sep):   53,736 rows   ──► Retrained Jan-Jul, scored ONCE (reports/test_runs.log)
  └── Oct   (Oct 18-31): 12,270 active hrs ──► Unseen check under publish-date lag cutoff
                 │
                 ▼
[export_app_data.py] ──► 46 committed summary files in app_data/ (~2.56 MB) + models/*.joblib
```

### 3. Historical Replay & Delayed-Observation Clock (`18–31 Oct 2026`)

```
 [Planner Browser]                FastAPI Replay Router            Frozen Model / SQLite
         │                                  │                                  │
         │─── POST /api/replays ───────────►│ (start_date, delay_days, speed)  │
         │                                  │─── Init replay_sessions ────────►│
         │                                  │─── Issue Day D at 00:00 ────────►│ (forecasting.py masks
         │                                  │    (write-once replay_forecasts) │  lags > D - delay_days)
         │◄── Return State + Forecasts ─────│                                  │
         │                                                                     │
         │─── GET /api/replays/{id} ───────►│ (auto-tick if playing)           │
         │                                  │─── Advance clock_date ──────────►│
         │                                  │─── Cap observed end <= D ───────►│ (Hides unrevealed
         │◄── Masked Observations + Card ───│                                  │  future October rows)
```

### 4. Live Forecasting, Bus Time & Auto-Scoring Flow (`backend/app/live/`)

```
[POST /api/live/forecasts] (Target: Today / Tomorrow in America/New_York)
           │
           ├──► ridership_client.published_through()
           │      └── Queries data.ny.gov (gxb3-akrn); drops latest day if >20% route-hour drop
           │      └── Exposes only 7/14/21/28-day lags <= published_through (1h Parquet cache)
           │
           ├──► gtfs_client.ensure_current_gtfs()
           │      └── Caches daily Manhattan gtfs_m.zip + SHA-256; computes scheduled trips/hrs
           │
           ├──► live_forecast.py
           │      ├── Reads LIVE_PUBLIC_HOLIDAYS (through 2027) & GTFS holiday_schedule (is_storm=False)
           │      ├── Runs frozen final_forecaster.joblib + computes 4-week available mean baseline
           │      └── Classifies status: normal | fewer past weeks | baseline not available | not available
           │
           └──► SQLite live_forecasts (Write-once per issue; PK: target_date, route, hour, issued_at_utc)

[GET /api/live/vehicles?route=M15+]
           └──► bustime_client.py (MTA NYCT_<route>, 30s cache, server-side MTA_BUSTIME_API_KEY)
                  └── Returns vehicle coordinates & MTA occupancy labels + current NY hour scheduled trips

[POST /api/live/score]
           └──► scoring.py scans unscored rows where target_date <= published_through()
                  └── Picks ONLY earliest forecast with issued_at_ny < <target_date>T00:00:00
                  └── Computes actual vs model & baseline errors -> live_scores & live_score_hours
```

---

## Live Feeds, API Keys & Offline Fixture Mode

Configure optional server-side keys in `.env` (copied from [`.env.example`](.env.example), ignored by Git) or shell environment variables. Keys are read exclusively by [`backend/app/live/env.py`](backend/app/live/env.py) and are **never sent to the browser**.

| Variable | Purpose | Behavior if Unset |
|---|---|---|
| `MTA_BUSTIME_API_KEY` | Free key from [register.developer.obanyc.com](https://register.developer.obanyc.com) for `GET /api/live/vehicles` | App runs normally; Live Bus Time panel reports `"not configured"` |
| `NY_APP_TOKEN` | Optional free `data.ny.gov` Socrata token to avoid throttling | Live ridership queries still execute unauthenticated (lower rate limit) |
| `LIVE_FAKE_DATA` | Set to `1` for offline fixture mode (`backend/tests/fixtures/`) | Live endpoints use local committed JSON/GTFS fixtures with zero network calls |

---

## Data Sources, Benchmarks & Safeguards

### External Evidence Sources

| Source | What it supplies |
|---|---|
| [MTA Bus Hourly Ridership (`gxb3-akrn`)](https://data.ny.gov/Transportation/MTA-Bus-Hourly-Ridership-Beginning-2025/gxb3-akrn) | Published hourly boardings and transfers for Manhattan routes (Jan–Oct 2026) |
| [data.ny.gov Socrata API (`gxb3-akrn`)](https://data.ny.gov/resource/gxb3-akrn.json) | Recent published ridership queried dynamically for live lags & forecast scoring |
| [Historical Manhattan GTFS archives (`mdb-513`)](https://mobilitydatabase.org/feeds/gtfs/mdb-513) | 6 usable schedule captures (`2025-12-30` through `2026-10-17`); see [gtfs_versions.csv](reports/gtfs_versions.csv) |
| [Current Manhattan Bus GTFS (`gtfs_m.zip`)](https://www.mta.info/developers) | Daily cached schedule used for Live today/tomorrow trips & service hours |
| [MTA Bus Time SIRI API](https://bustime.mta.info/wiki/Developers/Index) | Live vehicle positions and optional MTA occupancy labels (`seatsAvailable`, `standingAvailable`, `full`) |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | Map basemap tiles rendered behind route shapes & live vehicles in Leaflet |

### Key Analytical Results & Honest Limits

| Evaluation / Method | Metric / Result | Scope & Limitation Note |
|---|---|---|
| **Validation (Jun–Jul)** | `13.03%` vs `14.08%` 4-wk WAPE (`53,585` rows) | `HistGradientBoosting` (Poisson) selected over Ridge, log-Ridge, and Random Forest |
| **Test (Aug–Sep, single run)** | `14.06%` vs `15.41%` WAPE (`53,501` rows; MAE `35.77` vs `39.21`) | Scored once on `2026-11-13` ([test_runs.log](reports/test_runs.log)); `14.04% vs 15.39%` excluding Sep 19 `M35` surge |
| **October Check (`<= 2026-10-17` cutoff)** | `12.28%` vs `11.69%` WAPE (`12,270` active hours) | Oct boardings averaged `+17.1%` above Jan–Jul and `month` is not a feature, so 4-wk baseline led |
| **Replay (21-day reporting delay)** | `17.6%` vs `12.55%` WAPE baseline | Model degrades when 7d/14d lags are unavailable; Live UI shows both model & baseline side by side |
| **High-Demand Flagging (Aug–Sep)** | PR-AUC `0.717` (`forecast/trips`) vs `0.687` Rule B | Dedicated `HistGradientBoostingClassifier` scored `0.750` on the same `53,316` active hours |
| **Clustering & Step 7–9 Screening** | `k = 3` K-Means (`40` routes + `M35`); `400` review cells | `74` fewer-trips & `34` more-trips candidates; `1,566.82` hrs (`0.28%` of `550,230`) shifted to `7` cells |

See [reports/data_quality_report.md](reports/data_quality_report.md), [reports/model_cards.md](reports/model_cards.md), [models/model_cards.json](models/model_cards.json), [configs/optimization_thresholds.json](configs/optimization_thresholds.json), and Milestone reports ([1](reports/milestone1_data_report.md), [2](reports/milestone2_eda_report.md), [3](reports/milestone3_report.md)).

---

## Local Setup & Development Workflows

Requires **Python 3.12+** (tested on `Python 3.13.2`; `scipy==1.18.1` requires 3.12+) and **Node.js 18+** (tested on `Node.js 22.19.0`).

### Method A: Standard Dashboard & API (Recommended — Uses Committed `app_data/` & `models/`)

`app_data/` and `models/` are committed to the repository, so the entire dashboard, replay engine, scenarios, GTFS auditor, and live console run immediately after cloning.

#### Step 1: Base Environment Setup

```bash
git clone https://github.com/springboardmentor441p-coder/Powered-Public-Transit-Route-Optimization.git
cd Powered-Public-Transit-Route-Optimization
cp .env.example .env            # Optional: add MTA_BUSTIME_API_KEY and NY_APP_TOKEN

python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

python -m pip install -r requirements.txt
npm --prefix frontend install
```

*(Optional: to open [notebooks/routeranker.ipynb](notebooks/routeranker.ipynb) with a named Jupyter kernel, run `python -m ipykernel install --user --name routeranker`.)*

#### Step 2: Running the Services (2-Terminal Loop)

* **Terminal 1 — FastAPI Backend**

  ```powershell
  # Windows PowerShell (with activated .venv; loads keys automatically from .env, or set here):
  # $env:MTA_BUSTIME_API_KEY = "paste-your-key-here"
  # $env:NY_APP_TOKEN = "paste-your-token-here"
  python -m uvicorn backend.app.main:app --port 8000
  ```

  *(On macOS/Linux, activate `.venv` and run `python -m uvicorn backend.app.main:app --port 8000`.)*

* **Terminal 2 — Vite + React Frontend**

  ```bash
  npm --prefix frontend run dev
  ```

  Open **http://localhost:5173** (or **http://127.0.0.1:5173**) for the dashboard, and **http://127.0.0.1:8000/docs** for interactive OpenAPI docs. Vite automatically proxies `/api/*` requests to `http://127.0.0.1:8000`.

---

### Method B: Full Offline Data & Model Rebuild (Optional — Recreates Gitignored `data/`)

If you want to download raw datasets (`data/`) and rebuild cleaned tables, models, reports, and `app_data/` from scratch:

```bash
python -m src.fetch_ridership
python -m src.fetch_gtfs
python -m src.clean_ridership
python -m src.check_gtfs_integrity
python -m src.build_schedule
python -m src.build_route_crosswalk
python -m src.build_matched_table
python -m src.build_route_profiles
python -m src.build_source_register
python -m src.eda_patterns
python -m src.eda_route_overlap
python -m src.prepare_modeling_features
python -m src.build_clustering_table
python -m src.evaluate_baselines
python -m src.evaluate
python -m src.train_forecasting
python -m src.train_classification
python -m src.train_clustering
python -m src.predict
python -m src.build_review_list
python -m src.recommend_adjustments
python -m src.export_app_data
```

> **Important:** Do **not** run `python -m src.run_final_test`. The Aug–Sep test split has already been scored once and logged in [`reports/test_runs.log`](reports/test_runs.log).

---

## Tests

```bash
# 1. Backend & offline pipeline test suite (107 tests collected: 79 run without data/; all 107 pass when data/ exists)
python -m pytest tests/ backend/tests/ -q

# 2. Frontend TypeScript check & production Vite bundle
npm --prefix frontend run build

# 3. End-to-end Playwright suite (launches FastAPI with LIVE_FAKE_DATA=1 + Vite on :5173 automatically)
npx --prefix frontend playwright install chromium
npm --prefix frontend run test:e2e
```

To verify top-to-bottom notebook execution without writing modified outputs back into `notebooks/`:

```powershell
jupyter nbconvert --to notebook --execute notebooks/routeranker.ipynb --output-dir $env:TEMP
```

Reference screenshots of every tab from the verified E2E build are archived under [`reports/figures/app/`](reports/figures/app/). Passing tests confirm software correctness, not real-world fleet/crew feasibility or future forecast accuracy.

---

## API Docs

| URL | Description |
|---|---|
| `/docs` | FastAPI Swagger UI |
| `/redoc` | ReDoc OpenAPI reference |
| `/openapi.json` | OpenAPI 3 JSON schema |
| `/api/health` | Health check (`{"status": "ok"}`) |

## Key Endpoints

| Method | URL | Description |
|---|---|---|
| `GET` | `/api/health` | Backend liveness probe |
| `GET` | `/api/overview` | Study window, splits, data cleaning & coverage summary |
| `GET` | `/api/network/daily` | Daily network boardings (`train`, `val`, `test`, `october` tags; missing dates kept null) |
| `GET` | `/api/network/hourly` | Typical weekday/weekend hourly network patterns (`jan_sep_typical` / `aug_oct_typical`) |
| `GET` | `/api/routes` | Filterable list of the 41 Manhattan routes with GTFS & cluster profiles |
| `GET` | `/api/routes/{route}` | Detailed route profile, thresholds, overlaps, review cells & geometry |
| `GET` | `/api/routes/{route}/daily` | Observed daily boardings & riders/service-hr (replay-capped when `replay_id` is set) |
| `GET` | `/api/routes/{route}/forecast` | Validation, single test run & unseen October hourly forecast diagnostics |
| `GET` | `/api/compare` | Side-by-side comparison of 2–4 routes on common eligible dates |
| `GET` | `/api/rankings` | Named performance ranking with sensitivity gates & peer-group filtering |
| `GET` | `/api/review` | Aug–Oct `route × day_group × time_band` screening list & Step 7 thresholds |
| `GET` | `/api/groups` | K-Means (`k = 3`), PCA variance, `k = 2` vs `k = 3` stability & DBSCAN check |
| `GET` | `/api/evaluation` | Full validation, logged single test run, October check & limitation summary |
| `GET` | `/api/replays` | List saved replay sessions in SQLite |
| `POST` | `/api/replays` | Create a virtual clock replay session (`start_date`, `delay_days`, `speed_seconds`) |
| `GET` | `/api/replays/{session_id}` | Inspect (and auto-advance if playing) a replay session |
| `GET` | `/api/replays/{session_id}/forecasts` | List write-once replay forecasts generated for a session |
| `POST` | `/api/replays/{session_id}/control` | Control virtual clock (`start`, `pause`, `next_day`, `reset`, `speed`, `delay`) |
| `GET` | `/api/live/status` | New York clock, latest `published_through`, GTFS SHA-256 & key configuration status |
| `POST` | `/api/live/forecasts` | Issue and save today/tomorrow hourly forecasts using frozen model & live lags |
| `GET` | `/api/live/forecasts` | Query saved live forecasts by route and target date |
| `GET` | `/api/live/vehicles` | Live MTA Bus Time vehicles + MTA occupancy labels + current scheduled trips |
| `POST` | `/api/live/score` | Score earliest pre-`00:00` saved forecasts once target dates are published |
| `GET` | `/api/live/evaluation` | Aggregated live model vs simple baseline WAPE & per-route scorecards |
| `GET` | `/api/scenarios/plan` | Step 9 budget-neutral service-hour reallocation & corridor merge checks |
| `POST` | `/api/scenarios` | Time-band scenario calculator reusing `compute_cell_scenario_effect` |
| `POST` | `/api/scenarios/day` | Single-day scenario simulator (observed/predicted demand, trip %, stress factor, optional save) |
| `GET` | `/api/scenarios/saved` | List single-day scenarios saved in SQLite |
| `POST` | `/api/gtfs/upload` | Safe GTFS `.zip` inspection (`50 MB` cap, Zip-Slip/symlink check & study overlap) |

---

## Contributing Guidelines (For Interns / Collaborators)

All interns added as collaborators to this repository must follow the branch workflow below. **Direct commits or pushes to the `main` branch are not allowed.**

> Note: `main` only contains the `LICENSE` and `README.md` — it is not used for active development. There is no need to pull the latest `main` into your branch at any point.

### 1. Branch Naming

- Every intern must create their own branch off `main`, named after themselves.
- Suggested naming convention: `firstname-lastname` (all lowercase, hyphen-separated).
  - Example: `john-doe`, `aisha-khan`

### 2. How to Create Your Branch

**Option A — Clone and push (recommended)**

```bash
# Clone the repository
git clone https://github.com/springboardmentor441p-coder/Powered-Public-Transit-Route-Optimization.git

# Move into the project folder
cd Powered-Public-Transit-Route-Optimization

# Create and switch to your own branch (off main)
git checkout -b your-name

# ... make your changes ...

# Stage, commit, and push your changes to YOUR branch only
git add .
git commit -m "Describe your change here"
git push origin your-name
```

**Option B — GitHub UI upload**

1. Go to the repository on GitHub.
2. Switch the branch dropdown from `main` to your own branch (create it first via **Branch: main → View all branches → New branch**, named after yourself).
3. Once on your branch, use **Add file → Upload files** to upload your code.
4. Commit directly to your branch (not `main`).

### 3. Rules

- ❌ Do **not** push or upload code directly to `main`.
- ❌ Do **not** push code to another intern's branch.
- ✅ Only push/upload code to the branch that carries your own name.
- Keep uploading/pushing your code to your branch regularly as you make progress. No pull requests are required — your branch itself is the deliverable.

### 4. Summary

| Action | Allowed? |
|---|---|
| Push to `main` directly | ❌ No |
| Create your own branch from `main` | ✅ Yes |
| Push/upload code to your own branch | ✅ Yes |
| Push/upload code to someone else's branch | ❌ No |
| Open a Pull Request | Not required |

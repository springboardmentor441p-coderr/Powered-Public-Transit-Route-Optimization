# RouteRanker

**Bus demand review, forecasting, live vehicle monitoring and service scenarios for Manhattan, New York.**

RouteRanker helps planners review **41 Manhattan bus routes**, examine published
boarding counts against scheduled service, compare routes, check hourly demand
forecasts, inspect current buses on the street and test trip changes. React and
TypeScript provide the interface; FastAPI serves the evidence from committed
summary files, calls live public feeds on demand and keeps replay sessions, saved
scenarios and live forecast records in a small SQLite database.

This is a planning research application built for an internship study. It does not
dispatch buses, and it makes no claims about crowding, arrival times or cost
savings. Boardings count people getting on a bus; they do not show how full a bus is.

## Planner workflow

| Tab | Purpose |
|---|---|
| Overview & Network | Study window, data splits, cleaning steps, daily and hourly network patterns, and a network map with the selected route highlighted |
| Route Detail | Daily boardings and boardings per service hour for chosen dates and day type, route profile, map, hourly pattern and forecast diagnostics |
| Compare Routes | Two to four routes side by side on the same dates: profile, period ratios, boardings per service hour by time of day, hourly and daily boardings, shared stops and map |
| Review & Ranking | Named ranking (measure, order, day type, minimum observed days, peer group) with a sensitivity table, then the `route × day_group × time_band` review list |
| Route Groups | K-Means route groups, PCA view, `k = 2` vs `k = 3` stability checks, DBSCAN cross-check and group map |
| Forecasts & Evaluation | Dated forecast card in replay mode, June-July validation results, the single logged Aug-Sep test run and the unseen October check |
| Replay | Virtual clock over 18-31 October 2026: start, pause, next day, reset, speed (`1-60s`) and reporting delay (`1, 7, 14, 21` days) |
| Live | Hourly boarding forecasts for today and tomorrow in New York, current MTA Bus Time vehicles and MTA-reported occupancy where present, saved forecast registry and automatic scoring once real ridership is published |
| Scenarios | Single-day scenario (baseline date, published or predicted demand, `±50%` trip change, `0.5-1.5×` demand stress, save) plus the time-band calculator, Step 9 budget-neutral plan and shared-corridor merge checks |
| GTFS Upload | Safe inspection of an uploaded GTFS `.zip` (`50 MB` compressed / `300 MB` unzipped cap, Zip Slip and symlink checks), integrity audit, schedule summary and study-route overlap check |

A bar under the navigation sets the mode (historical observations, historical replay
or live), route, dates (`2026-08-01` to `2026-10-31`) and day type for the route,
comparison and ranking screens. In replay mode a banner on every screen shows the
virtual date and hides unrevealed boardings; in live mode a banner shows New York
time, the latest published ridership date and the current timetable download date.

Start with a route in **Route Detail**. Look at its daily boardings and service,
then open **Compare Routes** to set it beside similar routes, and **Review & Ranking**
to see where it stands on a named measure. Open **Live** to issue today or tomorrow
forecasts and see current buses, or open **Scenarios** to test a trip change on a
real day or time band. Scenario results are arithmetic from stated assumptions
(riders stay the same when trips change, with trims capped at `-10%` where `>= 60%`
of stops are exclusive to one route) and need operational review before any use.

## Data and evidence

| Source | What it supplies |
|---|---|
| [MTA Bus Hourly Ridership (`gxb3-akrn`)](https://data.ny.gov/Transportation/MTA-Bus-Hourly-Ridership-Beginning-2025/gxb3-akrn) | Published hourly boardings and transfers for Manhattan routes, January to October 2026 |
| [data.ny.gov Socrata API (`gxb3-akrn`)](https://data.ny.gov/resource/gxb3-akrn.json) | Live published hourly boardings used for weekly forecast lags and scoring saved live forecasts |
| [Historical Manhattan GTFS archives (`mdb-513`)](https://mobilitydatabase.org/feeds/gtfs/mdb-513) | Historical routes, stops, shapes, calendars, exceptions and scheduled trips |
| [Current Manhattan Bus GTFS (`gtfs_m.zip`)](https://www.mta.info/developers) | Daily cached current timetable for today and tomorrow scheduled trips and service hours |
| [MTA Bus Time SIRI API](https://bustime.mta.info/wiki/Developers/Index) | Current vehicle positions and MTA-reported occupancy labels per route (requires a server-side key) |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | Basemap tiles shown behind the route lines and live vehicle markers in the browser (needs internet) |

Cleaning kept **268,632 of 301,392 raw hourly rows** for January to September and
**41 routes**. Five route codes were dropped with recorded reasons (`M100`, whose
timetable is in the Bronx feed; legacy zero-row codes `M14A` and `M14D`; and
temporary subway shuttles `M90` and `M99`). The matched main study table has
**233,227 route-hours** across **264 valid study dates** from 4 January to 30
September 2026. The October operational check adds **12,270 active route-hours**
(`12,335` matched-grid rows) for 18-31 October, and the August-October observed
review window covers **78,756 active route-hours** across **90 typical days** (`63`
weekdays and `27` weekend days).

Six usable historical timetable captures are used: `30 December 2025`, `27 March 2026`,
`9 April 2026`, `24 June 2026` and `3 September 2026` for the main study window, and
`17 October 2026` for the October check and replay. Duplicate and incomplete
captures were left out, with reasons in [reports/gtfs_versions.csv](reports/gtfs_versions.csv).

Missing ridership days (10-15 January), storm days, public holidays, the 8 March
Daylight Saving transition, overnight trips (`>= 24:00:00`) and system-wide outage
hours flagged by a 20% relative network-drop rule are flagged or excluded, never
filled with zero. Daily boardings combine both directions and do not measure
simultaneous on-board occupancy.

See the [data quality report](reports/data_quality_report.md), the
[source register](reports/source_register.csv) and the milestone reports
([1](reports/milestone1_data_report.md), [2](reports/milestone2_eda_report.md),
[3](reports/milestone3_report.md)).

## Models and analysis

Data is split by date: training January to May (`125,445` rows), validation June to
July (`54,046` rows) and test August to September (`53,736` rows). The test set was
scored once, on 13 November 2026, after retraining on January-July (`179,491` rows),
and that single run is logged in [reports/test_runs.log](reports/test_runs.log).

The hourly forecaster is a `HistGradientBoosting` model (Poisson loss), chosen on
validation against Ridge, log-Ridge and Random Forest. It uses schedule, route and
calendar features plus boardings from the same hour 7, 14, 21 and 28 days earlier
(omitting a 1-day lag to reflect publication delays).

| Period | Model WAPE | 4-week average WAPE | Rows |
|---|---|---|---|
| Validation (Jun-Jul) | 13.03% | 14.08% | 53,585 |
| Test (Aug-Sep, single run) | 14.06% | 15.41% | 53,501 |
| October check, realistic data cutoff (`<= 2026-10-17`) | 12.28% | 11.69% | 12,270 |

On the test set the model's MAE was **35.77 boardings per route-hour** versus
**39.21** for the 4-week average (`14.04%` vs `15.39%` WAPE when excluding the
6-hour 19 September `M35` surge), outperforming the baseline on all 41 routes. In
October, using only data available by 17 October, neither the frozen model (`12.28%`
WAPE, `MAE = 36.06`) nor a separate Jan-Sep retrain (`12.54%` WAPE) beat the 4-week
average (`11.69%` WAPE, `MAE = 34.35`), as October active-hour boardings averaged
`+17.1%` above Jan-Jul and calendar `month` is not a model feature. These are error
measures on past data, not proof of future performance.

The same forecast divided by scheduled trips (`> 0.96 × threshold_p75`) flags hours
with high boardings per trip. On the test set (`53,316` common active hours) it
reached a **PR-AUC of 0.717** (`0.7165`) against **0.687** (`0.6869`) for the simple
4-week Rule B (`0.750` for the dedicated `HistGradientBoostingClassifier` comparison
benchmark). K-Means (`k = 3`, explicit departure from the `k = 2` stability winner)
places 40 routes in three groups over 9 scaled Jan-May features (`M35` is analysed
separately as an outlier, and DBSCAN is cross-checked); the groups describe similar
route profiles, not overcrowding. The review list screens **400 `route × day_group × time_band`
cells** from August to October (`74` fewer-trips candidates, `34` more-trips candidates)
and feeds a budget-neutral plan shifting `1,566.82` service-hours (`0.28%` of `550,230.0`
network hours) toward 7 high-demand cells.

All analysis is consolidated into `src/` scripts and one read-only notebook,
[notebooks/routeranker.ipynb](notebooks/routeranker.ipynb):

| Stage | Modules in `src/` | Notebook sections in [routeranker.ipynb](notebooks/routeranker.ipynb) |
|---|---|---|
| Setup and data | `fetch_ridership`, `fetch_gtfs`, `clean_ridership`, `check_gtfs_integrity`, `build_schedule`, `build_route_crosswalk`, `build_matched_table`, `build_route_profiles`, `build_source_register` | `0. Setup`, `1. Data and coverage` |
| Exploration | `eda_patterns`, `eda_route_overlap` | `2. Network patterns`, `3. Route patterns`, `4. Route overlap and coverage`, `5. Low riders per trip` |
| Model inputs | `prepare_modeling_features` (`build_features`), `build_clustering_table`, `evaluate_baselines` | `6. Modelling data`, `7. Route clustering features`, `8. Baselines` |
| Models and checks | `evaluate`, `train_forecasting`, `train_classification`, `train_clustering`, `run_final_test`, `predict` | `9. Models (Milestone 3)`, `10. Operational Forecasting and Unseen October Evaluation` |
| Planning | `build_review_list`, `recommend_adjustments`, `export_app_data` | `11. Config-Driven Review List`, `12. Service Scenarios and Budget-Neutral Reallocation` |

Model details and known limits are in [reports/model_cards.md](reports/model_cards.md),
[models/model_cards.json](models/model_cards.json) and
[configs/optimization_thresholds.json](configs/optimization_thresholds.json).

## Live forecasts

The Live workspace uses the frozen Step 5 model (`models/final_forecaster.joblib`,
loaded read-only without retraining) and live public APIs to predict today and
tomorrow in `America/New_York`.

- **Issue time and horizon:** Issue time is the exact request timestamp in UTC and
  `America/New_York`. Target dates are `today` and `tomorrow` in New York time.
- **Publication delay and lags:** `ridership_client.py` checks `published_through()`
  on `data.ny.gov` and drops the latest day if its route-hour count falls by more
  than 20% compared to the day before. Only lags (`7`, `14`, `21`, `28` days prior)
  on or before `published_through()` are used; newer lags remain `NaN`. Because MTA
  hourly data is typically 13 to 21 days behind, the 7-day lag (and often the 14-day
  lag) is absent.
- **Simple baseline:** Computed as the mean of available past-week lags whenever at
  least 2 of the 4 lags exist (`baseline not available` otherwise).
- **Statuses:** Each route-hour receives `normal` (4 lags), `fewer past weeks` (2 or
  3 lags), `baseline not available` (fewer than 2 lags; model prediction is marked low
  confidence) or `not available` (no scheduled trips, or target date outside the
  current GTFS calendar).
- **Caching:** Ridership queries and `published_through` are cached as Parquet/JSON in
  `backend/runtime/cache/` for 1 hour. The current Manhattan GTFS zip (`gtfs_m.zip`)
  is cached once per New York calendar day with its SHA-256 recorded. MTA Bus Time
  responses are queried one route at a time (`LineRef=MTA NYCT_<route>`) and cached
  per route for 30 seconds.
- **Holidays and storms:** Public holiday flags are read from `LIVE_PUBLIC_HOLIDAYS`
  in [`backend/app/live/live_forecast.py`](backend/app/live/live_forecast.py), which
  covers through December 2027, while `holiday_schedule` is detected from the live
  GTFS feed. Live storm flags are unavailable, so `is_storm` is always `False`.
- **Automatic scoring:** Calling `POST /api/live/score` checks saved forecasts whose
  target date is now on or before `published_through()`, fetches actual hourly
  boardings, and scores only the **earliest forecast issued before `00:00` New York
  time on the target date**, so later re-issues cannot alter scores.
- **Honest limits:** In our historical replay with a 21-day reporting delay, the
  frozen model performed worse than the simple weekly average (`17.6%` vs `12.55%`
  WAPE), so the Live screen displays both side by side and evaluates them once actuals
  arrive. MTA Bus Time occupancy labels (`seatsAvailable`, `standingAvailable`, `full`)
  are MTA-reported where equipped, are omitted on many buses, and do not measure
  passenger counts.

## System architecture

```mermaid
flowchart LR
    UI["React and TypeScript dashboard"] <-->|"/api requests (Vite proxy)"| API["FastAPI app and /api/live/* router"]
    API -->|"Read summaries"| AppData[("app_data/ CSV, JSON, Parquet")]
    API -->|"Load read-only for replay and live"| Model["Frozen forecaster (models/)"]
    API <-->|"Save replay, live forecasts, scores and scenarios"| DB[("SQLite in backend/runtime/")]
    API <-->|"Cache Parquet and daily GTFS"| Cache[("backend/runtime/cache/")]
    Socrata["data.ny.gov Socrata API"] -->|"Live ridership lags and actuals"| API
    GTFS["Current Manhattan GTFS"] -->|"Daily timetable"| API
    BusTime["MTA Bus Time API"] -->|"Current vehicles per route"| API
    Upload["Uploaded GTFS zip"] -->|"Safe inspection"| API
    Tiles["OpenStreetMap tiles"] -.->|"Basemap and markers in browser"| UI
```

React (`frontend/`) renders the 10 screens and passes the route, dates, day type,
replay session and live requests to FastAPI (`backend/`). FastAPI loads committed
files in `app_data/` (`46` files, `~2.56 MB`), runs `models/final_forecaster.joblib`
read-only for replay and live forecasts, and calls external APIs only inside
`backend/app/live/`. Training runs offline in `src/`; the app never refits a model
or reads `test_features.parquet`, and scenario endpoints reuse
`compute_cell_scenario_effect` directly from
[`src/recommend_adjustments.py`](src/recommend_adjustments.py).

## Data and model workflow

```mermaid
flowchart TD
    R["MTA hourly ridership"] --> C["Clean and validate"]
    G["Dated GTFS captures"] --> S["Hourly schedule: trips and service hours"]
    C --> M["Match route and date, flag outages and holidays"]
    S --> M
    M --> E["Exploration, route profiles and overlap"]
    M --> F["Date-based train, validation and test splits"]
    F --> T["Tune forecasters on validation"]
    T --> X["Single logged test run"]
    X --> P["Frozen model and October check"]
    E --> K["Route groups and review list"]
    K --> B["Scenarios and budget-neutral plan"]
    P --> A["Export to app_data/"]
    B --> A
    A --> D["Dashboard, replay and live console"]
    P --> L["Live lags and current GTFS -> Today/Tomorrow forecast and scoring"]
```

Each forecast uses only boardings that would have been available at its issue time.
Replay runs over 18-31 October only, while Live forecasts target today and tomorrow in
New York.

## Replay, live and runtime records

Both Replay and Live store their issued forecasts and evaluations in SQLite
(`backend/runtime/routeranker_runtime.sqlite3`, managed by
[`backend/app/runtime_store.py`](backend/app/runtime_store.py)). Replay simulates
past October dates at `00:00` with a chosen reporting delay (`1`, `7`, `14` or `21`
days), whereas Live issues forecasts at the current wall-clock time and scores the
earliest pre-target forecast once `data.ny.gov` publishes that date.

```mermaid
erDiagram
    replay_sessions ||--o{ replay_forecasts : issues
    replay_sessions |o--o| replay_sessions : replaced_by
    live_forecasts ||--o{ live_scores : evaluated_in
    live_scores ||--o{ live_score_hours : hourly_detail
    replay_sessions {
        text session_id PK
        text clock_date
        int delay_days
        text status
        text model_version
        text replaced_by
    }
    replay_forecasts {
        text session_id PK
        text target_date PK
        text route PK
        int hour PK
        text issued_at
        text latest_ridership_date_used
        real pred_boardings
        text status
    }
    live_forecasts {
        text forecast_id
        text target_date PK
        text route PK
        int hour PK
        text issued_at_utc PK
        text issued_at_ny
        real pred_boardings
        real baseline_boardings
        text status
    }
    live_scores {
        text target_date PK
        text route PK
        text scored_at_utc
        real actual_boardings
        real model_abs_error
        real baseline_abs_error
    }
    live_score_hours {
        text target_date PK
        text route PK
        int hour PK
        real actual_boardings
        real pred_boardings
        real model_abs_error
    }
    saved_scenarios {
        text scenario_id PK
        text created_at
        text label
        text inputs_json
        text result_json
    }
```

| Records | Key or contents | Dashboard use |
|---|---|---|
| `replay_sessions` (SQLite) | Session ID | Virtual clock, delay, speed, status, model and schedule version |
| `replay_forecasts` (SQLite) | Session, date, route, hour | Saved replay forecasts, written once and never overwritten |
| `live_forecasts` (SQLite) | Target date, route, hour, issued UTC | Saved live forecasts, written once per issue and never updated |
| `live_scores`, `live_score_hours` (SQLite) | Target date, route (and hour) | Automatic route-day and hourly WAPE scoring of earliest pre-target live forecasts |
| `saved_scenarios` (SQLite) | Scenario ID | Saved single-day scenario inputs and results |
| `app_data/` CSV, JSON & Parquet | `46` committed tables/summaries (`~2.56 MB`) | Network, route, comparison, ranking, clustering, evaluation, October check and reallocation tables |

The SQLite database and `backend/runtime/cache/` live in `backend/runtime/` and are
not in Git; deleting the folder clears them. Moving these runtime records to
PostgreSQL is planned.

## Run the application

Requirements: **Python 3.12 or newer**, **Node.js 18 or newer** (tested with `Python 3.13.2`
and `Node.js 22.19.0`; `scipy==1.18.1` requires Python 3.12+). `app_data/` and the
saved models in `models/` are committed, so the app runs straight after cloning.

Optional server-side keys for Live features (never put keys in frontend code or commit
`.env`):
- `MTA_BUSTIME_API_KEY`: free key from [register.developer.obanyc.com](https://register.developer.obanyc.com)
  for current bus positions and occupancy labels. Without it, the rest of the app
  still runs normally and the Live tab shows `"not configured"` for Bus Time.
- `NY_APP_TOKEN`: optional free `data.ny.gov` app token to avoid Socrata throttling.

You can store both keys in a local `.env` file (copied from `.env.example`, ignored by
Git) or set them in Windows PowerShell before starting FastAPI:

```powershell
$env:MTA_BUSTIME_API_KEY = "paste-your-key-here"
$env:NY_APP_TOKEN = "paste-your-token-here"

python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
npm --prefix frontend install
python -m uvicorn backend.app.main:app --port 8000
```

In a second terminal:

```powershell
npm --prefix frontend run dev
```

Open **http://localhost:5173** (or **http://127.0.0.1:5173**) for the dashboard, or
**http://127.0.0.1:8000/docs** for the API. The dashboard forwards `/api` requests to
port `8000`. (To open [`notebooks/routeranker.ipynb`](notebooks/routeranker.ipynb)
with a named kernel, optionally run `python -m ipykernel install --user --name routeranker`.)

<details>
<summary>Rebuild everything from raw data</summary>

`data/` is not in Git. These scripts download the sources and rebuild the tables,
models, reports and `app_data/` in order:

```powershell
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

Do not run `python -m src.run_final_test`. The test set has already been scored
once and must not be scored again.

</details>

## Repository guide

| Path | Contents |
|---|---|
| `frontend/` | React and TypeScript dashboard, Playwright end-to-end test |
| `backend/` | FastAPI app (`app/`), live clients (`app/live/`), live/replay/scenario routers, SQLite runtime store, API & live tests (`tests/`) |
| `src/` | Data download, cleaning, matching, modelling, review and export scripts |
| `notebooks/` | `routeranker.ipynb` with executed analysis and figures |
| `app_data/` | Finished summaries (`46` files, `~2.56 MB`) the dashboard reads |
| `models/` | Preprocessor, frozen Step 5 models, post-test production model, clustering bundle and model cards |
| `reports/` | Data and milestone reports, model cards, figures, offline UI screenshots (`reports/figures/app/`), tables and test log |
| `configs/` | Review and scenario thresholds (`optimization_thresholds.json`) |
| `tests/` | Pipeline, artifact and notebook checks |
| `.env.example` | Empty template for `MTA_BUSTIME_API_KEY` and `NY_APP_TOKEN` |

Raw data (`data/`), `.env`, the runtime database and cache (`backend/runtime/`),
`node_modules/`, `frontend/dist/`, `scratch/` and virtual environments stay outside
Git via [`.gitignore`](.gitignore).

## Verification

```powershell
python -m pytest tests/ backend/tests/ -q
npm --prefix frontend run build
npx --prefix frontend playwright install chromium
npm --prefix frontend run test:e2e
```

Across `tests/` and `backend/tests/`, `107` tests are defined (`79` run in a fresh
clone without `data/`, including `10` mocked tests in `backend/tests/test_live.py`,
while `28` tests covering raw GTFS archives, rebuilt `.parquet` splits and the local
October GTFS upload skip automatically unless `data/` is present; when `data/` is
present, all `107` pass). The Playwright test runs the backend with `LIVE_FAKE_DATA=1`
on port `8000` and Vite on port `5173`, clicking through all ten screens including
Replay, Scenarios, GTFS Upload and Live (offline reference screenshots are saved in
[`reports/figures/app/`](reports/figures/app/)). To verify top-to-bottom notebook
execution:

```powershell
jupyter nbconvert --to notebook --execute notebooks/routeranker.ipynb --output-dir $env:TEMP
```

Passing these checks shows the software works as described. It does not show that
the forecast is good enough for operational use or establish fleet/crew feasibility.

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

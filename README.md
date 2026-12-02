# RouteRanker — AI-Powered Public Transit Route Optimization Platform

RouteRanker is a full-stack public transit analytics, machine-learning demand forecasting, route clustering, scenario simulation, and virtual historical replay platform built with React, TypeScript, Node.js, Express, Python (Pandas, Scikit-Learn, XGBoost), and Firebase Firestore/Auth.

## Key Capabilities
- **GTFS & MTA Hourly Ridership Ingestion**: Validates and processes Manhattan GTFS archives (`gtfs_m.zip`) and NY Open Data MTA Bus Hourly Ridership (`gxb3-akrn`), preserving raw source files, SHA256 hashes, agency-scoped route identifiers, genuine zero observations, and missing observation gaps.
- **Exploratory Data Analysis (EDA)**: Interactive Plotly heatmaps, hourly/daily ridership vs. transfer traces, demand distributions, and GTFS shared-stop overlap matrices.
- **Chronological Demand Forecasting**: Trains and compares Last-Period Baseline, Seasonal-Average Baseline, Linear Regression, Random Forest Regressor, and XGBoost Regressor strictly on causal, timestamp-aligned features.
- **Route Clustering & Review Priorities**: KMeans (k=2..6 evaluated via silhouette score) and DBSCAN structural peer grouping, paired with explainable matched-period ratio rankings (`demand_per_trip`, `demand_per_service_hour`, `demand_variability_cv`, `corridor_overlap_pct`) and explicit unranked disclosures.
- **Live Transit Intelligence (GTFS-Realtime)**: Integrates official MTA NYC Bus Protocol Buffer feeds (`VehiclePositions`, `TripUpdates`, and `ServiceAlerts`), matches live vehicles and stop-time delays against static Manhattan GTFS schedules, streams snapshots via Server-Sent Events (SSE) with automatic polling fallback, and surfaces optional Google Maps grounding corridor context.
- **Unified Four-Layer Overview & Optimization Studio**: Strictly separates Historical Observations, Static GTFS Schedules, ML Demand Predictions, and Live Transit Telemetry, alongside interactive scenario simulation and leakage-free virtual replay.

## Quick Start
1. Install Node.js dependencies:
   ```bash
   npm install
   ```
2. Set up the Python analytics environment:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r ml/requirements.txt
   ```
3. Fetch and process the Manhattan MTA GTFS + 21-day ridership datasets & train ML models:
   ```bash
   .venv/bin/python ml/pipeline.py fetch_mta --base-dir .
   ```
4. Start the full-stack development server (Express API + Vite frontend on port 3000):
   ```bash
   npm run dev
   ```
5. Run automated tests:
   ```bash
   .venv/bin/pytest ml/tests/test_pipeline.py -v
   npm test
   ```

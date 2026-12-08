# System Architecture — RouteRanker

## High-Level Architecture Diagram

```
+-------------------------------------------------------------------+
|                   React 19 + TypeScript Frontend                  |
|  Vite · Tailwind CSS · TanStack Query · Plotly.js · React Leaflet |
|  13 Interactive Pages (incl. Live Transit Intelligence) + Auth    |
+---------------------------------+---------------------------------+
                                  | REST / JSON + SSE (/api/realtime/stream)
                                  v
+-------------------------------------------------------------------+
|                 Node.js + Express Application Server              |
|  Auth Middleware (Firebase verifyIdToken + JWT) · Zod Validation  |
|  GTFS-RT Providers (mtaProvider) · Non-Overlapping Scheduler      |
|  StaticGtfsMatcher · Scenario Engine · Historical Replay FSM      |
+----------------+--------------------------------+-----------------+
                 |                                |
                 | Async Subprocess (JSON)        | Persistence & Feeds
                 v                                v
+---------------------------------+   +-----------------------------+
|  Python 3.11 ML & Data Engine   |   |  Firestore + Local JSON DB  |
|  gtfs_processor.py (+trips idx) |   |  Scenarios, Replay Sessions |
|  ridership_processor.py         |   |  Users, Realtime Snapshot   |
|  feature_engineering.py         |   |  MTA GTFS-RT PB Endpoints   |
|  forecasting.py (RF / XGB / LR) |   +-----------------------------+
|  clustering.py (KMeans/DBSCAN)  |
|  intelligence.py                |
+---------------------------------+
```

## Architectural Principles
1. **Separation of Concerns**: Node.js/Express handles HTTP routing, SSE streaming, GTFS-Realtime Protocol Buffer polling/parsing, authentication, request validation, file upload confinement, scenario arithmetic, and replay orchestration. Python handles batch data cleaning, GTFS parsing (`network.json` + `trip_schedules.json`), feature engineering, EDA, ML training/evaluation, and inference.
2. **Four-Layer Epistemic Separation**: Every output explicitly separates `HISTORICAL OBSERVATION`, `SCHEDULED INFORMATION`, `ML PREDICTION` / `SCENARIO`, and `LIVE TRANSIT FEED` categories with independent timestamps and freshness posture (`Fresh`, `Delayed`, `Stale`, `Unavailable`).
3. **No Event-Loop Blocking**: Python analytics runs via asynchronous `child_process.spawn` without `shell: true`, and GTFS-RT refresh cycles use a single non-overlapping timer with bounded exponential backoff.

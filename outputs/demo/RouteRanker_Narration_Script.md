# RouteRanker — Project Demonstration Narration Script

**Target Duration:** ~5 minutes 45 seconds (345 seconds)  
**Resolution:** 1920 × 1080 (30 FPS, MP4 H.264 + AAC)  
**Presenter Tone:** Clear, technical, objective public-transit engineering presentation

---

## Chapter 1 — Introduction & Problem Statement (~35s)
**Visual:** Intro title card (`RouteRanker — AI-Powered Public Transit Network Optimization`), followed by the public product website (`/`) hero network visualization and problem/capabilities overview.

**Narration:**
> Welcome to RouteRanker, an AI-powered public transit network optimization and decision-support platform. Urban bus networks like Bengaluru's BMTC operate across thousands of stops and complex road intersections. Transit planners often struggle with fragmented schedule data, disconnected road-network models, turn-restriction violations, and limited visibility into alternative corridors. RouteRanker unifies GTFS transit schedules with a directed OpenStreetMap road graph to help planners analyze connectivity, generate restriction-compliant route alternatives, and evaluate network scenarios.

---

## Chapter 2 — Executive Dashboard & Bengaluru Network Overview (~35s)
**Visual:** `/app/dashboard` — KPI cards, quality gate distribution chart, and operational notice banner.

**Narration:**
> Opening the internal planning application brings us to the Executive Dashboard for the Bengaluru study area. Here, RouteRanker summarizes the integrated baseline network: 4,364 active represented routes, 9,669 urban bus stops, 57,256 daily scheduled trips, and a physical road graph of over 1.52 million nodes and 3.15 million directed edges. The quality distribution chart classifies reconstructed route patterns into explicit validation gates, while the operational notice clearly states that metrics are schedule- and topology-derived, without fabricated live ridership or field operations.

---

## Chapter 3 — Network Explorer (~40s)
**Visual:** `/app/explorer` — Full MapLibre GL JS interactive map, loading stops and routes, searching/selecting a route, zooming/panning to inspect geometry and stops.

**Narration:**
> Next is the Network Explorer, powered by MapLibre GL JS. Planners can inspect the entire Bengaluru bus-stop network alongside reconstructed route corridors on an interactive vector map. Searching or selecting a route from the directory highlights its directed path in navy, displays its associated bus stops, and reports key pattern characteristics such as direction, distance, and topology status. Layer controls and automatic map resizing keep the spatial workspace responsive across desktop and tablet layouts.

---

## Chapter 4 — Route Analysis & Alternative Road Paths (~35s)
**Visual:** `/app/routes?routeId=1030` — Route 1030 details, stop sequence, turn-restriction compliance badge, and corridor map.

**Narration:**
> Drilling into Route Analysis for Route 1030, planners can examine individual directional patterns, stop sequences, and physical road alignment. RouteRanker snaps transit stops onto routable road edges, models terminal ingress and egress, and enforces supported via-node and via-way turn restrictions. Each pattern carries an explicit topology and restriction-compliance status, ensuring that candidate paths respect real-world one-way streets and turning constraints before optimization begins.

---

## Chapter 5 — Traffic Intelligence & Data Availability (~25s)
**Visual:** `/app/traffic` — Provider status (`Feed Not Connected`), coverage summary, and forecast model status (`Historical data unavailable`).

**Narration:**
> Moving to Traffic Intelligence, RouteRanker includes an environment-configured ingestion pipeline for live road-segment speeds and horizon-based congestion forecasting. Because no commercial traffic API key or historical speed archive is connected in this environment, the interface explicitly reports Feed Not Connected and Historical Data Unavailable. RouteRanker never fabricates live traffic speeds or synthetic forecasts when external feeds are absent.

---

## Chapter 6 — Passenger Demand Analysis & Limitations (~25s)
**Visual:** `/app/demand` — Demand model status (`Historical data unavailable`) and forecast explorer.

**Narration:**
> Similarly, in the Passenger Demand module, the platform supports authorized boarding, alighting, and onboard load datasets across configurable horizons. Because no BMTC electronic ticketing or automatic passenger counting dataset is currently loaded, the system surfaces Historical Data Unavailable. RouteRanker strictly avoids inferring passenger demand from scheduled GTFS trip frequencies.

---

## Chapter 7 — Live Bus Tracking & Arrival Prediction (~25s)
**Visual:** `/app/vehicles` — Fleet telemetry status (`Feed Not Connected`) and arrival-prediction readiness.

**Narration:**
> In Live Bus Tracking, RouteRanker provides a GTFS-Realtime and AVL telemetry architecture designed to map active buses onto directed road edges and estimate stop-level arrival times. With no live BMTC GPS feed configured here, the module cleanly displays Feed Not Connected rather than simulating fake vehicle positions on the map.

---

## Chapter 8 — Multi-Objective Route Optimization (~45s)
**Visual:** `/app/optimization` — Selecting Predictive Multi-Objective mode, submitting a real O-D optimization request, displaying ranked alternatives, `Schedule & Topology Baseline`, `Optimal Trade-off`, effective weights, and excluded unavailable objectives.

**Narration:**
> Now let's run the Multi-Objective Route Optimization Studio. Selecting Predictive Multi-Objective mode and submitting an origin-destination request sends a live query to the FastAPI optimization engine. Using Yen's K-shortest paths and Jaccard corridor diversity filtering, RouteRanker generates distinct, turn-restriction-compliant alternatives. Because predictive traffic, demand, and vehicle feeds are offline, the engine transparently runs in Schedule and Topology Baseline mode, re-normalizes effective weights over available objectives like route distance and operational risk, and marks each non-dominated candidate as an Optimal Trade-off.

---

## Chapter 9 — Network Scenario Creation & Evaluation (~45s)
**Visual:** `/app/scenarios` — Inspecting saved corridor scenario `SCN_BENGALURU_PILOT` (clean planner labels: `Routes Evaluated`, `Baseline Network: Preserved (Unchanged)`, `Current Network`), then switching to Network-Level Scenarios, creating a new scenario, clicking `Evaluate vs Baseline`, and inspecting real metric deltas (`Scheduled Vehicle-km`, `Unique Stops Served`, `Evaluated`).

**Narration:**
> In the Scenarios workspace, planners can evaluate both corridor-level alternatives and full network-level modifications. Inspecting a saved corridor scenario shows planner-friendly metrics such as Routes Evaluated and Baseline Network Preserved, confirming the baseline is never mutated. Switching to Network-Level Scenarios, we create a new scenario, run Evaluate versus Baseline, and inspect reproducible metric deltas—including Unique Stops Served, Stop Coverage Ratio, and Scheduled Vehicle-Kilometres—persisted across sessions.

---

## Chapter 10 — Reports, Capabilities Summary & Closing (~35s)
**Visual:** `/app/reports` — Network Evaluation & Quality Report tables and CSV export button, followed by closing summary card.

**Narration:**
> Finally, the Reports module consolidates network structure, service coverage, geometry efficiency, and operational indicators into an auditable summary with one-click CSV export. Together, RouteRanker delivers an end-to-end, transparent decision-support platform for transit planning—combining verified GTFS and OpenStreetMap routing today, while remaining ready for live traffic, ridership, and AVL feeds tomorrow. Thank you for watching.


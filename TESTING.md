# Testing Documentation

RouteRanker verifies both the Python data/ML pipeline (`pytest`) and the Node.js/Express REST API (`vitest`), plus TypeScript static checking (`tsc --noEmit`) and production bundling (`vite build`).

## 1. Test Suites

### Python ML & Data Pipeline Tests (`ml/tests/test_pipeline.py`)
Run with:
```bash
.venv/bin/pytest ml/tests/test_pipeline.py -v
```
Covered invariants:
1. **`test_gtfs_post_midnight_and_calendar_exceptions`**:
   - Verifies GTFS post-midnight departure times (e.g. `25:10:00`) parse cleanly into total seconds (`90600`) and invalid strings return `None`.
   - Verifies `calendar_dates.txt` exception overrides (`exception_type=2` removal, `exception_type=1` addition) replace weekday service with Sunday service for `2026-10-14`.
2. **`test_ridership_aggregation_zeros_gaps_and_exact_lags`**:
   - Builds a 10-day synthetic GTFS + ridership feed containing genuine zero-ridership hours (`0` boardings), a missing route-hour gap (`day 2, hour 3` omitted), an invalid negative row, and an unmatched route (`UNKNOWN99`).
   - Confirms invalid rows are quarantined (`quarantined_row_count == 1`), unmatched routes are reported without dropping/faking (`UNKNOWN99`), `transfers` (`8`) are never added to `ridership` (`0`), and genuine zeros are preserved.
   - Confirms exact timestamp lag joins leave `lag_1h_ridership` as `NaN` immediately after the missing gap (`2026-10-03 04:00`) rather than shifting across the missing row.
   - Verifies `run_route_clustering`, `compute_route_intelligence` (unobserved `M99` explicitly unranked), `train_and_evaluate_models` (`demand_model.joblib` + 5 model/baseline comparisons), and `generate_route_forecast` (`supported: true` for `M1`, `supported: false` for `M99`, both `latest` and holdout issue modes).
3. **`test_canonical_sbs_matching_and_unmatched_diagnosis`**:
   - Verifies unambiguous canonical `-SBS` to `+` matching alongside transparent root-cause diagnostics (`superseded_non_sbs_zero_only` vs `unscheduled_zero_only_code`).

### Backend REST API Integration Tests (`backend/tests/api.test.ts`)
Uses an isolated temporary `ROUTERANKER_DB_DIR` (`os.tmpdir()`) so tests never pollute live `data/db/*.json`. Run with:
```bash
npm test
```
Covered endpoints & invariants:
1. **Network Summary & Overview Consistency**: Confirms `/api/network/summary`, `/api/routes?limit=500`, and `/api/analytics/overview` return HTTP `200` with matching route/stop totals, quality indicators, and `composite_priority` review priorities.
2. **Authentication & Route Protection**: Confirms unauthenticated `POST /api/optimization/scenarios` returns HTTP `401`; verifies `/api/auth/register` issues a valid HS256 JWT accepted by `GET /api/auth/me`.
3. **Optimization Scenario Arithmetic, Headway & Owner Delete**: Verifies `POST /api/optimization/scenarios` computes exact service hours, rides per trip, estimated headways, and `constraintWarnings`, tags outputs `category: "SCENARIO"`, strips sensitive owner emails, and enforces owner-checked `DELETE /api/optimization/scenarios/:id`.
4. **Leakage-Free Historical Replay**: Verifies `POST /api/replay/sessions` (with `windowHours` & optional `scenarioId`), `POST /api/replay/sessions/:id/advance`, and `POST /api/replay/sessions/:id/reset` mask unrevealed future `observedRidership` as `null` (`revealed: false`) until chronologically advanced, compute revealed MAE/WAPE metrics, and re-mask on reset.
5. **Latest Forward Forecast & Unsupported Route Guardrail**: Verifies `POST /api/ml/forecast` with `issueTime: "latest"` issues post-observation forecasts and returns `{ supported: false, reason }` for unobserved routes.

## 2. Observed Test Results

- **Pytest (`ml/tests/test_pipeline.py -W error::FutureWarning`)**: **3 passed** in `4.73s`.
- **Vitest (`backend/tests/api.test.ts`)**: **6 passed** in `6.24s` (`RouteRanker REST API Integration` — all assertions green, with zero side effects in `data/db/`).
- **TypeScript & Vite Build**: `npm run lint` (`tsc --noEmit`) passed with 0 errors; `npm run build` (`vite build`) compiled cleanly.

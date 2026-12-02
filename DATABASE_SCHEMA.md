# Database & Persistence Schema

RouteRanker uses a **dual-persistence architecture** combining Firebase Firestore (user-scoped cloud persistence configured via `/firebase-applet-config.json` and `/firebase-blueprint.json`) with structured backend repository stores (`data/db/*.json` and `data/processed/*`).

## 1. Cloud Firestore Collections (`firebase-blueprint.json` & `firestore.rules`)

All Firestore collections enforce strict owner-UID isolation (`request.auth.uid == resource.data.ownerId` or `userId`), immutable ownership fields, explicit field allowlists, and non-privileged role guarantees (`role in ['planner', 'analyst']`).

### `/users/{userId}` (`UserProfile`)
| Field | Type | Constraints |
| :--- | :--- | :--- |
| `uid` | `string` | Must equal `userId` and `request.auth.uid` (immutable) |
| `email` | `string` | Valid email, max 254 chars |
| `displayName` | `string` | `1..120` chars |
| `role` | `string` | `'planner'` or `'analyst'` (no client self-escalation to `'admin'`) |
| `createdAt` | `string` | ISO-8601 date-time (immutable) |
| `updatedAt` | `string` | ISO-8601 date-time |

### `/scenarios/{scenarioId}` (`OptimizationScenario`)
| Field | Type | Description |
| :--- | :--- | :--- |
| `ownerId` | `string` | Owner Firebase UID (immutable) |
| `name` | `string` | Scenario title (`1..160` chars) |
| `agencyId` | `string` | GTFS agency identifier |
| `routeId` | `string` | Canonical route ID (e.g., `MTA NYCT::M15+`) |
| `routeShortName` | `string` | Display short name (e.g., `M15-SBS`) |
| `baselineDate` | `string` | Reference date (`YYYY-MM-DD`) |
| `baselineDemand` | `number` | Reference daily/window ridership |
| `scheduledTrips` | `number` | Baseline scheduled trips |
| `avgTripDurationMinutes` | `number` | Baseline mean runtime in minutes |
| `proposedTrips` | `number` | Hypothetical proposed trips |
| `hypotheticalDemandChangePct` | `number` | Assumed demand stress `%` |
| `baselineServiceHours` | `number` | Computed `scheduledTrips * avgTripDurationMinutes / 60` |
| `scenarioServiceHours` | `number` | Computed `proposedTrips * avgTripDurationMinutes / 60` |
| `dataSource` | `string` | Source attribution |
| `datasetVersion` | `string` | Active dataset version tag |
| `assumptions` | `string` | Explicit analyst notes (`1..1000` chars) |
| `createdAt` | `string` | ISO-8601 timestamp (immutable) |

### `/replay_sessions/{sessionId}` (`ReplaySession`)
| Field | Type | Description |
| :--- | :--- | :--- |
| `ownerId` | `string` | Owner Firebase UID (immutable) |
| `routeId` | `string` | Target route ID |
| `datasetVersion` | `string` | Dataset version used for replay |
| `startTime` / `endTime` / `currentTime` | `string` | ISO-8601 window & current clock cursor |
| `speed` | `number` | Replay speed multiplier (`1`–`20`) |
| `status` | `string` | `'paused' \| 'playing' \| 'completed'` |
| `revealedCount` | `number` | Number of chronologically revealed hours |
| `createdAt` / `updatedAt` | `string` | ISO-8601 timestamps |

### `/dataset_manifests/{manifestId}` (`DatasetManifest`)
| Field | Type | Description |
| :--- | :--- | :--- |
| `ownerId` | `string` | Owner Firebase UID |
| `name` | `string` | Dataset display label |
| `sourceType` | `string` | `'gtfs' \| 'ridership_hourly' \| 'ridership_daily'` |
| `datasetVersion` | `string` | Immutable version identifier |
| `sha256` | `string` | File integrity SHA-256 digest |
| `routeCount` / `observationCount` | `number` | Processed entity counts |
| `capabilityLevel` | `string` | `'gtfs_only' \| 'gtfs_plus_hourly'` |
| `createdAt` | `string` | ISO-8601 timestamp |

## 2. Backend File-Backed Repository (`data/db/`)

Atomic temporary-file-then-rename persistence (`writeDbArray`) managed by `backend/src/repositories/store.ts`:
- `data/db/users.json`: Local JWT authentication accounts (`id`, `email`, `displayName`, `passwordHash` via bcryptjs, `role`, `createdAt`).
- `data/db/scenarios.json`: Full server-computed `StoredScenario` records including `deltas` and `category: "SCENARIO"`.
- `data/db/replay_sessions.json`: Full step-by-step `StoredReplaySession` arrays preserving hidden vs revealed masks across server restarts and browser refreshes.
- `data/db/dataset_versions.json`: Chronological registry of ingested/uploaded dataset versions (up to 50 latest).
- `data/db/audit_logs.json`: Append-only operational audit trail (`actorId`, `action`, `target`, `timestamp`, `metadata`) recording data uploads, model training runs, scenario creation, and replay creation.

## 3. Processed Analytical Artifacts (`data/processed/` & `ml/artifacts/`)

- `data/processed/network.json`: Parsed routes, stops, shapes, weekday/weekend trip counts, and corridor `overlap_edges`.
- `data/processed/observations.csv`: Canonical `(agency_id, route_id, timestamp, ridership, transfers)` hourly records.
- `data/processed/hourly_features.csv`: Chronological ML feature matrix (`17` numeric features + `route_id` + `ridership`).
- `data/processed/eda_report.json`, `intelligence_report.json`, `quality_report.json`, `feature_definitions.json`.
- `ml/artifacts/demand_model.joblib`, `evaluation_report.json`, `cluster_report.json`.

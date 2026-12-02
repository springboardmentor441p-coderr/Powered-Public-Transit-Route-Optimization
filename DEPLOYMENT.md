# Deployment Guide

RouteRanker runs as a unified Node.js + Express + React (Vite) service backed by a Python 3.11 ML runtime and Firebase Auth/Firestore.

## 1. Environment Variables

Configure runtime variables in your hosting environment (never commit secrets; see `.env.example`):

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| `PORT` | Optional (default `3000`) | HTTP port for Express API and SPA |
| `NODE_ENV` | Production: `production` | Enables static `dist/` serving instead of Vite dev middleware |
| `JWT_SECRET` | Recommended in Prod | Secret key for signing local planner JWTs (`12h` expiry) |
| `CORS_ORIGIN` | Optional | Comma-separated or primary allowed web origin |
| `PYTHON_BIN` | Optional | Path to Python interpreter (defaults to `.venv/bin/python` or `python3`) |
| `APP_URL` | Platform-injected | Canonical deployment URL |
| `GEMINI_API_KEY` | Optional | Server-side environment secret enabling Google Maps grounding corridor context |
| `GTFS_RT_ENABLED` | Optional (default `true`) | Enables background MTA GTFS-Realtime VehiclePositions, TripUpdates, and ServiceAlerts polling |
| `GTFS_RT_API_KEY` | Optional | Optional MTA Bus Time / API Gateway key (`?key=` or `x-api-key`) injected strictly server-side |
| `GTFS_RT_REFRESH_INTERVAL_SECONDS` | Optional (default `30`) | Minimum interval between non-overlapping GTFS-RT feed refreshes |

Firebase client configuration is loaded from `/firebase-applet-config.json`. Ensure Firestore rules (`/firestore.rules`) are deployed to the target Firebase project (`gen-lang-client-0579645352`).

## 2. Production Build & Run (Host / VM)

```bash
# 1. Install Node.js dependencies
npm install

# 2. Install Python 3.11 ML dependencies
python3 -m venv .venv
.venv/bin/pip install -r ml/requirements.txt

# 3. Verify datasets & trained artifacts exist (or fetch/train fresh)
.venv/bin/python ml/pipeline.py fetch_mta --base-dir .
.venv/bin/python ml/pipeline.py train --base-dir .

# 4. Build frontend static bundle into dist/
npm run build

# 5. Start Express server on port 3000 (serves /api/* and dist/)
NODE_ENV=production npm start
```

## 3. Docker Container Deployment

```bash
# Build and launch container on port 3000 with persistent data/ml volumes
docker compose up --build -d

# Check health
curl http://localhost:3000/api/health
```

## 4. Security Checklist Before Production Launch

1. Set a high-entropy `JWT_SECRET` (minimum 32 random bytes) in the host secrets manager.
2. Restrict `CORS_ORIGIN` to the exact production HTTPS domain.
3. Mount persistent volumes for `/app/data` and `/app/ml/artifacts` so uploaded feeds, saved scenarios, replay sessions, and trained `.joblib` artifacts survive container restarts.
4. Keep `firestore.rules` deployed and never grant direct Admin SDK database bypasses from unauthenticated routes.

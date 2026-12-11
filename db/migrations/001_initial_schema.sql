-- RouteRanker Production PostgreSQL + PostGIS Schema Migration (001)
-- Compatible with PostgreSQL 15+ and PostGIS 3+ (TimescaleDB optional for hypertables).
-- All timestamps are stored as UTC TIMESTAMPTZ.

CREATE EXTENSION IF NOT EXISTS postgis;

-- 1. Data-source / provider registry & health metadata
CREATE TABLE IF NOT EXISTS data_source_metadata (
    source_id           TEXT PRIMARY KEY,
    source_type         TEXT NOT NULL, -- 'TRAFFIC' | 'DEMAND' | 'AVL' | 'GTFS' | 'OSM'
    provider_name       TEXT NOT NULL,
    data_mode           TEXT NOT NULL, -- 'LIVE' | 'HISTORICAL' | 'FORECAST' | 'SIMULATED_NOT_LIVE' | 'UNAVAILABLE'
    freshness_ttl_sec   INTEGER NOT NULL CHECK (freshness_ttl_sec > 0),
    retention_hours     INTEGER NOT NULL DEFAULT 24 CHECK (retention_hours > 0),
    last_success_utc    TIMESTAMPTZ,
    last_error          TEXT,
    updated_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. ML model registry & chronological validation metadata
CREATE TABLE IF NOT EXISTS model_metadata (
    model_id            TEXT PRIMARY KEY,
    model_family        TEXT NOT NULL, -- 'traffic_forecast' | 'travel_time' | 'demand_forecast'
    model_version       TEXT NOT NULL,
    dataset_fingerprint TEXT NOT NULL,
    validation_status   TEXT NOT NULL, -- 'VALIDATED' | 'INSUFFICIENT_TRAINING_DATA' | 'FAILED'
    supported_horizons  INTEGER[] NOT NULL,
    metrics_json        JSONB NOT NULL DEFAULT '{}'::jsonb,
    trained_at_utc      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Live / ingested traffic observations (point-referenced + matched u:v:key segment)
CREATE TABLE IF NOT EXISTS traffic_observations (
    record_id               TEXT PRIMARY KEY,
    segment_id              TEXT, -- 'u:v:key' or NULL if unmatched
    observed_at_utc         TIMESTAMPTZ NOT NULL,
    received_at_utc         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    source_provider         TEXT NOT NULL,
    data_mode               TEXT NOT NULL,
    quality_flag            TEXT NOT NULL,
    location                GEOGRAPHY(Point, 4326) NOT NULL,
    current_speed_kmh       DOUBLE PRECISION NOT NULL CHECK (current_speed_kmh >= 0.0 AND current_speed_kmh <= 200.0),
    free_flow_speed_kmh     DOUBLE PRECISION CHECK (free_flow_speed_kmh > 0.0 AND free_flow_speed_kmh <= 200.0),
    congestion_ratio        DOUBLE PRECISION CHECK (congestion_ratio >= 0.0 AND congestion_ratio <= 1.0),
    match_confidence        TEXT NOT NULL,
    UNIQUE (source_provider, observed_at_utc, segment_id, current_speed_kmh)
);
CREATE INDEX IF NOT EXISTS idx_traffic_obs_seg_time ON traffic_observations (segment_id, observed_at_utc DESC);
CREATE INDEX IF NOT EXISTS idx_traffic_obs_time ON traffic_observations (observed_at_utc DESC);
CREATE INDEX IF NOT EXISTS idx_traffic_obs_loc ON traffic_observations USING GIST (location);

-- 4. Historical traffic records (aggregated / backfilled segment time series)
CREATE TABLE IF NOT EXISTS historical_traffic_records (
    record_id               BIGSERIAL PRIMARY KEY,
    segment_id              TEXT NOT NULL,
    bucket_utc              TIMESTAMPTZ NOT NULL,
    speed_kmh               DOUBLE PRECISION NOT NULL CHECK (speed_kmh >= 0.0),
    free_flow_speed_kmh     DOUBLE PRECISION,
    source_provider         TEXT NOT NULL,
    data_mode               TEXT NOT NULL,
    quality_flag            TEXT NOT NULL,
    UNIQUE (segment_id, bucket_utc, source_provider)
);
CREATE INDEX IF NOT EXISTS idx_hist_traffic_seg_bucket ON historical_traffic_records (segment_id, bucket_utc DESC);

-- 5. Traffic forecasts (15 / 30 / 60 min)
CREATE TABLE IF NOT EXISTS traffic_forecasts (
    forecast_id             TEXT PRIMARY KEY,
    segment_id              TEXT NOT NULL,
    forecast_horizon_min    INTEGER NOT NULL CHECK (forecast_horizon_min IN (15, 30, 60)),
    predicted_speed_kmh     DOUBLE PRECISION,
    model_id                TEXT REFERENCES model_metadata(model_id),
    data_source             TEXT NOT NULL,
    data_mode               TEXT NOT NULL,
    quality_flag            TEXT NOT NULL,
    prediction_ts_utc       TIMESTAMPTZ NOT NULL,
    created_at_utc          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_traffic_fc_seg_horizon ON traffic_forecasts (segment_id, forecast_horizon_min, prediction_ts_utc DESC);

-- 6. Passenger demand observations (ETM / AFCS / APC)
CREATE TABLE IF NOT EXISTS passenger_demand_observations (
    record_id               TEXT PRIMARY KEY,
    route_id                TEXT,
    stop_id                 TEXT,
    time_bucket_utc         TIMESTAMPTZ NOT NULL,
    bucket_minutes          INTEGER NOT NULL DEFAULT 15 CHECK (bucket_minutes > 0),
    boardings               DOUBLE PRECISION CHECK (boardings >= 0.0),
    alightings              DOUBLE PRECISION CHECK (alightings >= 0.0),
    passenger_load          DOUBLE PRECISION CHECK (passenger_load >= 0.0),
    source_provider         TEXT NOT NULL,
    data_mode               TEXT NOT NULL,
    quality_flag            TEXT NOT NULL,
    UNIQUE (route_id, stop_id, time_bucket_utc, source_provider)
);
CREATE INDEX IF NOT EXISTS idx_demand_obs_route_time ON passenger_demand_observations (route_id, time_bucket_utc DESC);
CREATE INDEX IF NOT EXISTS idx_demand_obs_stop_time ON passenger_demand_observations (stop_id, time_bucket_utc DESC);

-- 7. Demand forecasts
CREATE TABLE IF NOT EXISTS demand_forecasts (
    forecast_id             TEXT PRIMARY KEY,
    route_id                TEXT,
    stop_id                 TEXT,
    target_metric           TEXT NOT NULL, -- 'boarding_count' | 'alighting_count' | 'passenger_load'
    forecast_horizon_min    INTEGER NOT NULL CHECK (forecast_horizon_min IN (15, 30, 60)),
    predicted_value         DOUBLE PRECISION,
    model_id                TEXT REFERENCES model_metadata(model_id),
    data_mode               TEXT NOT NULL,
    quality_flag            TEXT NOT NULL,
    prediction_ts_utc       TIMESTAMPTZ NOT NULL,
    created_at_utc          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_demand_fc_route ON demand_forecasts (route_id, target_metric, prediction_ts_utc DESC);

-- 8. Vehicle positions (GTFS-RT / BMTC AVL)
CREATE TABLE IF NOT EXISTS vehicle_positions (
    record_id               TEXT PRIMARY KEY,
    vehicle_id              TEXT NOT NULL,
    route_id                TEXT,
    trip_id                 TEXT,
    segment_id              TEXT,
    observed_at_utc         TIMESTAMPTZ NOT NULL,
    location                GEOGRAPHY(Point, 4326) NOT NULL,
    speed_mps               DOUBLE PRECISION CHECK (speed_mps >= 0.0),
    bearing_deg             DOUBLE PRECISION CHECK (bearing_deg >= 0.0 AND bearing_deg <= 360.0),
    deviation_m             DOUBLE PRECISION,
    source_provider         TEXT NOT NULL,
    data_mode               TEXT NOT NULL,
    quality_flag            TEXT NOT NULL,
    UNIQUE (vehicle_id, observed_at_utc, source_provider)
);
CREATE INDEX IF NOT EXISTS idx_veh_pos_vehicle_time ON vehicle_positions (vehicle_id, observed_at_utc DESC);
CREATE INDEX IF NOT EXISTS idx_veh_pos_route_time ON vehicle_positions (route_id, observed_at_utc DESC);

-- 9. ETA predictions / observations
CREATE TABLE IF NOT EXISTS eta_observations (
    eta_id                  TEXT PRIMARY KEY,
    vehicle_id              TEXT NOT NULL,
    route_id                TEXT,
    stop_id                 TEXT NOT NULL,
    predicted_arrival_utc   TIMESTAMPTZ,
    remaining_travel_sec    DOUBLE PRECISION,
    eta_method              TEXT NOT NULL,
    data_mode               TEXT NOT NULL,
    quality_flag            TEXT NOT NULL,
    prediction_ts_utc       TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_eta_stop_time ON eta_observations (stop_id, prediction_ts_utc DESC);

-- 10. Background optimization jobs
CREATE TABLE IF NOT EXISTS optimization_jobs (
    job_id                  TEXT PRIMARY KEY,
    job_type                TEXT NOT NULL,
    status                  TEXT NOT NULL CHECK (status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED')),
    request_payload         JSONB NOT NULL,
    result_payload          JSONB,
    error_message           TEXT,
    created_at_utc          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at_utc        TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_opt_jobs_status ON optimization_jobs (status, created_at_utc DESC);

-- 11. Network scenarios & evaluations
CREATE TABLE IF NOT EXISTS network_scenarios (
    scenario_id             TEXT PRIMARY KEY,
    scenario_name           TEXT NOT NULL,
    description             TEXT NOT NULL DEFAULT '',
    baseline_version        TEXT NOT NULL,
    baseline_fingerprint    TEXT NOT NULL,
    profile                 TEXT NOT NULL,
    status                  TEXT NOT NULL,
    evidence_quality        TEXT NOT NULL,
    operations_json         JSONB NOT NULL,
    constraints_json        JSONB NOT NULL,
    evaluation_json         JSONB,
    created_at_utc          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    evaluated_at_utc        TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_net_scn_status ON network_scenarios (status, created_at_utc DESC);


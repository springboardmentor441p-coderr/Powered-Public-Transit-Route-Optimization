import pandas as pd
from feature_engineering import engineer_live_features


def test_live_features_aggregate_operational_telemetry_without_fake_demand():
    source = pd.DataFrame([
        {"captured_at": "2026-12-04T10:01:00Z", "route_id": "M1", "vehicle_count": 2, "trip_update_count": 3, "avg_delay_seconds": 60, "max_delay_seconds": 120, "active_alert_count": 1, "load_proxy": 6, "avg_speed_kmh": 14, "segment_speed_kmh": 12, "headway_proxy_seconds": 300},
        {"captured_at": "2026-12-04T10:04:00Z", "route_id": "M1", "vehicle_count": 4, "trip_update_count": 1, "avg_delay_seconds": 120, "max_delay_seconds": 180, "active_alert_count": 0, "load_proxy": 5, "avg_speed_kmh": 16, "segment_speed_kmh": 14, "headway_proxy_seconds": 360},
    ])
    result = engineer_live_features(source)
    assert len(result) == 1
    assert result.iloc[0]["vehicle_count"] == 3
    assert result.iloc[0]["source"] == "GTFS-REALTIME"
    assert result.iloc[0]["demand_label_available"] == False
    assert "ridership" not in result.columns
    assert result.iloc[0]["segment_speed_kmh"] == 13
    assert result.iloc[0]["headway_proxy_seconds"] == 330

"""Security, background-job reliability, and persistence failure tests (Milestone 4.8.1)."""

import time
from pathlib import Path
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.network_optimizer import ScenarioManager
from routeranker.scenarios import FileNetworkScenarioStore, NetworkScenario


def test_path_traversal_blocked_in_scenario_stores_and_api(tmp_path: Path) -> None:
    mgr = ScenarioManager(storage_dir=tmp_path / "mgr")
    with pytest.raises(ValueError, match="Invalid scenario_id"):
        mgr.get_scenario("../outside")
    with pytest.raises(ValueError, match="Invalid scenario_id"):
        mgr.get_scenario("foo/bar")

    store = FileNetworkScenarioStore(tmp_path / "net")
    with pytest.raises(ValueError, match="Invalid scenario_id"):
        store.save_scenario(
            NetworkScenario(
                scenario_id="..\\evil",
                scenario_name="Evil",
                description="",
                baseline_version="v1",
            )
        )

    svc = ApplicationService(outputs_dir=tmp_path, load_graph=False)
    svc.is_initialized = True
    svc.dataset_ready = True
    svc.scenario_manager = mgr
    app = create_app(service=svc)
    with TestClient(app) as client:
        r = client.get("/api/v1/scenarios/bad.id..here")
        assert r.status_code == 400


def test_unhandled_exception_does_not_leak_traceback_or_paths(tmp_path: Path) -> None:
    svc = ApplicationService(outputs_dir=tmp_path, load_graph=False)
    svc.is_initialized = True
    svc.dataset_ready = True
    svc.network_eval_summary = {}  # triggers KeyError in /network/summary
    app = create_app(service=svc)
    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.get("/api/v1/network/summary")
        assert r.status_code == 500
        body = r.json()
        assert body["error_code"] == "INTERNAL_SERVER_ERROR"
        assert "Traceback" not in str(body)
        assert str(tmp_path) not in str(body)


def test_background_job_transitions_failure_and_shutdown(tmp_path: Path) -> None:
    svc = ApplicationService(outputs_dir=tmp_path, load_graph=False)

    def _ok() -> dict:
        return {"ok": True}

    def _fail() -> dict:
        raise RuntimeError("Simulated solver failure")

    jid_ok = svc.submit_background_job("test_ok", _ok)
    jid_fail = svc.submit_background_job("test_fail", _fail)

    deadline = time.time() + 5.0
    while time.time() < deadline:
        j1 = svc.get_job(jid_ok)
        j2 = svc.get_job(jid_fail)
        if j1 and j2 and j1["status"] in ("COMPLETED", "FAILED") and j2["status"] in ("COMPLETED", "FAILED"):
            break
        time.sleep(0.05)

    assert svc.get_job(jid_ok)["status"] == "COMPLETED"
    assert svc.get_job(jid_ok)["result"] == {"ok": True}
    assert svc.get_job(jid_fail)["status"] == "FAILED"
    assert "RuntimeError" in svc.get_job(jid_fail)["error"]

    svc.shutdown()
    with pytest.raises(RuntimeError, match="shutting down"):
        svc.submit_background_job("after_shutdown", _ok)


def test_disk_write_failure_surfaces_error_and_does_not_claim_success(tmp_path: Path) -> None:
    svc = ApplicationService(outputs_dir=tmp_path, load_graph=False)
    svc.is_initialized = True
    svc.dataset_ready = True
    svc.network_baseline_routes = {}
    app = create_app(service=svc)

    with TestClient(app) as client:
        with patch("routeranker.scenarios.storage.atomic_write_json", side_effect=OSError("Disk full")):
            r = client.post(
                "/api/v1/scenarios/network",
                json={"scenario_name": "Write Fail Test", "operations": []},
            )
            assert r.status_code == 500
            assert "persistence failed" in r.json()["message"].lower()
            assert len(svc.network_scenarios) == 0


def test_request_bounds_reject_oversized_operations(tmp_path: Path) -> None:
    svc = ApplicationService(outputs_dir=tmp_path, load_graph=False)
    svc.is_initialized = True
    svc.dataset_ready = True
    app = create_app(service=svc)
    ops = [
        {
            "operation_id": f"op_{i}",
            "operation_type": "REMOVE_ROUTE",
            "target_route_id": f"R{i}",
        }
        for i in range(201)
    ]
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/scenarios/network",
            json={"scenario_name": "Too Many Ops", "operations": ops},
        )
        assert r.status_code == 422


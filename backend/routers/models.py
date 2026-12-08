"""
backend/routers/models.py
=========================
GET /api/models/evaluation
Serves model benchmark metrics, split sizes, Experiment C controlled comparison,
and clustering summary from models/training_metrics.json.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException

from backend.config import settings

router = APIRouter(prefix="/models", tags=["models"])


def _compact_experiment(exp: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not exp:
        return None
    out = {
        "split": exp.get("split"),
        "split_sizes": exp.get("split_sizes", {}),
        "baselines": exp.get("baselines", {}),
        "models": exp.get("models", {}),
    }
    rl = exp.get("route_level_test")
    if isinstance(rl, dict):
        route_metrics = rl.get("route_metrics") or []
        maes = [m["mae"] for m in route_metrics if m.get("mae") is not None]
        rmses = [m["rmse"] for m in route_metrics if m.get("rmse") is not None]
        wapes = [m["wape"] for m in route_metrics if m.get("wape_available") and m.get("wape") is not None]
        out["route_level_summary"] = {
            "best_model": rl.get("best_model"),
            "route_count": rl.get("route_count", len(route_metrics)),
            "median_mae": round(float(sorted(maes)[len(maes) // 2]), 2) if maes else None,
            "median_rmse": round(float(sorted(rmses)[len(rmses) // 2]), 2) if rmses else None,
            "median_wape": round(float(sorted(wapes)[len(wapes) // 2]), 6) if wapes else None,
        }
    return out


@router.get("/evaluation")
def get_model_evaluation() -> Dict[str, Any]:
    metrics_path = settings.MODELS_DIR / "training_metrics.json"
    if not metrics_path.exists():
        raise HTTPException(
            status_code=404,
            detail="training_metrics.json not found. Run train_models.py to generate model benchmarks.",
        )

    try:
        with open(metrics_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to parse training_metrics.json: {exc}",
        )

    ctrl = raw.get("controlled_comparison")
    compact_ctrl = None
    if isinstance(ctrl, dict):
        compact_ctrl = {
            "split": ctrl.get("split"),
            "demand_only_aligned": _compact_experiment(ctrl.get("demand_only_aligned")),
            "demand_plus_service": _compact_experiment(ctrl.get("demand_plus_service")),
            "comparison": ctrl.get("comparison", {}),
        }

    return {
        "artifact_version": raw.get("artifact_version", "2.0.0"),
        "generated_at": raw.get("generated_at"),
        "metadata": raw.get("metadata", {}),
        "demand_only": _compact_experiment(raw.get("demand_only")),
        "matched_service": _compact_experiment(raw.get("matched_service")),
        "controlled_comparison": compact_ctrl,
        "productivity_summary": raw.get("productivity_summary"),
        "clustering_summary": raw.get("clustering_summary"),
    }

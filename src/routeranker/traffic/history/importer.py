"""Historical traffic observation ingestion pipeline (CSV and JSON)."""

import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

from routeranker.ingestion.schemas import DataMode, QualityFlag, ensure_utc_datetime


class HistoricalTrafficRecord(BaseModel):
    """Validated historical traffic record with explicit units and matching provenance."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    observed_at_utc: datetime
    segment_id: str = Field(..., min_length=1, max_length=128)
    source_provider: str = Field(..., min_length=1, max_length=128)
    data_mode: DataMode = DataMode.HISTORICAL
    quality_flag: QualityFlag = QualityFlag.VALID
    current_speed_kmh: float = Field(..., ge=0.0, le=200.0)
    free_flow_speed_kmh: Optional[float] = Field(default=None, gt=0.0, le=200.0)
    travel_time_sec: Optional[float] = Field(default=None, gt=0.0)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    osm_way_id: Optional[int] = Field(default=None, gt=0)
    matching_provenance: str = Field(default="UNVERIFIED_EXTERNAL_SEGMENT_ID", min_length=1, max_length=128)

    @field_validator("observed_at_utc")
    @classmethod
    def _norm_utc(cls, v: datetime) -> datetime:
        return ensure_utc_datetime(v)


@dataclass(frozen=True)
class QuarantinedRecord:
    """Invalid historical record quarantined during import."""

    row_index: int
    reason: str
    raw_preview: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HistoricalImportReport:
    """Reproducible summary of a historical traffic dataset import."""

    total_rows: int
    accepted_count: int
    quarantined_count: int
    duplicate_count: int
    missing_value_counts: Dict[str, int]
    time_range_utc: Optional[Tuple[str, str]]
    dataset_fingerprint: str
    records: List[HistoricalTrafficRecord] = field(default_factory=list)
    quarantined: List[QuarantinedRecord] = field(default_factory=list)


def _normalize_speed_to_kmh(raw: Dict[str, Any]) -> float:
    unit = str(raw.get("speed_unit", "kmh")).strip().lower()
    if "current_speed_kmh" in raw and raw["current_speed_kmh"] is not None and raw["current_speed_kmh"] != "":
        val = float(raw["current_speed_kmh"])
        if unit in ("kmh", "km/h"):
            return val
        if unit in ("mps", "m/s"):
            return val * 3.6
        raise ValueError(f"Unsupported speed_unit: {unit}")
    if "current_speed_mps" in raw and raw["current_speed_mps"] is not None and raw["current_speed_mps"] != "":
        if unit not in ("mps", "m/s", "kmh", "km/h"):
            raise ValueError(f"Unsupported speed_unit: {unit}")
        return float(raw["current_speed_mps"]) * 3.6
    raise ValueError("Missing current_speed_kmh (or current_speed_mps).")


def _compute_fingerprint(records: Sequence[HistoricalTrafficRecord]) -> str:
    h = hashlib.sha256()
    for r in records:
        line = (
            f"{r.observed_at_utc.isoformat()}|{r.segment_id}|{r.source_provider}|"
            f"{r.current_speed_kmh:.4f}|{r.data_mode.value}\n"
        )
        h.update(line.encode("utf-8"))
    return h.hexdigest()


class HistoricalTrafficImporter:
    """Validates, deduplicates, orders, and fingerprints historical traffic datasets."""

    def import_records(self, raw_rows: Sequence[Dict[str, Any]]) -> HistoricalImportReport:
        accepted: List[HistoricalTrafficRecord] = []
        quarantined: List[QuarantinedRecord] = []
        seen_keys: set[Tuple[str, str, str]] = set()
        duplicate_count = 0
        missing_counts: Dict[str, int] = {
            "free_flow_speed_kmh": 0,
            "travel_time_sec": 0,
            "coordinates": 0,
        }

        for idx, raw in enumerate(raw_rows):
            if not isinstance(raw, dict):
                quarantined.append(QuarantinedRecord(idx, "Row is not a dict/object."))
                continue
            try:
                speed_kmh = _normalize_speed_to_kmh(raw)
                ff_raw = raw.get("free_flow_speed_kmh")
                ff_val = float(ff_raw) if ff_raw not in (None, "") else None
                tt_raw = raw.get("travel_time_sec")
                tt_val = float(tt_raw) if tt_raw not in (None, "") else None
                lat_raw, lon_raw = raw.get("latitude"), raw.get("longitude")
                lat_val = float(lat_raw) if lat_raw not in (None, "") else None
                lon_val = float(lon_raw) if lon_raw not in (None, "") else None
                way_raw = raw.get("osm_way_id")
                way_val = int(way_raw) if way_raw not in (None, "") else None

                rec = HistoricalTrafficRecord(
                    observed_at_utc=raw.get("observed_at_utc"),
                    segment_id=str(raw.get("segment_id") or "").strip(),
                    source_provider=str(raw.get("source_provider") or "").strip(),
                    data_mode=DataMode(raw.get("data_mode", DataMode.HISTORICAL.value)),
                    quality_flag=QualityFlag(raw.get("quality_flag", QualityFlag.VALID.value)),
                    current_speed_kmh=speed_kmh,
                    free_flow_speed_kmh=ff_val,
                    travel_time_sec=tt_val,
                    latitude=lat_val,
                    longitude=lon_val,
                    osm_way_id=way_val,
                    matching_provenance=str(
                        raw.get("matching_provenance") or "UNVERIFIED_EXTERNAL_SEGMENT_ID"
                    ),
                )
            except Exception as exc:
                quarantined.append(
                    QuarantinedRecord(
                        row_index=idx,
                        reason=str(exc),
                        raw_preview={k: raw.get(k) for k in ("observed_at_utc", "segment_id", "source_provider")},
                    )
                )
                continue

            dkey = (rec.source_provider, rec.segment_id, rec.observed_at_utc.isoformat())
            if dkey in seen_keys:
                duplicate_count += 1
                continue
            seen_keys.add(dkey)

            if rec.free_flow_speed_kmh is None:
                missing_counts["free_flow_speed_kmh"] += 1
            if rec.travel_time_sec is None:
                missing_counts["travel_time_sec"] += 1
            if rec.latitude is None or rec.longitude is None:
                missing_counts["coordinates"] += 1

            accepted.append(rec)

        accepted.sort(key=lambda r: (r.observed_at_utc, r.segment_id))
        time_range: Optional[Tuple[str, str]] = None
        if accepted:
            time_range = (
                accepted[0].observed_at_utc.isoformat(),
                accepted[-1].observed_at_utc.isoformat(),
            )

        return HistoricalImportReport(
            total_rows=len(raw_rows),
            accepted_count=len(accepted),
            quarantined_count=len(quarantined),
            duplicate_count=duplicate_count,
            missing_value_counts=missing_counts,
            time_range_utc=time_range,
            dataset_fingerprint=_compute_fingerprint(accepted),
            records=accepted,
            quarantined=quarantined,
        )

    def import_csv(self, path: Union[str, Path]) -> HistoricalImportReport:
        p = Path(path)
        with p.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        return self.import_records(rows)

    def import_json(self, path: Union[str, Path]) -> HistoricalImportReport:
        p = Path(path)
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "records" in data:
            rows = data["records"]
        elif isinstance(data, list):
            rows = data
        else:
            raise ValueError("JSON file must contain a list of records or {'records': [...]}.")
        return self.import_records(rows)


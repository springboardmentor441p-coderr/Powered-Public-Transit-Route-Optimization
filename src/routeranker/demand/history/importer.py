"""Historical passenger-demand / ETM / APC data importer (CSV and JSON)."""

import csv
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from routeranker.ingestion.schemas import DataMode, QualityFlag, ensure_utc_datetime


class MeasurementType(str):
    BOARDING_ALIGHTING_COUNT = "BOARDING_ALIGHTING_COUNT"
    ONBOARD_LOAD = "ONBOARD_LOAD"
    TICKET_TRANSACTION = "TICKET_TRANSACTION"
    ESTIMATED_PASSENGER_COUNT = "ESTIMATED_PASSENGER_COUNT"


ALLOWED_MEASUREMENT_TYPES = {
    MeasurementType.BOARDING_ALIGHTING_COUNT,
    MeasurementType.ONBOARD_LOAD,
    MeasurementType.TICKET_TRANSACTION,
    MeasurementType.ESTIMATED_PASSENGER_COUNT,
}


class HistoricalDemandRecord(BaseModel):
    """Validated historical ridership observation keeping boarding, alighting, and load distinct."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    observed_at_utc: datetime
    route_id: str = Field(..., min_length=1, max_length=64)
    stop_id: str = Field(..., min_length=1, max_length=64)
    direction_id: Optional[int] = Field(default=None, ge=0, le=1)
    trip_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    vehicle_id: Optional[str] = Field(default=None, min_length=1, max_length=64)
    time_bucket_minutes: int = Field(default=60, ge=1, le=1440)
    boarding_count: Optional[int] = Field(default=None, ge=0)
    alighting_count: Optional[int] = Field(default=None, ge=0)
    onboard_load: Optional[int] = Field(default=None, ge=0)
    measurement_type: str = Field(default=MeasurementType.BOARDING_ALIGHTING_COUNT)
    source_provider: str = Field(..., min_length=1, max_length=128)
    data_source: str = Field(default="authorized_ridership_import", min_length=1, max_length=128)
    data_mode: DataMode = DataMode.HISTORICAL
    quality_flag: QualityFlag = QualityFlag.VALID

    @field_validator("observed_at_utc")
    @classmethod
    def _norm_utc(cls, v: datetime) -> datetime:
        return ensure_utc_datetime(v)

    @field_validator("measurement_type")
    @classmethod
    def _check_meas_type(cls, v: str) -> str:
        if v not in ALLOWED_MEASUREMENT_TYPES:
            raise ValueError(f"Unsupported measurement_type: {v}")
        return v

    @model_validator(mode="after")
    def _check_counts_present(self) -> "HistoricalDemandRecord":
        if self.boarding_count is None and self.alighting_count is None and self.onboard_load is None:
            raise ValueError(
                "At least one of boarding_count, alighting_count, or onboard_load must be provided."
            )
        return self


@dataclass(frozen=True)
class QuarantinedDemandRecord:
    """Invalid or incomplete demand record quarantined with explicit reason."""

    row_index: int
    reason: str
    raw_preview: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HistoricalDemandImportReport:
    """Reproducible import summary for historical ridership datasets."""

    total_rows: int
    accepted_count: int
    quarantined_count: int
    duplicate_count: int
    missing_value_counts: Dict[str, int]
    time_range_utc: Optional[Tuple[str, str]]
    dataset_fingerprint: str
    records: List[HistoricalDemandRecord] = field(default_factory=list)
    quarantined: List[QuarantinedDemandRecord] = field(default_factory=list)


def _opt_int(val: Any) -> Optional[int]:
    if val in (None, ""):
        return None
    if isinstance(val, bool):
        raise ValueError("Boolean value is not valid for integer count.")
    if isinstance(val, float) and not val.is_integer():
        raise ValueError(f"Non-integer float count: {val}")
    return int(val)


def _compute_demand_fingerprint(records: Sequence[HistoricalDemandRecord]) -> str:
    h = hashlib.sha256()
    for r in records:
        line = (
            f"{r.observed_at_utc.isoformat()}|{r.route_id}|{r.stop_id}|{r.direction_id}|"
            f"{r.boarding_count}|{r.alighting_count}|{r.onboard_load}|{r.measurement_type}\n"
        )
        h.update(line.encode("utf-8"))
    return h.hexdigest()


class HistoricalDemandImporter:
    """Validates, maps columns, deduplicates, and fingerprints historical ridership datasets."""

    def import_records(
        self,
        raw_rows: Sequence[Dict[str, Any]],
        column_mapping: Optional[Mapping[str, str]] = None,
    ) -> HistoricalDemandImportReport:
        accepted: List[HistoricalDemandRecord] = []
        quarantined: List[QuarantinedDemandRecord] = []
        seen_keys: set[Tuple[str, str, str, Optional[int], str, int]] = set()
        duplicate_count = 0
        missing_counts: Dict[str, int] = {
            "boarding_count": 0,
            "alighting_count": 0,
            "onboard_load": 0,
            "direction_id": 0,
        }
        cmap = dict(column_mapping or {})

        for idx, raw in enumerate(raw_rows):
            if not isinstance(raw, dict):
                quarantined.append(QuarantinedDemandRecord(idx, "Row is not a dict/object."))
                continue

            mapped: Dict[str, Any] = {}
            for k, v in raw.items():
                canonical = cmap.get(k, k)
                mapped[canonical] = v

            try:
                rec = HistoricalDemandRecord(
                    observed_at_utc=mapped.get("observed_at_utc"),
                    route_id=str(mapped.get("route_id") or "").strip(),
                    stop_id=str(mapped.get("stop_id") or "").strip(),
                    direction_id=_opt_int(mapped.get("direction_id")),
                    trip_id=str(mapped["trip_id"]).strip() if mapped.get("trip_id") not in (None, "") else None,
                    vehicle_id=str(mapped["vehicle_id"]).strip() if mapped.get("vehicle_id") not in (None, "") else None,
                    time_bucket_minutes=int(mapped.get("time_bucket_minutes") or 60),
                    boarding_count=_opt_int(mapped.get("boarding_count")),
                    alighting_count=_opt_int(mapped.get("alighting_count")),
                    onboard_load=_opt_int(mapped.get("onboard_load")),
                    measurement_type=str(
                        mapped.get("measurement_type") or MeasurementType.BOARDING_ALIGHTING_COUNT
                    ),
                    source_provider=str(mapped.get("source_provider") or "").strip(),
                    data_source=str(mapped.get("data_source") or "authorized_ridership_import").strip(),
                    data_mode=DataMode(mapped.get("data_mode", DataMode.HISTORICAL.value)),
                    quality_flag=QualityFlag(mapped.get("quality_flag", QualityFlag.VALID.value)),
                )
            except Exception as exc:
                quarantined.append(
                    QuarantinedDemandRecord(
                        row_index=idx,
                        reason=str(exc),
                        raw_preview={k: mapped.get(k) for k in ("observed_at_utc", "route_id", "stop_id")},
                    )
                )
                continue

            dkey = (
                rec.source_provider,
                rec.route_id,
                rec.stop_id,
                rec.direction_id,
                rec.observed_at_utc.isoformat(),
                rec.time_bucket_minutes,
            )
            if dkey in seen_keys:
                duplicate_count += 1
                continue
            seen_keys.add(dkey)

            if rec.boarding_count is None:
                missing_counts["boarding_count"] += 1
            if rec.alighting_count is None:
                missing_counts["alighting_count"] += 1
            if rec.onboard_load is None:
                missing_counts["onboard_load"] += 1
            if rec.direction_id is None:
                missing_counts["direction_id"] += 1

            accepted.append(rec)

        accepted.sort(key=lambda r: (r.observed_at_utc, r.route_id, r.stop_id))
        time_range = (
            (accepted[0].observed_at_utc.isoformat(), accepted[-1].observed_at_utc.isoformat())
            if accepted
            else None
        )

        return HistoricalDemandImportReport(
            total_rows=len(raw_rows),
            accepted_count=len(accepted),
            quarantined_count=len(quarantined),
            duplicate_count=duplicate_count,
            missing_value_counts=missing_counts,
            time_range_utc=time_range,
            dataset_fingerprint=_compute_demand_fingerprint(accepted),
            records=accepted,
            quarantined=quarantined,
        )

    def import_csv(
        self,
        path: Union[str, Path],
        column_mapping: Optional[Mapping[str, str]] = None,
    ) -> HistoricalDemandImportReport:
        p = Path(path)
        with p.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        return self.import_records(rows, column_mapping=column_mapping)

    def import_json(
        self,
        path: Union[str, Path],
        column_mapping: Optional[Mapping[str, str]] = None,
    ) -> HistoricalDemandImportReport:
        p = Path(path)
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "records" in data:
            rows = data["records"]
        elif isinstance(data, list):
            rows = data
        else:
            raise ValueError("JSON file must contain a list of records or {'records': [...]}.")
        return self.import_records(rows, column_mapping=column_mapping)


"""Deterministic Bengaluru / Karnataka temporal feature extraction (Milestone 4.1)."""

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Mapping, Optional
from zoneinfo import ZoneInfo

ASIA_KOLKATA = ZoneInfo("Asia/Kolkata")


class HolidayStatus(str, Enum):
    """Explicit holiday determination status; never marks unknown dates as working days."""

    HOLIDAY = "HOLIDAY"
    NON_HOLIDAY = "NON_HOLIDAY"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class TemporalConfig:
    """Configurable Bengaluru peak-hour windows (24h local Asia/Kolkata hours)."""

    morning_peak_start_hour: int = 8
    morning_peak_end_hour: int = 11  # exclusive: [8, 11) -> 08:00-10:59
    evening_peak_start_hour: int = 17
    evening_peak_end_hour: int = 21  # exclusive: [17, 21) -> 17:00-20:59

    def __post_init__(self) -> None:
        for h in (
            self.morning_peak_start_hour,
            self.morning_peak_end_hour,
            self.evening_peak_start_hour,
            self.evening_peak_end_hour,
        ):
            if not (0 <= h <= 24):
                raise ValueError(f"Peak hour boundary out of range [0, 24]: {h}")
        if self.morning_peak_start_hour >= self.morning_peak_end_hour:
            raise ValueError("morning_peak_start_hour must be < morning_peak_end_hour")
        if self.evening_peak_start_hour >= self.evening_peak_end_hour:
            raise ValueError("evening_peak_start_hour must be < evening_peak_end_hour")


@dataclass(frozen=True)
class TemporalFeatures:
    """Extracted local Bengaluru calendar and peak-period features."""

    utc_timestamp: datetime
    local_timestamp: datetime
    local_date: date
    hour_of_day: int
    day_of_week: int  # Monday=0 .. Sunday=6
    is_weekend: bool
    is_morning_peak: bool
    is_evening_peak: bool
    is_peak_period: bool
    is_karnataka_public_holiday: Optional[bool]
    holiday_status: HolidayStatus
    holiday_name: Optional[str] = None


def _lookup_karnataka_holiday(
    local_date: date,
    holiday_calendar: Optional[Mapping[date, str]] = None,
    use_holidays_library: bool = True,
) -> tuple[Optional[bool], HolidayStatus, Optional[str]]:
    """Determine Karnataka public holiday status using an explicit calendar or optional `holidays` lib.

    Limitations:
    - Special government-declared bandhs, local election holidays, or ad-hoc Karnataka gazette
      notifications are not known unless supplied via `holiday_calendar`.
    - When neither `holiday_calendar` nor the optional `holidays` package is available,
      returns `(None, HolidayStatus.UNKNOWN, None)` instead of assuming a working day.
    """
    if holiday_calendar is not None:
        if local_date in holiday_calendar:
            return True, HolidayStatus.HOLIDAY, holiday_calendar[local_date]
        return False, HolidayStatus.NON_HOLIDAY, None

    if use_holidays_library:
        try:
            import holidays as holidays_lib  # type: ignore

            ka_holidays = holidays_lib.country_holidays("IN", subdiv="KA", years=[local_date.year])
            if local_date in ka_holidays:
                return True, HolidayStatus.HOLIDAY, str(ka_holidays.get(local_date))
            return False, HolidayStatus.NON_HOLIDAY, None
        except Exception:
            return None, HolidayStatus.UNKNOWN, None

    return None, HolidayStatus.UNKNOWN, None


def extract_temporal_features(
    timestamp: datetime,
    config: Optional[TemporalConfig] = None,
    holiday_calendar: Optional[Mapping[date, str]] = None,
    use_holidays_library: bool = True,
) -> TemporalFeatures:
    """Convert a timezone-aware timestamp to Asia/Kolkata and extract deterministic features."""
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware.")

    cfg = config or TemporalConfig()
    utc_dt = timestamp.astimezone(ZoneInfo("UTC"))
    local_dt = timestamp.astimezone(ASIA_KOLKATA)

    hour = local_dt.hour
    dow = local_dt.weekday()
    is_weekend = dow >= 5
    is_morning = cfg.morning_peak_start_hour <= hour < cfg.morning_peak_end_hour
    is_evening = cfg.evening_peak_start_hour <= hour < cfg.evening_peak_end_hour

    is_holiday, h_status, h_name = _lookup_karnataka_holiday(
        local_dt.date(),
        holiday_calendar=holiday_calendar,
        use_holidays_library=use_holidays_library,
    )

    return TemporalFeatures(
        utc_timestamp=utc_dt,
        local_timestamp=local_dt,
        local_date=local_dt.date(),
        hour_of_day=hour,
        day_of_week=dow,
        is_weekend=is_weekend,
        is_morning_peak=is_morning,
        is_evening_peak=is_evening,
        is_peak_period=is_morning or is_evening,
        is_karnataka_public_holiday=is_holiday,
        holiday_status=h_status,
        holiday_name=h_name,
    )


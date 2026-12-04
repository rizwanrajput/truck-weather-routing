"""Weather risk rules from the brief. Pure functions, no I/O.

Levels are integers so they can be compared, averaged and sent to the client:
    0 Low, 1 Moderate, 2 High, 3 Severe, 4 No Travel

Boundary handling (the table in the brief has shared edges such as 0.25):
  * Wind is given in whole-mph bands (25-34, 35-44 ...), so a band starts at
    its lower number: 34.9 mph is Moderate, 35.0 mph is High.
  * Rain and snow bands share their edges (0.10-0.25, 0.25-0.50) and the top
    band is strictly "greater than", so the upper edge belongs to the lower
    band: exactly 0.25 in/hr is Moderate, exactly 1.00 in/hr is Severe.
"""
from __future__ import annotations

from dataclasses import dataclass, field

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = range(5)
LEVEL_LABELS = ["Low", "Moderate", "High", "Severe", "No Travel"]
LEVEL_KEYS = ["low", "moderate", "high", "severe", "no_travel"]

# Wind: a level applies from its threshold upward (mph).
WIND_THRESHOLDS = [(55, NO_TRAVEL), (45, SEVERE), (35, HIGH), (25, MODERATE)]
# Rain / snow: (upper edge inclusive, level); anything above the last edge is No Travel.
RAIN_BANDS = [(0.25, MODERATE), (0.50, HIGH), (1.00, SEVERE)]
RAIN_LOW_BELOW = 0.10
SNOW_BANDS = [(1.0, MODERATE), (2.0, HIGH), (3.0, SEVERE)]
SNOW_LOW_BELOW = 0.5

# Load rules (pounds).
HEAVY_LOAD_NO_TRAVEL_LB = 30_000   # 45-54 mph wind + heavier than this -> No Travel
HEAVY_LOAD_SEVERE_LB = 40_000      # 35-44 mph wind + heavier than this -> Severe


@dataclass(frozen=True)
class Assessment:
    level: int | None                      # None when no forecast is available
    reasons: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return "No data" if self.level is None else LEVEL_LABELS[self.level]


def wind_level(mph: float) -> int:
    for threshold, level in WIND_THRESHOLDS:
        if mph >= threshold:
            return level
    return LOW


def _banded_level(value: float, low_below: float, bands: list[tuple[float, int]]) -> int:
    if value < low_below:
        return LOW
    for upper, level in bands:
        if value <= upper:
            return level
    return NO_TRAVEL


def rain_level(inches_per_hour: float) -> int:
    return _banded_level(inches_per_hour, RAIN_LOW_BELOW, RAIN_BANDS)


def snow_level(inches_per_hour: float) -> int:
    return _banded_level(inches_per_hour, SNOW_LOW_BELOW, SNOW_BANDS)


def wind_level_for_load(mph: float, load_lb: float) -> tuple[int, str | None]:
    """Wind level after the load rules, plus a note when a load rule changed it."""
    level = wind_level(mph)
    if level == SEVERE and load_lb > HEAVY_LOAD_NO_TRAVEL_LB:
        return NO_TRAVEL, f"load over {HEAVY_LOAD_NO_TRAVEL_LB:,} lb in 45-54 mph wind"
    if level == HIGH and load_lb > HEAVY_LOAD_SEVERE_LB:
        return SEVERE, f"load over {HEAVY_LOAD_SEVERE_LB:,} lb in 35-44 mph wind"
    return level, None


def assess(
    wind_mph: float | None,
    rain_in_hr: float | None,
    snow_in_hr: float | None,
    load_lb: float,
) -> Assessment:
    """Overall risk at one place and time: the worst of wind, rain and snow."""
    if wind_mph is None or rain_in_hr is None or snow_in_hr is None:
        return Assessment(None, ["No forecast available for this time"])

    w_level, load_note = wind_level_for_load(wind_mph, load_lb)
    r_level = rain_level(rain_in_hr)
    s_level = snow_level(snow_in_hr)
    level = max(w_level, r_level, s_level)

    reasons: list[str] = []
    if w_level > LOW:
        text = f"Wind {wind_mph:.0f} mph ({LEVEL_LABELS[w_level]})"
        reasons.append(f"{text}: {load_note}" if load_note else text)
    if r_level > LOW:
        reasons.append(f"Rain {rain_in_hr:.2f} in/hr ({LEVEL_LABELS[r_level]})")
    if s_level > LOW:
        reasons.append(f"Snow {snow_in_hr:.1f} in/hr ({LEVEL_LABELS[s_level]})")
    return Assessment(level, reasons)


def quick_level(wind_mph, rain_in_hr, snow_in_hr, load_lb: float) -> int | None:
    """Level only, for bulk use (heatmap grid)."""
    if wind_mph is None or rain_in_hr is None or snow_in_hr is None:
        return None
    return max(
        wind_level_for_load(wind_mph, load_lb)[0],
        rain_level(rain_in_hr),
        snow_level(snow_in_hr),
    )

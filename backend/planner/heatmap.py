"""Weather-risk heatmap for the corridor around the routes.

Builds a regular lattice of points that hugs the routes (the road itself plus
one cell either side), then returns the risk level at every lattice point for
each hour from departure. The client animates through the hours without any
further requests.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from . import geo, risk
from .providers import openmeteo, tomtom

MIN_SPACING_MILES = 20.0
MAX_SPACING_MILES = 90.0
SAMPLES_ALONG_LONGEST_ROUTE = 32


def corridor_points(routes: list[tomtom.RawRoute]) -> tuple[list[geo.Point], float]:
    longest = max(r.distance_m for r in routes) / geo.METERS_PER_MILE
    spacing = min(MAX_SPACING_MILES, max(MIN_SPACING_MILES, longest / SAMPLES_ALONG_LONGEST_ROUTE))

    mid_lat = sum(r.points[len(r.points) // 2][0] for r in routes) / len(routes)
    lat_step = spacing / 69.0
    lon_step = spacing / (69.0 * max(0.2, math.cos(math.radians(mid_lat))))

    cells: set[tuple[int, int]] = set()
    for route in routes:
        cumulative = geo.cumulative_miles(route.points)
        mile = 0.0
        while mile <= cumulative[-1]:
            lat, lon = geo.point_at_mile(route.points, cumulative, mile)
            row, col = round(lat / lat_step), round(lon / lon_step)
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    cells.add((row + dr, col + dc))
            mile += spacing
    points = [(row * lat_step, col * lon_step) for row, col in sorted(cells)]
    return points, spacing


def build_heatmap(points: list[geo.Point], spacing: float, forecasts: dict,
                  departure: datetime, load_lb: float, hours: int,
                  step: float = openmeteo.GRID_STEP) -> dict:
    """Risk level at every corridor point for each hour from the departure hour."""
    start = departure.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)

    out_points, out_levels = [], []
    for point in points:
        series = forecasts.get(openmeteo.grid_key(point, step))
        if series is None:
            continue
        levels = []
        for h in range(hours + 1):
            s = series.sample(start + timedelta(hours=h))
            level = risk.quick_level(s["wind_mph"], s["rain_in_hr"], s["snow_in_hr"], load_lb)
            levels.append(0 if level is None else level)
        out_points.append([round(point[1], 4), round(point[0], 4)])   # [lon, lat]
        out_levels.append(levels)

    return {
        "start": start,
        "hours": hours,
        "spacing_miles": round(spacing, 1),
        "points": out_points,
        "levels": out_levels,
    }

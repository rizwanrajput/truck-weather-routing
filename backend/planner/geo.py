"""Small, dependency-free geometry helpers. All points are (lat, lon) tuples."""
from __future__ import annotations

import math
from bisect import bisect_left

EARTH_RADIUS_MILES = 3958.7613
METERS_PER_MILE = 1609.344

Point = tuple[float, float]


def haversine_miles(a: Point, b: Point) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(h)))


def cumulative_miles(points: list[Point]) -> list[float]:
    """Distance from the first point to each point, measured along the line."""
    total = 0.0
    out = [0.0]
    for prev, cur in zip(points, points[1:]):
        total += haversine_miles(prev, cur)
        out.append(total)
    return out


def point_at_mile(points: list[Point], cumulative: list[float], mile: float) -> Point:
    """Interpolate the position `mile` miles along the line."""
    if mile <= 0:
        return points[0]
    if mile >= cumulative[-1]:
        return points[-1]
    i = bisect_left(cumulative, mile)
    span = cumulative[i] - cumulative[i - 1]
    t = 0.0 if span == 0 else (mile - cumulative[i - 1]) / span
    (lat1, lon1), (lat2, lon2) = points[i - 1], points[i]
    return (lat1 + (lat2 - lat1) * t, lon1 + (lon2 - lon1) * t)


def checkpoint_miles(total_miles: float, interval_miles: float) -> list[float]:
    """Mile markers 0, interval, 2*interval ... plus the destination itself.

    A marker that would land within a tenth of an interval of the destination
    is dropped, since the destination checkpoint already covers it.
    """
    marks = [0.0]
    mile = interval_miles
    while total_miles - mile > 0.1 * interval_miles:
        marks.append(mile)
        mile += interval_miles
    if total_miles > 0:
        marks.append(total_miles)
    return marks


def simplify(points: list[Point], min_gap_miles: float) -> list[Point]:
    """Drop vertices closer than `min_gap_miles` to the last kept one.

    Cheap radial simplification: route polylines can hold tens of thousands of
    vertices, far more than a map needs. First and last points are always kept.
    """
    if len(points) <= 2 or min_gap_miles <= 0:
        return list(points)
    kept = [points[0]]
    for p in points[1:-1]:
        if haversine_miles(kept[-1], p) >= min_gap_miles:
            kept.append(p)
    kept.append(points[-1])
    return kept


def bearing_degrees(a: Point, b: Point) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    dlon = lon2 - lon1
    y = math.sin(dlon) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def offset_point(origin: Point, bearing: float, miles: float) -> Point:
    """Point reached by travelling `miles` from `origin` on `bearing` degrees."""
    lat1, lon1 = math.radians(origin[0]), math.radians(origin[1])
    brg = math.radians(bearing)
    d = miles / EARTH_RADIUS_MILES
    lat2 = math.asin(math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(brg))
    lon2 = lon1 + math.atan2(
        math.sin(brg) * math.sin(d) * math.cos(lat1),
        math.cos(d) - math.sin(lat1) * math.sin(lat2),
    )
    return (math.degrees(lat2), (math.degrees(lon2) + 540) % 360 - 180)

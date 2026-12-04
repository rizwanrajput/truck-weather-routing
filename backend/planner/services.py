"""Trip planning: routes -> checkpoints -> weather -> risk -> recommendation."""
from __future__ import annotations

from bisect import bisect_left
from datetime import datetime, timedelta

from . import geo, risk
from .heatmap import build_heatmap, corridor_points
from .providers import openmeteo, tomtom

ROUTE_IDS = ["A", "B", "C"]
MAX_MAP_VERTICES = 2500      # per route, after simplification
HEATMAP_HOURS = 48


def _duration_text(seconds: float) -> str:
    minutes = round(abs(seconds) / 60)
    h, m = divmod(minutes, 60)
    return f"{h}h {m:02d}m" if h else f"{m} min"


def build_checkpoints(raw: tomtom.RawRoute, departure: datetime, interval_miles: float) -> list[dict]:
    """Positions and ETAs every `interval_miles` along a route.

    The ETA assumes the truck covers the route at its average speed: the
    provider's total travel time is spread over the distance travelled.
    """
    cumulative = geo.cumulative_miles(raw.points)
    line_miles = cumulative[-1]
    total_miles = raw.distance_m / geo.METERS_PER_MILE
    scale = line_miles / total_miles if total_miles else 1.0   # polyline vs reported length

    checkpoints = []
    for index, mile in enumerate(geo.checkpoint_miles(total_miles, interval_miles)):
        lat, lon = geo.point_at_mile(raw.points, cumulative, mile * scale)
        share = mile / total_miles if total_miles else 0.0
        checkpoints.append({
            "index": index,
            "mile": round(mile, 1),
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "eta": departure + timedelta(seconds=raw.duration_s * share),
        })
    return checkpoints


def apply_weather(checkpoints: list[dict], forecasts: dict, load_lb: float,
                  step: float = openmeteo.GRID_STEP) -> None:
    for cp in checkpoints:
        series = forecasts.get(openmeteo.grid_key((cp["lat"], cp["lon"]), step))
        sample = series.sample(cp["eta"]) if series else {
            "wind_mph": None, "gust_mph": None, "rain_in_hr": None, "snow_in_hr": None}
        result = risk.assess(sample["wind_mph"], sample["rain_in_hr"], sample["snow_in_hr"], load_lb)
        cp.update({k: (None if v is None else round(v, 2)) for k, v in sample.items()})
        cp.update({"level": result.level, "label": result.label, "reasons": result.reasons})


def summarize(checkpoints: list[dict], total_miles: float) -> dict:
    """Miles at each risk level.

    Each checkpoint stands for the stretch of road around it, from halfway to
    the previous checkpoint to halfway to the next one.
    """
    miles = [cp["mile"] for cp in checkpoints]
    by_level = [0.0] * len(risk.LEVEL_KEYS)
    unknown = 0.0
    spans = []
    for i, cp in enumerate(checkpoints):
        start = 0.0 if i == 0 else (miles[i - 1] + miles[i]) / 2
        end = total_miles if i == len(checkpoints) - 1 else (miles[i] + miles[i + 1]) / 2
        length = max(0.0, end - start)
        spans.append((start, end, cp["level"]))
        if cp["level"] is None:
            unknown += length
        else:
            by_level[cp["level"]] += length

    known = total_miles - unknown
    weighted = sum(level * m for level, m in enumerate(by_level))
    known_levels = [cp["level"] for cp in checkpoints if cp["level"] is not None]
    return {
        "miles_by_level": {k: round(v, 1) for k, v in zip(risk.LEVEL_KEYS, by_level)},
        "unknown_miles": round(unknown, 1),
        "avg_risk": round(weighted / known, 3) if known > 0 else None,
        "max_level": max(known_levels) if known_levels else None,
        "_spans": spans,
    }


def ranking_key(route: dict) -> tuple:
    """Lower sorts first. Order of preference from the brief, with No Travel
    miles placed ahead of Severe miles because a No Travel stretch cannot be
    driven at all. Routes with no forecast sort after routes with one."""
    m = route["miles_by_level"]
    avg = route["avg_risk"] if route["avg_risk"] is not None else float("inf")
    return (m["no_travel"], m["severe"], m["high"], avg, route["duration_seconds"])


def _why_better(best: dict, other: dict) -> str:
    """The first rule, in order of preference, on which `best` beats `other`."""
    b, o = best["miles_by_level"], other["miles_by_level"]
    for key, name in (("no_travel", "No Travel"), ("severe", "Severe"), ("high", "High")):
        if b[key] != o[key]:
            text = f"{b[key]:.0f} {name} miles versus {o[key]:.0f} on Route {other['id']}"
            if other["duration_seconds"] < best["duration_seconds"]:
                gap = _duration_text(best["duration_seconds"] - other["duration_seconds"])
                text += f", which is {gap} faster"
            return text
    if best["avg_risk"] != other["avg_risk"]:
        return f"lower average risk than Route {other['id']} with the same Severe and High miles"
    if best["duration_seconds"] != other["duration_seconds"]:
        gap = _duration_text(other["duration_seconds"] - best["duration_seconds"])
        return f"{gap} faster than Route {other['id']} at the same weather risk"
    return f"identical to Route {other['id']} on risk and time"


def explain(best: dict, others: list[dict]) -> str:
    """Plain-language reason for the recommendation, one clause per rival route."""
    if not others:
        return "Only one route was available."
    clauses = [_why_better(best, other) for other in sorted(others, key=ranking_key)]
    return f"Route {best['id']}: " + "; ".join(clauses) + "."


def _map_geometry(raw: tomtom.RawRoute, spans: list[tuple]) -> tuple[list, list]:
    """Simplified [lon, lat] line plus index ranges coloured by risk level."""
    total_miles = raw.distance_m / geo.METERS_PER_MILE
    points = geo.simplify(raw.points, total_miles / MAX_MAP_VERTICES)
    cumulative = geo.cumulative_miles(points)
    scale = cumulative[-1] / total_miles if total_miles else 1.0

    segments = []
    last = len(points) - 1
    for start, end, level in spans:
        i = min(bisect_left(cumulative, start * scale), last)
        j = min(bisect_left(cumulative, end * scale), last)
        if segments:
            i = segments[-1]["to"]          # keep the line continuous
        if j > i:
            segments.append({"from": i, "to": j, "level": level})
    if segments:
        segments[-1]["to"] = last
    coords = [[round(lon, 5), round(lat, 5)] for lat, lon in points]
    return coords, segments


def plan_trip(origin: dict, destination: dict, departure: datetime,
              load_lb: float, interval_miles: int, supplied_weather: list[dict] | None = None) -> dict:
    o, d = (origin["lat"], origin["lon"]), (destination["lat"], destination["lon"])
    raw_routes, profile = tomtom.get_routes(o, d, departure, load_lb)

    per_route = [build_checkpoints(r, departure, interval_miles) for r in raw_routes]
    last_arrival = max(cps[-1]["eta"] for cps in per_route)
    checkpoint_points = [(cp["lat"], cp["lon"]) for cps in per_route for cp in cps]
    heat_points, heat_spacing = corridor_points(raw_routes)

    # One weather fetch covers both the checkpoints and the heatmap grid, so
    # forecast cells they have in common are only requested once.
    window_end = max(last_arrival, departure + timedelta(hours=HEATMAP_HOURS))
    longest_miles = max(r.distance_m for r in raw_routes) / geo.METERS_PER_MILE
    step = openmeteo.grid_step_for(longest_miles)        # coarser cells on very long hauls
    forecasts = openmeteo.get_forecasts(checkpoint_points + heat_points, departure, window_end,
                                        step, supplied_weather)
    heatmap = build_heatmap(heat_points, heat_spacing, forecasts, departure, load_lb,
                            HEATMAP_HOURS, step)

    routes = []
    for route_id, raw, checkpoints in zip(ROUTE_IDS, raw_routes, per_route):
        apply_weather(checkpoints, forecasts, load_lb, step)
        total_miles = raw.distance_m / geo.METERS_PER_MILE
        summary = summarize(checkpoints, total_miles)
        coords, segments = _map_geometry(raw, summary.pop("_spans"))
        routes.append({
            "id": route_id,
            "distance_miles": round(total_miles, 1),
            "duration_seconds": round(raw.duration_s),
            "arrival": checkpoints[-1]["eta"],
            **summary,
            "coords": coords,
            "segments": segments,
            "checkpoints": checkpoints,
        })

    ranked = sorted(routes, key=ranking_key)
    for rank, route in enumerate(ranked, start=1):
        route["rank"] = rank
    best = ranked[0]

    advisory = None
    if all(r["miles_by_level"]["no_travel"] > 0 for r in routes):
        advisory = ("Every route crosses No Travel conditions for this load and departure "
                    "time. Consider delaying the trip.")
    elif any(r["unknown_miles"] > 0 for r in routes):
        advisory = "Part of this trip is beyond the available forecast, so some checkpoints have no data."

    return {
        "trip": {
            "origin": origin, "destination": destination, "departure": departure,
            "load_weight_lb": load_lb, "interval_miles": interval_miles, "profile": profile,
        },
        "recommended_route_id": best["id"],
        "recommendation_reason": explain(best, ranked[1:]),
        "advisory": advisory,
        "routes": routes,
        "heatmap": heatmap,
    }

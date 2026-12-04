"""TomTom client: place search (geocoding) and truck routing with alternatives."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import quote

import requests
from django.conf import settings
from django.core.cache import cache

from ..geo import Point, bearing_degrees, haversine_miles, offset_point
from . import ProviderError

BASE = "https://api.tomtom.com"
TIMEOUT = 20
LB_TO_KG = 0.45359237
WANTED_ROUTES = 3
SAME_ROAD_MILES = 3.0          # two routes this close together are on the same road
DUPLICATE_SHARE = 0.85         # sharing this much of its length makes a route a duplicate
# Different routing preferences, tried in order when alternatives come up short.
VARIANTS = [{"routeType": "short"}, {"avoid": "tollRoads"}, {"routeType": "eco"}]


@dataclass
class RawRoute:
    points: list[Point]        # (lat, lon)
    distance_m: float
    duration_s: float


def _get(url: str, params: dict) -> dict:
    if not settings.TOMTOM_API_KEY:
        raise ProviderError("TOMTOM_API_KEY is not set on the server.")
    try:
        resp = requests.get(url, params={**params, "key": settings.TOMTOM_API_KEY}, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise ProviderError("Could not reach the routing service.") from exc
    if resp.status_code != 200:
        try:
            body = resp.json()
            detail = (
                body.get("detailedError", {}).get("message")
                or body.get("error", {}).get("description")
                or body.get("errorText")
            )
        except ValueError:
            detail = None
        raise ProviderError(detail or f"Routing service error ({resp.status_code}).")
    return resp.json()


def search_places(query: str, limit: int = 6) -> list[dict]:
    """Type-ahead place search. Returns [{label, lat, lon}]."""
    data = _get(
        f"{BASE}/search/2/search/{quote(query, safe='')}.json",
        {"typeahead": "true", "limit": limit, "countrySet": settings.GEOCODE_COUNTRIES},
    )
    places = []
    for item in data.get("results", []):
        pos, addr = item.get("position"), item.get("address", {})
        if not pos:
            continue
        label = addr.get("freeformAddress") or ""
        name = item.get("poi", {}).get("name")
        if name:
            label = f"{name}, {label}" if label else name
        places.append({"label": label, "lat": pos["lat"], "lon": pos["lon"]})
    return places


def _route_request(locations: list[Point], departure: datetime, gross_kg: int,
                   alternatives: int, travel_mode: str, extra: dict | None = None) -> list[RawRoute]:
    path = ":".join(f"{lat:.6f},{lon:.6f}" for lat, lon in locations)
    params = {
        "maxAlternatives": alternatives,
        "travelMode": travel_mode,
        "traffic": "true",
        "routeRepresentation": "polyline",
        **(extra or {}),
    }
    if travel_mode == "truck":
        params.update({
            "vehicleWeight": gross_kg,
            "vehicleCommercial": "true",
            # Without a cap the ETA assumes the posted limit (75 mph on some
            # interstates), which a loaded truck does not average.
            "vehicleMaxSpeed": settings.TRUCK_MAX_SPEED_KMH,
        })
    # TomTom rejects departure times in the past; for "leave now" just omit it.
    if departure > datetime.now(timezone.utc):
        params["departAt"] = departure.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    data = _get(f"{BASE}/routing/1/calculateRoute/{path}/json", params)
    routes = []
    for r in data.get("routes", []):
        pts = [(p["latitude"], p["longitude"]) for leg in r.get("legs", []) for p in leg.get("points", [])]
        summary = r.get("summary", {})
        if len(pts) >= 2 and summary.get("lengthInMeters"):
            routes.append(RawRoute(pts, summary["lengthInMeters"], summary["travelTimeInSeconds"]))
    return routes


def _sample(points: list[Point], count: int) -> list[Point]:
    if len(points) <= count:
        return points
    step = (len(points) - 1) / (count - 1)
    return [points[round(i * step)] for i in range(count)]


def shared_fraction(candidate: RawRoute, other: RawRoute) -> float:
    """Share of `candidate` that runs within a few miles of `other`."""
    reference = _sample(other.points, 400)
    probes = _sample(candidate.points, 40)
    near = sum(
        1 for p in probes
        if min(haversine_miles(p, q) for q in reference) <= SAME_ROAD_MILES
    )
    return near / len(probes)


def _is_duplicate(candidate: RawRoute, existing: list[RawRoute]) -> bool:
    """A candidate that mostly follows a road we already have is not a new option."""
    return any(shared_fraction(candidate, r) >= DUPLICATE_SHARE for r in existing)


def _detour_points(origin: Point, destination: Point) -> list[Point]:
    """Via points either side of the straight line, used to force extra options."""
    straight = haversine_miles(origin, destination)
    mid = ((origin[0] + destination[0]) / 2, (origin[1] + destination[1]) / 2)
    brg = bearing_degrees(origin, destination)
    offset = max(5.0, straight * 0.08)
    return [offset_point(mid, (brg + turn) % 360, offset) for turn in (90, 270)]


def get_routes(origin: Point, destination: Point, departure: datetime,
               load_lb: float) -> tuple[list[RawRoute], str]:
    """Up to three distinct routes, fastest first, and the profile used.

    The brief asks for exactly three options, but the API returns "up to" N
    alternatives and usually fewer on long hauls. When it comes up short we
    ask again with different preferences (shorter distance, no toll roads,
    most economical), which gives realistic alternatives. Only if that still
    is not enough do we force a detour through a via point beside the direct line.
    """
    gross_kg = round((load_lb + settings.TRUCK_TARE_LB) * LB_TO_KG)
    # Same trip, hour and weight: reuse the routes (e.g. when only the
    # checkpoint spacing changes).
    cache_key = (f"routes|{origin[0]:.4f},{origin[1]:.4f}|{destination[0]:.4f},{destination[1]:.4f}"
                 f"|{departure.astimezone(timezone.utc):%Y%m%d%H}|{gross_kg}")
    cached = cache.get(cache_key)
    if cached:
        return cached

    profile = "truck"
    try:
        routes = _route_request([origin, destination], departure, gross_kg, WANTED_ROUTES - 1, profile)
    except ProviderError:
        # Truck profile unavailable for this area or key: fall back to car roads.
        profile = "car"
        routes = _route_request([origin, destination], departure, gross_kg, WANTED_ROUTES - 1, profile)
    if not routes:
        raise ProviderError("No drivable route was found between those places.")

    def attempt(locations: list[Point], extra: dict | None) -> list[RawRoute]:
        try:
            return _route_request(locations, departure, gross_kg, 0, profile, extra)
        except ProviderError:
            return []

    def add_distinct(batches: list[list[RawRoute]]) -> None:
        for batch in batches:
            if len(routes) < WANTED_ROUTES and batch and not _is_duplicate(batch[0], routes):
                routes.append(batch[0])

    if len(routes) < WANTED_ROUTES:
        # Ask for every fallback at once (long routes take seconds each), then
        # prefer the preference-based variants over the forced detours.
        vias = _detour_points(origin, destination)
        with ThreadPoolExecutor(max_workers=len(VARIANTS) + len(vias)) as pool:
            variant_jobs = [pool.submit(attempt, [origin, destination], v) for v in VARIANTS]
            detour_jobs = [pool.submit(attempt, [origin, via, destination], None) for via in vias]
            add_distinct([job.result() for job in variant_jobs])
            add_distinct([job.result() for job in detour_jobs])

    routes.sort(key=lambda r: r.duration_s)
    result = (routes[:WANTED_ROUTES], profile)
    cache.set(cache_key, result, settings.ROUTE_CACHE_SECONDS)
    return result

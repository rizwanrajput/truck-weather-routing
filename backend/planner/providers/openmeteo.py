"""Open-Meteo client: hourly wind, rain and snowfall for many points at once.

Units are requested in mph and inches so values line up with the risk table.
Rain and snowfall are "sum of the preceding hour", i.e. already inches per hour.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.core.cache import cache

from ..geo import Point
from . import ProviderError

URL = "https://api.open-meteo.com/v1/forecast"
VARIABLES = ["wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall"]
CHUNK = 100            # locations per HTTP request
TIMEOUT = 25
MAX_PARALLEL = 2       # the free tier rejects bursts of concurrent requests
GRID_STEP = 0.25       # forecasts are requested on a 0.25 degree grid (about 17 miles),
                       # close to the resolution of the underlying weather models
COARSE_GRID_STEP = 0.5 # used for very long trips to stay inside the free request quota
COARSE_ABOVE_MILES = 1200
WINDOW_HOURS = 6       # request windows snap to 6-hour blocks so trips share cache entries
BLOCKED_FLAG = "wx|server-rate-limited"
BLOCKED_SECONDS = 10 * 60


@dataclass
class Series:
    """Hourly forecast for one grid point. Index 0 is `start`."""
    start: datetime
    wind: list[float | None]
    gust: list[float | None]
    rain: list[float | None]   # liquid precipitation, in/hr
    snow: list[float | None]   # snowfall, in/hr

    def _at(self, values: list[float | None], index: int) -> float | None:
        return values[index] if 0 <= index < len(values) else None

    def sample(self, when: datetime) -> dict:
        """Conditions at an arbitrary time.

        Wind is an instantaneous value, so it is interpolated between the two
        surrounding hours. Rain, snow and gusts describe the hour that *ends* at
        each timestamp, so the hour containing `when` is the next timestamp up.
        """
        hours = (when - self.start).total_seconds() / 3600
        lo = int(hours // 1)
        frac = hours - lo
        hi = lo if frac == 0 else lo + 1

        w_lo, w_hi = self._at(self.wind, lo), self._at(self.wind, hi)
        if w_lo is None or w_hi is None:
            wind = w_lo if w_hi is None else w_hi
        else:
            wind = w_lo + (w_hi - w_lo) * frac
        return {
            "wind_mph": wind,
            "gust_mph": self._at(self.gust, hi),
            "rain_in_hr": self._at(self.rain, hi),
            "snow_in_hr": self._at(self.snow, hi),
        }


def grid_step_for(trip_miles: float) -> float:
    return COARSE_GRID_STEP if trip_miles > COARSE_ABOVE_MILES else GRID_STEP


def grid_key(point: Point, step: float = GRID_STEP) -> Point:
    """The forecast cell a point falls in. Nearby points share one forecast."""
    return (round(round(point[0] / step) * step, 2),
            round(round(point[1] / step) * step, 2))


def _window(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """Widen [start, end] outward to whole 6-hour blocks (UTC)."""
    start = start.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    start -= timedelta(hours=start.hour % WINDOW_HOURS)
    end = end.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    if end.hour % WINDOW_HOURS:
        end += timedelta(hours=WINDOW_HOURS - end.hour % WINDOW_HOURS)
    return start, end


def _hour(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:00")


def _parse(block: dict, start: datetime) -> Series:
    hourly = block.get("hourly") or {}
    times = hourly.get("time") or []
    if times:   # trust the timestamps the API actually returned
        start = datetime.fromtimestamp(times[0], tz=timezone.utc)
    rain = hourly.get("rain") or []
    showers = hourly.get("showers") or []
    liquid = []
    for i, r in enumerate(rain):
        s = showers[i] if i < len(showers) else None
        liquid.append(None if r is None else r + (s or 0.0))
    return Series(
        start=start,
        wind=hourly.get("wind_speed_10m") or [],
        gust=hourly.get("wind_gusts_10m") or [],
        rain=liquid,
        snow=hourly.get("snowfall") or [],
    )


class RateLimited(ProviderError):
    """Open-Meteo refused the request because of its per-IP quota."""


class WeatherNeeded(Exception):
    """The server could not get forecasts itself and asks the client to fetch them.

    Open-Meteo's free tier is limited per IP address. Cloud hosts share their
    outbound addresses between many customers, so a hosted API is often over
    the limit through no fault of its own. The browser has its own quota, so
    the API hands it the exact request URLs and scores the data it sends back.
    """

    def __init__(self, requests_: list[dict]):
        super().__init__("Weather must be fetched by the client.")
        self.requests = requests_


def _params(points: list[Point], start: datetime, end: datetime) -> dict:
    return {
        "latitude": ",".join(f"{lat:.2f}" for lat, _ in points),
        "longitude": ",".join(f"{lon:.2f}" for _, lon in points),
        "hourly": ",".join(VARIABLES),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timeformat": "unixtime",
        "timezone": "GMT",
        "start_hour": _hour(start),
        "end_hour": _hour(end),
    }


def _parse_response(data, points: list[Point], start: datetime) -> list[Series]:
    blocks = data if isinstance(data, list) else [data]   # one location returns a bare object
    if len(blocks) != len(points) or not all(isinstance(b, dict) for b in blocks):
        raise ProviderError("Weather service returned an unexpected number of locations.")
    return [_parse(b, start) for b in blocks]


def _fetch_chunk(points: list[Point], start: datetime, end: datetime) -> list[Series]:
    params = _params(points, start, end)
    url = URL
    if settings.OPEN_METEO_API_KEY:          # optional paid plan with higher limits
        url = URL.replace("api.open-meteo.com", "customer-api.open-meteo.com")
        params["apikey"] = settings.OPEN_METEO_API_KEY

    for attempt in range(3):
        try:
            resp = requests.get(url, params=params, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise ProviderError("Could not reach the weather service.") from exc
        if resp.status_code == 200:
            break
        try:
            reason = resp.json().get("reason") or ""
        except ValueError:
            reason = ""
        if "concurrent" in reason.lower() and attempt < 2:
            time.sleep(1.5 * (attempt + 1))  # brief back-off, then try again
            continue
        if resp.status_code == 429 or "limit" in reason.lower():
            raise RateLimited("The weather service is rate limiting requests. "
                              "Please try again in a minute.")
        raise ProviderError(reason or f"Weather service error ({resp.status_code}).")
    return _parse_response(resp.json(), points, start)


def _client_requests(chunks: list[list[Point]], start: datetime, end: datetime) -> list[dict]:
    """The same requests, as URLs a browser can call directly."""
    return [{"url": f"{URL}?{urlencode(_params(chunk, start, end), safe=',:')}",
             "cells": [list(p) for p in chunk]} for chunk in chunks]


def get_forecasts(points: list[Point], start: datetime, end: datetime,
                  step: float = GRID_STEP, supplied: list[dict] | None = None) -> dict[Point, Series]:
    """Hourly series covering `start` to `end` for the forecast cell of each point.

    Results are cached per cell and time window, so repeating a search, routes
    that share a stretch of road, and other trips in the same area and period
    cost no extra weather calls.

    `supplied` is forecast data the client fetched after an earlier
    WeatherNeeded reply: [{"cells": [[lat, lon], ...], "data": <API response>}].
    """
    start, end = _window(start, end)
    window = f"{_hour(start)}|{_hour(end)}"

    wanted = sorted({grid_key(p, step) for p in points})
    cache_keys = {p: f"wx|{p[0]}|{p[1]}|{window}" for p in wanted}
    cached = cache.get_many(cache_keys.values())
    result = {p: cached[k] for p, k in cache_keys.items() if k in cached}
    fresh: dict[str, Series] = {}

    for item in supplied or []:
        cells = [(float(lat), float(lon)) for lat, lon in item.get("cells", [])]
        for cell, series in zip(cells, _parse_response(item.get("data"), cells, start)):
            if cell in cache_keys and cell not in result:
                result[cell] = series
                fresh[cache_keys[cell]] = series

    missing = [p for p in wanted if p not in result]
    if missing:
        chunks = [missing[i:i + CHUNK] for i in range(0, len(missing), CHUNK)]
        relay_allowed = not settings.OPEN_METEO_API_KEY
        if relay_allowed and cache.get(BLOCKED_FLAG):
            raise WeatherNeeded(_client_requests(chunks, start, end))
        try:
            with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(chunks))) as pool:
                fetched = list(pool.map(lambda c: _fetch_chunk(c, start, end), chunks))
        except RateLimited:
            if not relay_allowed:
                raise
            # Remember for a while so later requests skip the doomed attempt.
            cache.set(BLOCKED_FLAG, True, BLOCKED_SECONDS)
            raise WeatherNeeded(_client_requests(chunks, start, end)) from None
        for chunk, series_list in zip(chunks, fetched):
            for point, series in zip(chunk, series_list):
                result[point] = series
                fresh[cache_keys[point]] = series
    if fresh:
        cache.set_many(fresh, settings.WEATHER_CACHE_SECONDS)
    return result

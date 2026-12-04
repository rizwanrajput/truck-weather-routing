from datetime import datetime, timedelta, timezone
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient

from planner import geo, services
from planner.providers import ProviderError, openmeteo
from planner.providers.tomtom import RawRoute

DEPARTURE = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(hours=2)


def straight_route(miles: float, mph: float, lon: float = -100.0) -> RawRoute:
    """A route heading due north for `miles` at a steady `mph`."""
    steps = 200
    lat_span = miles / 69.0
    points = [(35.0 + lat_span * i / steps, lon) for i in range(steps + 1)]
    line_miles = geo.cumulative_miles(points)[-1]
    return RawRoute(points, line_miles * geo.METERS_PER_MILE, line_miles / mph * 3600)


def calm_series(hours: int = 80, **overrides) -> openmeteo.Series:
    data = {"wind": [5.0] * hours, "gust": [8.0] * hours, "rain": [0.0] * hours, "snow": [0.0] * hours}
    data.update(overrides)
    return openmeteo.Series(start=DEPARTURE, **data)


class FakeForecasts(dict):
    """Returns the same series for any grid point."""
    def __init__(self, series):
        super().__init__()
        self.series = series

    def get(self, key, default=None):
        return self.series


class CheckpointTests(SimpleTestCase):
    def test_spacing_and_eta(self):
        route = straight_route(100, 50)
        cps = services.build_checkpoints(route, DEPARTURE, 25)
        self.assertEqual([round(c["mile"]) for c in cps], [0, 25, 50, 75, 100])
        self.assertEqual(cps[0]["eta"], DEPARTURE)
        # 50 miles at 50 mph is one hour in
        self.assertAlmostEqual((cps[2]["eta"] - DEPARTURE).total_seconds(), 3600, delta=5)
        self.assertAlmostEqual((cps[-1]["eta"] - DEPARTURE).total_seconds(), 7200, delta=15)

    def test_weather_is_read_at_the_eta_not_at_departure(self):
        route = straight_route(100, 50)
        cps = services.build_checkpoints(route, DEPARTURE, 50)
        wind = [5.0] * 80
        wind[2] = 60.0                      # gale two hours after departure only
        services.apply_weather(cps, FakeForecasts(calm_series(wind=wind)), 10_000)
        self.assertEqual([c["label"] for c in cps], ["Low", "Low", "No Travel"])


class SummaryTests(SimpleTestCase):
    def test_miles_by_level_split_at_midpoints(self):
        cps = [{"mile": m, "level": lv} for m, lv in [(0, 0), (50, 3), (100, 0)]]
        out = services.summarize(cps, 100)
        self.assertEqual(out["miles_by_level"]["severe"], 50)     # mile 25 to 75
        self.assertEqual(out["miles_by_level"]["low"], 50)
        self.assertEqual(out["avg_risk"], 1.5)
        self.assertEqual(out["max_level"], 3)

    def test_unknown_miles_excluded_from_average(self):
        cps = [{"mile": m, "level": lv} for m, lv in [(0, 2), (100, None)]]
        out = services.summarize(cps, 100)
        self.assertEqual(out["unknown_miles"], 50)
        self.assertEqual(out["avg_risk"], 2.0)


def summary(route_id, no_travel=0, severe=0, high=0, avg=0.0, duration=3600):
    return {"id": route_id, "avg_risk": avg, "duration_seconds": duration,
            "miles_by_level": {"low": 0, "moderate": 0, "high": high, "severe": severe,
                               "no_travel": no_travel}}


class RankingTests(SimpleTestCase):
    def best(self, *routes):
        return min(routes, key=services.ranking_key)["id"]

    def test_fewest_severe_miles_beats_everything_below(self):
        a = summary("A", severe=10, high=0, avg=0.1, duration=1000)
        b = summary("B", severe=5, high=90, avg=2.0, duration=9000)
        self.assertEqual(self.best(a, b), "B")

    def test_then_fewest_high_miles(self):
        a = summary("A", severe=5, high=20, avg=0.1, duration=1000)
        b = summary("B", severe=5, high=10, avg=2.0, duration=9000)
        self.assertEqual(self.best(a, b), "B")

    def test_then_lowest_average_risk(self):
        a = summary("A", avg=0.6, duration=1000)
        b = summary("B", avg=0.4, duration=9000)
        self.assertEqual(self.best(a, b), "B")

    def test_then_shortest_time(self):
        a = summary("A", avg=0.4, duration=5000)
        b = summary("B", avg=0.4, duration=4000)
        self.assertEqual(self.best(a, b), "B")

    def test_no_travel_ranks_last(self):
        a = summary("A", no_travel=1, duration=1000)
        b = summary("B", severe=200, high=200, avg=3.0, duration=9000)
        self.assertEqual(self.best(a, b), "B")

    def test_explanation_names_the_deciding_rule(self):
        a = summary("A", severe=40, duration=1000)
        b = summary("B", severe=0, duration=2800)
        text = services.explain(b, [a])
        self.assertIn("0 Severe miles versus 40 on Route A", text)
        self.assertIn("30 min faster", text)


class PlanEndpointTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.payload = {
            "origin": {"label": "Start", "lat": 35.0, "lon": -100.0},
            "destination": {"label": "End", "lat": 37.9, "lon": -100.0},
            "departure": DEPARTURE.isoformat(),
            "load_weight_lb": 42000,
            "interval_miles": 25,
        }

    def fake_weather(self, points, start, end, step=openmeteo.GRID_STEP, supplied=None):
        """Windy (40 mph) west of -100.5 longitude, calm elsewhere."""
        out = {}
        for p in points:
            key = openmeteo.grid_key(p, step)
            windy = key[1] < -100.5
            out[key] = openmeteo.Series(
                start=start.replace(minute=0, second=0, microsecond=0),
                wind=[40.0 if windy else 5.0] * 120, gust=[10.0] * 120,
                rain=[0.0] * 120, snow=[0.0] * 120)
        return out

    def test_full_plan(self):
        routes = [straight_route(200, 60, lon=-101.0),     # fastest but windy
                  straight_route(200, 50, lon=-100.0),
                  straight_route(200, 40, lon=-99.0)]
        with mock.patch("planner.services.tomtom.get_routes", return_value=(routes, "truck")), \
             mock.patch("planner.providers.openmeteo.get_forecasts", side_effect=self.fake_weather):
            resp = self.client.post("/api/plan/", self.payload, format="json")
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()

        self.assertEqual([r["id"] for r in body["routes"]], ["A", "B", "C"])
        windy = body["routes"][0]
        # 40 mph with a 42,000 lb load is upgraded from High to Severe
        self.assertEqual(windy["max_level"], 3)
        self.assertAlmostEqual(windy["miles_by_level"]["severe"], 200, delta=1)
        self.assertEqual(body["recommended_route_id"], "B")       # calm, and faster than C
        self.assertEqual(body["routes"][1]["rank"], 1)
        self.assertIn("Severe", body["recommendation_reason"])

        cps = body["routes"][1]["checkpoints"]
        self.assertEqual(len(cps), 9)
        self.assertEqual(cps[0]["label"], "Low")
        segs = body["routes"][0]["segments"]
        self.assertEqual(segs[0]["from"], 0)
        self.assertEqual(segs[-1]["to"], len(body["routes"][0]["coords"]) - 1)

        heat = body["heatmap"]
        self.assertEqual(heat["hours"], 48)
        self.assertEqual(len(heat["points"]), len(heat["levels"]))
        self.assertEqual(len(heat["levels"][0]), 49)
        self.assertIn(3, {lv for row in heat["levels"] for lv in row})

    def test_weather_relay_round_trip(self):
        """Rate-limited server: first reply lists URLs, second call scores client data."""
        routes = [straight_route(60, 60, lon=-101.0), straight_route(60, 50, lon=-100.0),
                  straight_route(60, 40, lon=-99.0)]
        limited = mock.Mock(status_code=429)
        limited.json.return_value = {"error": True, "reason": "Daily API request limit exceeded."}
        with mock.patch("planner.services.tomtom.get_routes", return_value=(routes, "truck")), \
             mock.patch("planner.providers.openmeteo.requests.get", return_value=limited):
            first = self.client.post("/api/plan/", self.payload, format="json").json()
            self.assertEqual(list(first), ["weather_requests"])

            weather = []
            for request in first["weather_requests"]:
                start = int(DEPARTURE.timestamp()) // 21600 * 21600
                block = {"hourly": {"time": [start + 3600 * i for i in range(80)],
                                    "wind_speed_10m": [47.0] * 80, "wind_gusts_10m": [55.0] * 80,
                                    "rain": [0.0] * 80, "showers": [0.0] * 80, "snowfall": [0.0] * 80}}
                weather.append({"cells": request["cells"], "data": [block] * len(request["cells"])})
            second = self.client.post("/api/plan/", {**self.payload, "weather": weather}, format="json")

        self.assertEqual(second.status_code, 200, second.content)
        body = second.json()
        # 47 mph with a 42,000 lb load is No Travel everywhere
        self.assertEqual({r["max_level"] for r in body["routes"]}, {4})
        self.assertIn("No Travel", body["advisory"])

    def test_validation_errors(self):
        bad = {**self.payload, "interval_miles": 30}
        self.assertEqual(self.client.post("/api/plan/", bad, format="json").status_code, 400)
        past = {**self.payload, "departure": (DEPARTURE - timedelta(days=2)).isoformat()}
        self.assertEqual(self.client.post("/api/plan/", past, format="json").status_code, 400)
        same = {**self.payload, "destination": self.payload["origin"]}
        self.assertEqual(self.client.post("/api/plan/", same, format="json").status_code, 400)

    def test_provider_failure_returns_502(self):
        with mock.patch("planner.services.tomtom.get_routes", side_effect=ProviderError("boom")):
            resp = self.client.post("/api/plan/", self.payload, format="json")
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(resp.json()["detail"], "boom")


class OpenMeteoParsingTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_fetch_parses_and_caches(self):
        start = DEPARTURE
        payload = [{"hourly": {"time": [int(start.timestamp()) + 3600 * i for i in range(3)],
                               "wind_speed_10m": [10, 20, 30], "wind_gusts_10m": [15, 25, 35],
                               "rain": [0.0, 0.1, 0.2], "showers": [0.0, 0.05, None],
                               "snowfall": [0, 0, 1.5]}}]
        response = mock.Mock(status_code=200)
        response.json.return_value = payload
        with mock.patch("planner.providers.openmeteo.requests.get", return_value=response) as get:
            first = openmeteo.get_forecasts([(35.04, -100.01)], start, start + timedelta(hours=2))
            openmeteo.get_forecasts([(35.0, -100.0)], start, start + timedelta(hours=2))
        self.assertEqual(get.call_count, 1)                       # second call served from cache
        params = get.call_args.kwargs["params"]
        self.assertEqual((params["wind_speed_unit"], params["precipitation_unit"]), ("mph", "inch"))

        series = first[(35.0, -100.0)]
        sample = series.sample(start + timedelta(minutes=30))
        self.assertAlmostEqual(sample["wind_mph"], 15)            # interpolated
        self.assertAlmostEqual(sample["rain_in_hr"], 0.15)        # rain + showers for that hour
        self.assertIsNone(series.sample(start + timedelta(hours=9))["wind_mph"])


class ForecastGridTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_nearby_points_share_a_forecast_cell(self):
        self.assertEqual(openmeteo.grid_key((39.74, -104.98)), (39.75, -105.0))
        self.assertEqual(openmeteo.grid_key((39.70, -105.05)), (39.75, -105.0))
        self.assertNotEqual(openmeteo.grid_key((39.74, -104.98)), openmeteo.grid_key((40.0, -104.98)))

    def test_window_snaps_to_six_hour_blocks(self):
        start = datetime(2026, 12, 8, 14, 20, tzinfo=timezone.utc)
        end = datetime(2026, 12, 9, 3, 5, tzinfo=timezone.utc)
        self.assertEqual(openmeteo._window(start, end),
                         (datetime(2026, 12, 8, 12, tzinfo=timezone.utc),
                          datetime(2026, 12, 9, 6, tzinfo=timezone.utc)))

    def limited(self):
        response = mock.Mock(status_code=429)
        response.json.return_value = {"error": True, "reason": "Daily API request limit exceeded."}
        return mock.patch("planner.providers.openmeteo.requests.get", return_value=response)

    def test_rate_limited_server_asks_the_client_to_fetch(self):
        with self.limited() as get:
            with self.assertRaises(openmeteo.WeatherNeeded) as caught:
                openmeteo.get_forecasts([(35.0, -100.0), (36.0, -100.0)], DEPARTURE, DEPARTURE + timedelta(hours=2))
            request = caught.exception.requests[0]
            self.assertEqual(request["cells"], [[35.0, -100.0], [36.0, -100.0]])
            self.assertIn("latitude=35.00,36.00", request["url"])
            self.assertIn("wind_speed_unit=mph", request["url"])
            # the server remembers it is blocked and does not try again straight away
            with self.assertRaises(openmeteo.WeatherNeeded):
                openmeteo.get_forecasts([(35.0, -100.0)], DEPARTURE, DEPARTURE + timedelta(hours=2))
            self.assertEqual(get.call_count, 1)

    @override_settings(OPEN_METEO_API_KEY="paid-key")
    def test_rate_limit_with_an_api_key_is_a_plain_error(self):
        with self.limited():
            with self.assertRaisesMessage(ProviderError, "try again in a minute"):
                openmeteo.get_forecasts([(35.0, -100.0)], DEPARTURE, DEPARTURE + timedelta(hours=2))

    def test_client_supplied_forecasts_are_used_and_cached(self):
        hours = [int(DEPARTURE.timestamp()) + 3600 * i for i in range(3)]
        block = {"hourly": {"time": hours, "wind_speed_10m": [50, 50, 50], "wind_gusts_10m": [60, 60, 60],
                            "rain": [0, 0, 0], "showers": [0, 0, 0], "snowfall": [0, 0, 0]}}
        supplied = [{"cells": [[35.0, -100.0], [36.0, -100.0]], "data": [block, block]}]
        with mock.patch("planner.providers.openmeteo.requests.get") as get:
            first = openmeteo.get_forecasts([(35.0, -100.0), (36.0, -100.0)], DEPARTURE,
                                            DEPARTURE + timedelta(hours=2), supplied=supplied)
            again = openmeteo.get_forecasts([(35.0, -100.0)], DEPARTURE, DEPARTURE + timedelta(hours=2))
        get.assert_not_called()
        self.assertEqual(first[(36.0, -100.0)].sample(DEPARTURE)["wind_mph"], 50)
        self.assertEqual(again[(35.0, -100.0)].wind, [50, 50, 50])

    def test_bad_client_data_is_rejected(self):
        supplied = [{"cells": [[35.0, -100.0], [36.0, -100.0]], "data": [{"hourly": {}}]}]
        with self.assertRaises(ProviderError):
            openmeteo.get_forecasts([(35.0, -100.0)], DEPARTURE, DEPARTURE + timedelta(hours=2),
                                    supplied=supplied)

    def test_long_trip_stays_within_the_free_weather_quota(self):
        """Chicago to Dallas at 10-mile spacing must need well under 600 cells."""
        def diagonal(bulge):
            pts = [(41.88 + (32.78 - 41.88) * i / 400 + bulge * (1 - abs(i - 200) / 200),
                    -87.63 + (-96.80 + 87.63) * i / 400) for i in range(401)]
            miles = geo.cumulative_miles(pts)[-1]
            return RawRoute(pts, miles * geo.METERS_PER_MILE, miles / 55 * 3600)
        routes = [diagonal(0), diagonal(1.5), diagonal(-1.5)]
        points = [(c["lat"], c["lon"]) for r in routes for c in services.build_checkpoints(r, DEPARTURE, 10)]
        points += services.corridor_points(routes)[0]
        cells = {openmeteo.grid_key(p) for p in points}
        self.assertLess(len(cells), 400)

    def test_coast_to_coast_uses_coarser_cells(self):
        def line(bulge):
            pts = [(34.05 + (40.71 - 34.05) * i / 800 + bulge * (1 - abs(i - 400) / 400),
                    -118.24 + (-74.0 + 118.24) * i / 800) for i in range(801)]
            miles = geo.cumulative_miles(pts)[-1]
            return RawRoute(pts, miles * geo.METERS_PER_MILE, miles / 55 * 3600)
        routes = [line(0), line(3), line(-3)]
        longest = max(r.distance_m for r in routes) / geo.METERS_PER_MILE
        step = openmeteo.grid_step_for(longest)
        self.assertEqual(step, openmeteo.COARSE_GRID_STEP)
        points = [(c["lat"], c["lon"]) for r in routes for c in services.build_checkpoints(r, DEPARTURE, 10)]
        points += services.corridor_points(routes)[0]
        self.assertLess(len({openmeteo.grid_key(p, step) for p in points}), 450)

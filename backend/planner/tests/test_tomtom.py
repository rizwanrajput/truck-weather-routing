from datetime import datetime, timedelta, timezone
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from planner.providers import ProviderError, tomtom
from planner.providers.tomtom import RawRoute

DEPARTURE = datetime.now(timezone.utc) + timedelta(hours=2)
ORIGIN, DESTINATION = (35.0, -100.0), (38.0, -100.0)


def route(lon_shift: float, hours: float) -> RawRoute:
    """Northbound route that bows `lon_shift` degrees sideways in the middle."""
    points = [(35.0 + 3.0 * i / 100, -100.0 + lon_shift * (1 - abs(i - 50) / 50)) for i in range(101)]
    return RawRoute(points, 330_000, hours * 3600)


@override_settings(TOMTOM_API_KEY="test")
class RouteSelectionTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_same_road_counts_as_duplicate(self):
        self.assertTrue(tomtom._is_duplicate(route(0.01, 5.2), [route(0.0, 5.0)]))
        self.assertFalse(tomtom._is_duplicate(route(1.0, 5.2), [route(0.0, 5.0)]))

    def test_three_alternatives_need_no_extra_requests(self):
        answer = [route(0.0, 5), route(1.0, 6), route(-1.0, 7)]
        with mock.patch.object(tomtom, "_route_request", return_value=answer) as request:
            routes, profile = tomtom.get_routes(ORIGIN, DESTINATION, DEPARTURE, 40_000)
        self.assertEqual((len(routes), profile, request.call_count), (3, "truck", 1))

    def test_repeat_request_is_served_from_cache(self):
        answer = [route(0.0, 5), route(1.0, 6), route(-1.0, 7)]
        with mock.patch.object(tomtom, "_route_request", return_value=answer) as request:
            tomtom.get_routes(ORIGIN, DESTINATION, DEPARTURE, 40_000)
            tomtom.get_routes(ORIGIN, DESTINATION, DEPARTURE, 40_000)
            tomtom.get_routes(ORIGIN, DESTINATION, DEPARTURE, 20_000)     # different weight
        self.assertEqual(request.call_count, 2)

    def test_short_list_is_filled_with_distinct_variants(self):
        def fake(locations, departure, gross_kg, alternatives, mode, extra=None):
            if alternatives:                      # main request finds a single route
                return [route(0.0, 5)]
            if extra == {"routeType": "short"}:   # same road again: must be ignored
                return [route(0.02, 5.5)]
            if extra == {"avoid": "tollRoads"}:
                return [route(1.0, 6)]
            if extra == {"routeType": "eco"}:
                return [route(-1.0, 4)]
            return [route(2.0, 9)]                # via-point detour: asked for, but not needed

        with mock.patch.object(tomtom, "_route_request", side_effect=fake):
            routes, _ = tomtom.get_routes(ORIGIN, DESTINATION, DEPARTURE, 40_000)
        self.assertEqual([r.duration_s / 3600 for r in routes], [4, 5, 6])    # fastest first

    def test_falls_back_to_car_profile_then_detours(self):
        def fake(locations, departure, gross_kg, alternatives, mode, extra=None):
            if mode == "truck":
                raise ProviderError("truck not available")
            if len(locations) == 3:               # via-point detour
                side = 1.0 if locations[1][1] > -100 else -1.0
                return [route(side, 6 + side)]
            return [route(0.0, 5)]                # every preference gives the same road

        with mock.patch.object(tomtom, "_route_request", side_effect=fake):
            routes, profile = tomtom.get_routes(ORIGIN, DESTINATION, DEPARTURE, 40_000)
        self.assertEqual((len(routes), profile), (3, "car"))

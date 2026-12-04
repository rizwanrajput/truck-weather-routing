from django.test import SimpleTestCase

from planner import risk
from planner.risk import HIGH, LOW, MODERATE, NO_TRAVEL, SEVERE


class WindTests(SimpleTestCase):
    def test_bands(self):
        cases = [(0, LOW), (24.9, LOW), (25, MODERATE), (34.9, MODERATE), (35, HIGH),
                 (44.9, HIGH), (45, SEVERE), (54.9, SEVERE), (55, NO_TRAVEL), (80, NO_TRAVEL)]
        for mph, expected in cases:
            self.assertEqual(risk.wind_level(mph), expected, mph)


class RainSnowTests(SimpleTestCase):
    def test_rain_bands(self):
        cases = [(0, LOW), (0.09, LOW), (0.10, MODERATE), (0.25, MODERATE), (0.26, HIGH),
                 (0.50, HIGH), (0.51, SEVERE), (1.00, SEVERE), (1.01, NO_TRAVEL)]
        for value, expected in cases:
            self.assertEqual(risk.rain_level(value), expected, value)

    def test_snow_bands(self):
        cases = [(0, LOW), (0.49, LOW), (0.5, MODERATE), (1.0, MODERATE), (1.1, HIGH),
                 (2.0, HIGH), (2.1, SEVERE), (3.0, SEVERE), (3.1, NO_TRAVEL)]
        for value, expected in cases:
            self.assertEqual(risk.snow_level(value), expected, value)


class LoadRuleTests(SimpleTestCase):
    def test_55_mph_is_no_travel_for_any_load(self):
        self.assertEqual(risk.assess(55, 0, 0, 0).level, NO_TRAVEL)
        self.assertEqual(risk.assess(60, 0, 0, 5_000).level, NO_TRAVEL)

    def test_45_to_54_mph_depends_on_30k_load(self):
        self.assertEqual(risk.assess(50, 0, 0, 30_000).level, SEVERE)      # not over 30k
        self.assertEqual(risk.assess(50, 0, 0, 30_001).level, NO_TRAVEL)

    def test_35_to_44_mph_depends_on_40k_load(self):
        self.assertEqual(risk.assess(40, 0, 0, 40_000).level, HIGH)        # not over 40k
        self.assertEqual(risk.assess(40, 0, 0, 40_001).level, SEVERE)

    def test_load_does_not_change_lighter_wind(self):
        self.assertEqual(risk.assess(30, 0, 0, 80_000).level, MODERATE)


class AssessTests(SimpleTestCase):
    def test_worst_condition_wins(self):
        result = risk.assess(wind_mph=10, rain_in_hr=0.3, snow_in_hr=2.5, load_lb=20_000)
        self.assertEqual(result.level, SEVERE)
        self.assertEqual(result.label, "Severe")
        self.assertEqual(len(result.reasons), 2)       # rain and snow, not calm wind

    def test_calm_weather_is_low_with_no_reasons(self):
        result = risk.assess(5, 0, 0, 45_000)
        self.assertEqual((result.level, result.reasons), (LOW, []))

    def test_missing_forecast(self):
        result = risk.assess(None, None, None, 10_000)
        self.assertIsNone(result.level)
        self.assertEqual(result.label, "No data")
        self.assertIsNone(risk.quick_level(None, 0, 0, 10_000))

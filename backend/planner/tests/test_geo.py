from django.test import SimpleTestCase

from planner import geo


class GeoTests(SimpleTestCase):
    def test_haversine_known_distance(self):
        # one degree of latitude is about 69.09 miles anywhere on Earth
        self.assertAlmostEqual(geo.haversine_miles((40.0, -100.0), (41.0, -100.0)), 69.09, delta=0.05)
        self.assertEqual(geo.haversine_miles((40.0, -100.0), (40.0, -100.0)), 0)

    def test_checkpoint_miles_include_start_and_destination(self):
        self.assertEqual(geo.checkpoint_miles(60, 25), [0, 25, 50, 60])
        self.assertEqual(geo.checkpoint_miles(50, 25), [0, 25, 50])
        self.assertEqual(geo.checkpoint_miles(7, 10), [0, 7])
        self.assertEqual(geo.checkpoint_miles(100.4, 50), [0, 50, 100.4])   # no marker 0.4 mi from the end

    def test_point_at_mile_interpolates(self):
        line = [(40.0, -100.0), (41.0, -100.0)]
        cumulative = geo.cumulative_miles(line)
        lat, lon = geo.point_at_mile(line, cumulative, cumulative[-1] / 2)
        self.assertAlmostEqual(lat, 40.5, places=3)
        self.assertEqual(lon, -100.0)
        self.assertEqual(geo.point_at_mile(line, cumulative, 9999), line[-1])

    def test_simplify_keeps_ends(self):
        line = [(40 + i * 0.001, -100.0) for i in range(500)]
        out = geo.simplify(line, 1.0)
        self.assertEqual((out[0], out[-1]), (line[0], line[-1]))
        self.assertLess(len(out), 50)

    def test_offset_point_distance(self):
        start = (35.0, -97.0)
        end = geo.offset_point(start, 90, 100)
        self.assertAlmostEqual(geo.haversine_miles(start, end), 100, delta=0.5)

from unittest import TestCase

import numpy as np

from fuelroute.services.geo import (
    decode_polyline,
    distance_miles,
    is_in_usa,
    nearest_points,
    simplify,
    thin,
    unit_vectors,
)
from fuelroute.services.names import place_key, state_code


class GeoTests(TestCase):
    def test_decodes_the_documented_polyline_example(self):
        points = decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", precision=5)
        np.testing.assert_allclose(points, [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]])

    def test_distance_new_york_to_los_angeles(self):
        miles = distance_miles(np.array([40.7128, -74.006]), np.array([34.0522, -118.2437]))
        self.assertAlmostEqual(float(miles), 2446, delta=3)

    def test_usa_boundary(self):
        inside = [(40.7128, -74.006), (42.3314, -83.0458), (21.3069, -157.8583), (61.2, -149.9)]
        outside = [(43.65, -79.38), (32.51, -117.0382), (31.69, -106.4245), (51.5, -0.12)]
        self.assertTrue(all(is_in_usa(*point) for point in inside))
        self.assertFalse(any(is_in_usa(*point) for point in outside))

    def test_simplify_drops_collinear_points_and_keeps_corners(self):
        line = np.array([[40.0, -90.0], [40.0, -89.5], [40.0, -89.0], [41.0, -89.0]])
        self.assertEqual(simplify(line, 0.03).tolist(), [True, False, True, True])

    def test_piers_and_small_islands_count_as_usa(self):
        navy_pier, santa_monica_pier = (41.8917, -87.6043), (34.0083, -118.4987)
        alcatraz = (37.8267, -122.4230)
        for point in (navy_pier, santa_monica_pier, alcatraz):
            self.assertTrue(is_in_usa(*point), point)

    def test_the_coast_tolerance_does_not_move_the_land_borders(self):
        windsor, juarez, tijuana = (42.3149, -83.0364), (31.7390, -106.4870), (32.5330, -117.0190)
        niagara_falls_on, vancouver = (43.0896, -79.0849), (49.2827, -123.1207)
        for point in (windsor, juarez, tijuana, niagara_falls_on, vancouver):
            self.assertFalse(is_in_usa(*point), point)

    def test_simplify_handles_short_and_closed_lines(self):
        self.assertEqual(simplify(np.zeros((1, 2)), 0.03).tolist(), [True])
        loop = np.array([[40.0, -90.0], [40.1, -90.0], [40.0, -90.0]])
        self.assertEqual(simplify(loop, 0.03).tolist(), [True] * 3)

    def test_an_empty_polyline_has_no_points(self):
        self.assertEqual(decode_polyline("").shape, (0, 2))

    def test_nearest_points_agrees_with_the_exact_distance(self):
        rng = np.random.default_rng(5)
        some = np.column_stack((rng.uniform(39, 41, 40), rng.uniform(-91, -89, 40)))
        others = np.column_stack((rng.uniform(39, 41, 300), rng.uniform(-91, -89, 300)))
        exact = distance_miles(some[:, None], others[None])
        nearest, miles = nearest_points(unit_vectors(some), unit_vectors(others))
        self.assertEqual(nearest.tolist(), exact.argmin(axis=1).tolist())
        np.testing.assert_allclose(miles, exact.min(axis=1), atol=1e-3)
        self.assertEqual(len(nearest_points(np.empty((0, 3)), unit_vectors(others))[0]), 0)

    def test_simplify_gives_the_textbook_answer(self):
        def textbook(xy, tolerance, first, last, keep):
            if last - first < 2:
                return
            line = xy[last] - xy[first]
            offsets = xy[first + 1 : last] - xy[first]
            t = np.clip(offsets @ line / max(line @ line, 1e-300), 0, 1)
            gaps = np.hypot(*(offsets - t[:, None] * line).T)
            if gaps.max() > tolerance:
                middle = first + 1 + int(gaps.argmax())
                keep[middle] = True
                textbook(xy, tolerance, first, middle, keep)
                textbook(xy, tolerance, middle, last, keep)

        rng = np.random.default_rng(11)
        for _ in range(50):
            points = [40, -90] + np.cumsum(rng.normal(0, 0.002, (rng.integers(2, 400), 2)), axis=0)
            scale = [69.0, 69.0 * np.cos(np.radians(points[:, 0].mean()))]
            expected = np.zeros(len(points), dtype=bool)
            expected[[0, -1]] = True
            textbook(points * scale, 0.1, 0, len(points) - 1, expected)
            self.assertEqual(simplify(points, 0.1).tolist(), expected.tolist())

    def test_thin_keeps_both_ends(self):
        miles = np.linspace(0, 10, 1001)
        _, kept = thin(np.zeros((1001, 2)), miles, 1.0)
        self.assertEqual((kept[0], kept[-1]), (0, 10))
        self.assertLessEqual(len(kept), 12)


class NameTests(TestCase):
    def test_place_key_ignores_spelling_variants(self):
        for name in ("St. Louis", "Saint Louis", "ST LOUIS"):
            self.assertEqual(place_key(name), "saintlouis")

    def test_state_code(self):
        self.assertEqual(state_code(" New  York "), "NY")
        self.assertEqual(state_code("tx"), "TX")
        self.assertIsNone(state_code("ON"))

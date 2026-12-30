import numpy as np
from django.test import TestCase

from fuelroute.services.stations import StationIndex, get_station_index

from .helpers import START, station, station_index, straight_route


class StationIndexTests(TestCase):
    def test_finds_stations_inside_the_corridor_in_driving_order(self):
        degrees_per_mile = 1 / (69.1 * np.cos(np.radians(33)))
        index = StationIndex(
            [
                station(1, 200, 3),
                station(2, 100, 3, START.longitude + 7 * degrees_per_mile),
                station(3, 100, 3, START.longitude + 9 * degrees_per_mile),
                station(4, 320, 3),
            ]
        )
        found = index.along(straight_route(300), corridor_miles=8)
        self.assertEqual(found.rows.tolist(), [1, 0])
        np.testing.assert_allclose(found.route_miles, [100, 200], atol=0.5)
        np.testing.assert_allclose(found.offsets, [7, 0], atol=0.3)

    def test_finds_nothing_on_an_empty_route(self):
        found = station_index((900, 3)).along(straight_route(100), corridor_miles=8)
        self.assertEqual(len(found.rows), 0)

    def test_the_grid_never_hides_a_station(self):
        rng = np.random.default_rng(3)
        stations = [
            station(i, mile, 3, START.longitude + shift)
            for i, (mile, shift) in enumerate(
                zip(rng.uniform(0, 400, 400), rng.uniform(-0.4, 0.4, 400), strict=True)
            )
        ]
        found = StationIndex(stations).along(straight_route(400), corridor_miles=8)
        miles_off = [
            abs(s.longitude - START.longitude) * 69.0935 * np.cos(np.radians(s.latitude))
            for s in stations
        ]
        surely_inside = {i for i, miles in enumerate(miles_off) if miles < 7.95}
        surely_outside = {i for i, miles in enumerate(miles_off) if miles > 8.05}
        self.assertLessEqual(surely_inside, set(found.rows.tolist()))
        self.assertFalse(surely_outside & set(found.rows.tolist()))

    def test_nearest(self):
        row, miles = station_index((50, 3), (20, 3)).nearest(START.point)
        self.assertEqual(row, 1)
        self.assertAlmostEqual(miles, 20, delta=0.1)

    def test_is_built_once_per_price_import(self):
        station(1, 10, 3).save()
        first = get_station_index(901)
        with self.assertNumQueries(0):
            self.assertIs(get_station_index(901), first)
        with self.assertNumQueries(1):
            self.assertIsNot(get_station_index(902), first)

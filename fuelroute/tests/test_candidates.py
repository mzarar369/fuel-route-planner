from django.test import SimpleTestCase, override_settings

from fuelroute.exceptions import OutOfRangeError
from fuelroute.services.candidates import find_candidates

from .helpers import START, station_index, straight_route


class CandidateTests(SimpleTestCase):
    def find(self, stations, trip, start_miles=0):
        return find_candidates(
            straight_route(trip), START.point, station_index(*stations), start_miles
        )

    def test_empty_tank_may_first_stop_anywhere_near_the_start(self):
        found = self.find([(0, 3), (16, 2.7), (200, 3)], 300)
        self.assertEqual((found.first_stop_limit, found.warnings), (50, []))
        self.assertEqual(found.route_miles.round().tolist(), [0, 16, 200])

    def test_enough_starting_fuel_needs_no_special_first_stop(self):
        found = self.find([(45, 3), (520, 3)], 600, start_miles=500)
        self.assertEqual((found.first_stop_limit, found.warnings), (0, []))

    def test_too_little_starting_fuel_gives_a_warning(self):
        found = self.find([(45, 3)], 300, start_miles=10)
        self.assertEqual(found.first_stop_limit, 50)
        self.assertIn("lasts 10 miles", found.warnings[0])

    def test_a_distant_first_station_gives_a_warning(self):
        found = self.find([(300, 3), (700, 3)], 900)
        self.assertAlmostEqual(found.first_stop_limit, 350, delta=1)
        self.assertIn("300 miles into this route", found.warnings[0])

    def test_first_stop_limit_never_exceeds_the_range(self):
        self.assertEqual(self.find([(480, 3)], 600).first_stop_limit, 500)

    def test_a_first_station_beyond_the_range_is_left_to_the_optimizer(self):
        self.assertEqual(self.find([(600, 3)], 700).first_stop_limit, 0)

    def test_without_a_station_on_the_route_the_nearest_one_sets_the_price(self):
        found = self.find([(-100, 3), (-140, 2)], 200)
        self.assertEqual((found.rows.tolist(), found.route_miles.tolist()), ([0], [0]))
        self.assertAlmostEqual(found.offsets[0], 100, delta=1)
        self.assertIn("nearest one, 100 miles", found.warnings[0])

    def test_a_station_too_far_away_is_not_used(self):
        with self.assertRaisesMessage(OutOfRangeError, "within 150 miles"):
            self.find([(-2500, 3)], 200)

    @override_settings(NEAREST_STATION_LIMIT_MILES=50)
    def test_the_distance_limit_is_a_setting(self):
        with self.assertRaises(OutOfRangeError):
            self.find([(-100, 3)], 200)

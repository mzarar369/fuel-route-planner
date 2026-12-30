from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from fuelroute.exceptions import LocationError, OutOfRangeError, UpstreamError
from fuelroute.models import FuelPriceImport, Place
from fuelroute.services.planner import _build_plan, plan_trip
from fuelroute.services.stations import get_station_index

from .helpers import START, latitude_at, station, station_index, straight_route


class BuildPlanTests(SimpleTestCase):
    """The trips from the code audit, plus the everyday cases around them."""

    def plan(self, stations, trip, gallons=0.0):
        return _build_plan(straight_route(trip), START, station_index(*stations), gallons)

    def summary(self, plan):
        return [(stop["station_id"], round(stop["gallons"], 1)) for stop in plan["fuel_stops"]]

    def test_full_tank_uses_a_station_early_on_the_route(self):
        plan = self.plan([(45, 3), (520, 3)], 600, gallons=50.0)
        self.assertAlmostEqual(plan["fuel"]["total_cost_usd"], 30, delta=0.1)

    def test_full_tank_does_not_skip_a_cheap_early_station(self):
        plan = self.plan([(45, 2), (400, 4)], 700, gallons=50.0)
        self.assertEqual(self.summary(plan), [(1, 4.5), (2, 15.5)])
        self.assertAlmostEqual(plan["fuel"]["total_cost_usd"], 71, delta=0.1)

    def test_a_distant_first_station_does_not_shorten_the_range(self):
        plan = self.plan([(300, 3), (700, 3)], 900)
        self.assertAlmostEqual(plan["fuel"]["total_cost_usd"], 270, delta=0.1)
        self.assertAlmostEqual(plan["fuel"]["before_first_stop"]["gallons"], 30, delta=0.1)
        self.assertTrue(all(stop["gallons"] <= 50 for stop in plan["fuel_stops"]))

    def test_empty_tank_prefers_a_cheaper_station_just_down_the_road(self):
        plan = self.plan([(0, 2.9), (16, 2.7)], 240)
        self.assertEqual([stop["station_id"] for stop in plan["fuel_stops"]], [2])

    def test_every_mile_is_paid_for_and_costs_add_up(self):
        plan = self.plan([(10, 3.1), (300, 2.9), (650, 3.3)], 1000)
        fuel, stops = plan["fuel"], plan["fuel_stops"]
        self.assertEqual(fuel["gallons_purchased"], fuel["gallons_used"])
        parts = [fuel["before_first_stop"]["cost_usd"], *(stop["cost_usd"] for stop in stops)]
        self.assertEqual(fuel["total_cost_usd"], round(sum(parts), 2))

    def test_enough_fuel_for_the_whole_trip_needs_no_station_at_all(self):
        plan = self.plan([(-2500, 3)], 120, gallons=50.0)
        self.assertEqual((plan["fuel"]["total_cost_usd"], plan["fuel_stops"]), (0, []))
        self.assertIsNone(plan["fuel"]["average_price_per_gallon"])
        self.assertEqual(plan["warnings"], [])

    def test_impossible_gap(self):
        with self.assertRaises(OutOfRangeError):
            self.plan([(600, 3)], 900)


class PlanTripTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for name, mile in (("Alpha", 0), ("Omega", 300)):
            Place.objects.create(
                key=name.lower(), name=name, state="TX",
                latitude=latitude_at(mile), longitude=START.longitude,
            )  # fmt: skip
        station(1, 5, 3).save()
        FuelPriceImport.objects.create(source="test", station_count=1)

    def setUp(self):
        cache.clear()
        get_station_index.cache_clear()  # rolled-back tests reuse import ids
        patcher = patch(
            "fuelroute.services.planner.get_route", return_value=(straight_route(300), 1)
        )
        self.get_route = patcher.start()
        self.addCleanup(patcher.stop)

    def cost(self):
        return plan_trip("Alpha", "Omega")[0]["fuel"]["total_cost_usd"]

    def test_plans_are_cached(self):
        self.assertEqual(plan_trip("Alpha", "Omega")[1], 1)
        self.assertEqual(plan_trip("Alpha", "Omega")[1], 0)
        self.assertEqual(self.get_route.call_count, 1)

    def test_a_changed_setting_is_not_answered_from_the_cache(self):
        before = self.cost()
        with override_settings(VEHICLE_MPG=5):
            self.assertAlmostEqual(self.cost(), before * 2, delta=0.05)

    def test_a_stricter_road_limit_is_not_answered_from_the_cache(self):
        self.cost()
        with override_settings(MAX_MILES_TO_ROAD=1):
            self.cost()
        self.assertEqual(self.get_route.call_count, 2)

    def test_a_new_plan_version_is_not_answered_from_the_cache(self):
        self.cost()
        with patch("fuelroute.services.planner.PLAN_VERSION", 999):
            self.cost()
        self.assertEqual(self.get_route.call_count, 2)

    def test_same_start_and_finish(self):
        with self.assertRaises(LocationError) as caught:
            plan_trip("Alpha", "Alpha, TX")
        self.assertEqual(caught.exception.field, "finish")

    def test_errors_name_the_field(self):
        with self.assertRaises(LocationError) as caught:
            plan_trip("Nowhere", "Omega")
        self.assertEqual(caught.exception.field, "start")

    def test_without_prices(self):
        FuelPriceImport.objects.all().delete()
        with self.assertRaisesMessage(UpstreamError, "load_fuel_data"):
            plan_trip("Alpha", "Omega")

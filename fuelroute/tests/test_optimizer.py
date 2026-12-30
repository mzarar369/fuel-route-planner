import random
from unittest import TestCase

import numpy as np

from fuelroute.exceptions import OutOfRangeError
from fuelroute.services.optimizer import FuelOptions, plan_purchases


def exact_optimum(positions, prices, trip, capacity):
    """Independent reference: linear-programming-optimal greedy over every station."""
    nodes = [*zip(positions, prices, strict=True), (trip, 0.0)]
    fuel = cost = 0.0
    for i, (here, price) in enumerate(nodes[:-1]):
        if nodes[i + 1][0] - here > capacity:
            return None
        cheaper = next(p for p, c in nodes[i + 1 :] if c <= price)
        wanted = max(0.0, min(cheaper - here, capacity) - fuel)
        cost += wanted * price
        fuel += wanted - (nodes[i + 1][0] - here)
    return cost


class OptimizerTests(TestCase):
    def plan(self, positions, prices, trip, penalty=0.0, capacity=500, start=0.0, limit=0.0):
        options = FuelOptions(
            np.array(positions, float), np.array(prices, float), np.full(len(positions), penalty)
        )
        return plan_purchases(options, trip, capacity, start, limit)

    def test_buys_only_enough_to_reach_a_cheaper_station(self):
        plan = self.plan([0, 100], [0.4, 0.3], 400)
        self.assertEqual([(p.station, p.miles) for p in plan.purchases], [(0, 100), (1, 300)])

    def test_fills_up_before_more_expensive_stations(self):
        plan = self.plan([0, 300], [0.3, 0.4], 700)
        self.assertEqual([(p.station, p.miles) for p in plan.purchases], [(0, 500), (1, 200)])

    def test_penalty_avoids_a_stop_that_saves_almost_nothing(self):
        self.assertEqual(len(self.plan([0, 100], [0.301, 0.300], 400).purchases), 2)
        self.assertEqual(len(self.plan([0, 100], [0.301, 0.300], 400, penalty=5).purchases), 1)

    def test_starting_fuel_reduces_purchases(self):
        self.assertEqual(self.plan([0, 100], [0.3, 0.3], 400, start=400).purchases, [])
        plan = self.plan([0, 100], [0.4, 0.3], 400, start=150)
        self.assertEqual([(p.station, p.miles) for p in plan.purchases], [(1, 250)])

    def test_gap_longer_than_the_range_is_infeasible(self):
        with self.assertRaises(OutOfRangeError):
            self.plan([0, 600], [0.3, 0.3], 900)
        with self.assertRaises(OutOfRangeError):
            self.plan([], [], 100)

    def test_fuel_to_reach_the_first_stop_is_reported_separately(self):
        plan = self.plan([300, 700], [0.3, 0.3], 900, limit=350)
        self.assertEqual(plan.miles_before_first_stop, 300)
        self.assertEqual(sum(p.miles for p in plan.purchases), 600)
        self.assertLessEqual(max(p.miles for p in plan.purchases), 500)

    def test_first_stop_weighs_the_price_of_the_miles_before_it(self):
        plan = self.plan([0, 40, 45], [0.40, 0.30, 0.29], 200, limit=50)
        self.assertEqual([p.station for p in plan.purchases], [2])
        self.assertEqual(plan.miles_before_first_stop, 45)

    def test_first_stop_stays_within_its_limit(self):
        plan = self.plan([0, 60], [0.40, 0.10], 200, limit=50)
        self.assertEqual(plan.purchases[0].station, 0)

    def test_some_starting_fuel_only_pays_for_the_missing_miles(self):
        plan = self.plan([45], [0.3], 300, start=10, limit=50)
        self.assertEqual(plan.miles_before_first_stop, 35)
        self.assertEqual([p.miles for p in plan.purchases], [255])

    def test_a_first_stop_at_the_finish_still_sets_the_price(self):
        plan = self.plan([30], [0.3], 30, limit=50)
        self.assertEqual((plan.miles_before_first_stop, plan.purchases[0].miles), (30, 0))

    def test_random_trips_are_drivable_and_near_the_true_optimum(self):
        rng = random.Random(7)
        checked = 0
        for _ in range(300):
            trip = rng.uniform(100, 3000)
            count = rng.randint(5, 60)
            positions = [0.0, *sorted(rng.uniform(0, trip) for _ in range(count))]
            prices = [rng.uniform(0.27, 0.45) for _ in positions]
            best = exact_optimum(positions, prices, trip, 500)
            if best is None or max(np.diff([*positions, trip])) > 498:
                continue
            checked += 1
            plan = self.plan(positions, prices, trip)
            fuel, here = 0.0, 0.0
            for purchase in plan.purchases:
                fuel -= positions[purchase.station] - here
                here = positions[purchase.station]
                self.assertGreaterEqual(fuel, -1e-6)
                fuel += purchase.miles
                self.assertLessEqual(fuel, 500 + 1e-6)
            self.assertAlmostEqual(fuel, trip - here, places=5)
            cost = sum(p.miles * prices[p.station] for p in plan.purchases)
            self.assertGreaterEqual(cost, best - 1e-6)
            # Choosing stops on whole miles may cost a few cents.
            self.assertLess(cost - best, 0.005 * best)
        self.assertGreater(checked, 150)

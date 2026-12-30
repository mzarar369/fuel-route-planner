"""Chooses where to refuel, and how much to buy, for the lowest cost.

This is the "gas station problem" with one practical addition: every stop has a small
penalty, because the pure version tells drivers to pull over to save a few cents.

Step 1 picks the stops with dynamic programming over (station, miles of fuel in the
tank), using whole miles. Step 2 computes exact purchases for those stops.
"""

from dataclasses import dataclass

import numpy as np

from fuelroute.exceptions import OutOfRangeError

EPSILON = 1e-6


@dataclass(frozen=True)
class FuelOptions:
    """Where fuel can be bought. Parallel arrays, sorted by position."""

    positions: np.ndarray  # miles from the start
    prices: np.ndarray  # dollars per mile of driving: the pump price divided by MPG
    penalties: np.ndarray  # dollars; they steer the choice of stops and are never charged


@dataclass(frozen=True)
class Purchase:
    station: int  # index into FuelOptions
    miles: float  # fuel bought, expressed as miles of driving


@dataclass(frozen=True)
class FuelPlan:
    purchases: list[Purchase]
    # Fuel needed to reach the first purchase beyond what was in the tank, in miles.
    # The truck must have had it, so it is charged at the first station's price.
    miles_before_first_stop: float = 0.0


def plan_purchases(options, trip_miles, range_miles, start_miles=0.0, first_stop_limit=0.0):
    """Return the cheapest FuelPlan.

    A trip that starts without enough fuel to reach a station may still make its first
    stop at any station up to `first_stop_limit` miles from the start.
    """
    start_miles = min(start_miles, range_miles)
    if start_miles >= trip_miles:
        return FuelPlan([])
    stops = _choose_stops(options, trip_miles, range_miles, start_miles, first_stop_limit)
    missing = max(0.0, float(options.positions[stops[0]]) - start_miles)
    purchases = _exact_purchases(options, stops, trip_miles, range_miles, start_miles)
    return FuelPlan(purchases, missing)


def _choose_stops(options, trip_miles, range_miles, start_miles, first_stop_limit):
    # Positions are rounded up, so a leg can be almost a mile longer than its rounded
    # length. One mile less capacity keeps every plan truly drivable.
    capacity = int(range_miles) - 1
    levels = np.arange(capacity + 1)
    cost = np.full(capacity + 1, np.inf)  # cost[f]: cheapest way to be here with f miles of fuel
    cost[min(int(start_miles), capacity)] = 0.0

    marks = np.ceil(options.positions).astype(int)
    missing = np.maximum(options.positions - start_miles, 0) * options.prices
    first_stop_cost = np.where(options.positions <= first_stop_limit, missing, np.inf)
    # Miles where the truck can have fuel: after this one, an empty state is a dead end.
    can_begin_until = marks[np.isfinite(first_stop_cost)].max(initial=-1)

    came_from = []  # per station: the level before buying, or -1 if passing by is better
    begins = []  # per station: whether level 0 before buying means "this is the first stop"
    here = 0
    for mark, price, penalty, begin in zip(
        marks.tolist(), options.prices, options.penalties, first_stop_cost, strict=True
    ):
        cost = _drive(cost, mark - here)
        if mark > can_begin_until:
            _require_reachable(cost, here)
        here = mark
        begins.append(begin < cost[0])
        # Buying up from level g to f costs (f - g) * price, so the best g for every f
        # is a running minimum of cost[g] - g * price.
        credit = cost - levels * price
        credit[0] = min(credit[0], begin)
        best = np.minimum.accumulate(credit)
        source = np.maximum.accumulate(np.where(credit == best, levels, 0))
        after = best + levels * price + penalty
        buy = after < cost
        came_from.append(np.where(buy, source, -1))
        cost = np.where(buy, after, cost)
    end = int(np.ceil(trip_miles))
    cost = _drive(cost, end - here)
    _require_reachable(cost, here)
    return _trace_back(marks.tolist(), came_from, begins, int(cost.argmin()), end)


def _trace_back(marks, came_from, begins, level, here):
    stops = []
    for index in range(len(marks) - 1, -1, -1):
        level += here - marks[index]
        here = marks[index]
        before = int(came_from[index][level])
        if before < 0:
            continue
        stops.append(index)
        level = before
        if level == 0 and begins[index]:
            break
    return stops[::-1]


def _drive(cost, miles):
    if miles == 0:
        return cost
    arrived = np.full_like(cost, np.inf)
    if miles < len(cost):
        arrived[:-miles] = cost[miles:]
    return arrived


def _require_reachable(cost, here):
    if not np.isfinite(cost).any():
        raise OutOfRangeError(
            f"No listed fuel station is within range after mile {here} of this route, "
            "even with a full tank."
        )


def _exact_purchases(options, stops, trip_miles, range_miles, start_miles):
    """The known-optimal greedy rule for a fixed list of stops.

    Buy just enough to reach the next cheaper stop, or fill up if none is in range.
    """
    positions, prices = options.positions, options.prices
    purchases = []
    fuel, here = start_miles, 0.0
    for order, stop in enumerate(stops):
        fuel = max(0.0, fuel - (positions[stop] - here))
        here = positions[stop]
        target = trip_miles
        for later in stops[order + 1 :]:
            if prices[later] <= prices[stop]:
                target = positions[later]
                break
        wanted = max(0.0, min(target - here, range_miles) - fuel)
        if wanted > EPSILON or order == 0:  # the first stop also sets the price up to there
            purchases.append(Purchase(stop, float(wanted)))
            fuel += wanted
    return purchases

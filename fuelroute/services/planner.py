"""Combines routing, station search and optimization into one trip plan."""

import hashlib

from django.conf import settings
from django.core.cache import cache

from fuelroute.exceptions import LocationError, UpstreamError
from fuelroute.models import FuelPriceImport

from .candidates import find_candidates
from .geocoding import geocode
from .optimizer import FuelOptions, plan_purchases
from .presentation import Stop, present_location, present_plan
from .routing import get_route
from .stations import get_station_index

# Part of the cache key. Raise it when the planning code or the shape of a plan changes.
PLAN_VERSION = 2


def plan_trip(start, finish, starting_fuel_gallons=0.0):
    """Return (plan, number of routing API calls made)."""
    import_id = FuelPriceImport.objects.order_by("-id").values_list("id", flat=True).first()
    if import_id is None:
        raise UpstreamError("Fuel prices are not loaded. Run: python manage.py load_fuel_data")

    start = _geocode_field("start", start)
    finish = _geocode_field("finish", finish)
    if start.point == finish.point:
        raise LocationError("Start and finish are the same place.", field="finish")

    key = _plan_key(import_id, start.point, finish.point, starting_fuel_gallons)
    plan, calls = cache.get(key), 0
    if plan is None:
        route, calls = get_route(start.point, finish.point)
        plan = _build_plan(route, start, get_station_index(import_id), starting_fuel_gallons)
        cache.set(key, plan, settings.ROUTE_CACHE_SECONDS)
    return {"start": present_location(start), "finish": present_location(finish), **plan}, calls


def _plan_key(*inputs):
    """Everything that can change the answer, so that a cached plan is never outdated."""
    rules = (
        settings.VEHICLE_MPG,
        settings.VEHICLE_RANGE_MILES,
        settings.STATION_CORRIDOR_MILES,
        settings.FIRST_STOP_ZONE_MILES,
        settings.NEAREST_STATION_LIMIT_MILES,
        settings.STOP_PENALTY_USD,
        settings.MAX_MILES_TO_ROAD,
    )
    return "plan:" + hashlib.sha256(repr((PLAN_VERSION, rules, inputs)).encode()).hexdigest()


def _geocode_field(field, text):
    try:
        return geocode(text)
    except LocationError as error:
        error.field = field
        raise


def _build_plan(route, start, index, starting_fuel_gallons):
    mpg, range_miles = settings.VEHICLE_MPG, settings.VEHICLE_RANGE_MILES
    vehicle = {
        "range_miles": range_miles,
        "miles_per_gallon": mpg,
        "starting_fuel_gallons": starting_fuel_gallons,
    }
    start_miles = starting_fuel_gallons * mpg
    if start_miles >= route.distance_miles:
        return present_plan(route, [], 0.0, [], vehicle)

    candidates = find_candidates(route, start.point, index, start_miles)
    prices = index.prices[candidates.rows] / mpg
    options = FuelOptions(
        positions=candidates.route_miles,
        prices=prices,
        # A detour costs its own fuel, so prefer stations that are on the way.
        penalties=settings.STOP_PENALTY_USD + 2 * candidates.offsets * prices,
    )
    plan = plan_purchases(
        options, route.distance_miles, range_miles, start_miles, candidates.first_stop_limit
    )
    stops = [
        Stop(
            station=index.stations[candidates.rows[purchase.station]],
            route_mile=float(candidates.route_miles[purchase.station]),
            offset=float(candidates.offsets[purchase.station]),
            gallons=purchase.miles / mpg,
        )
        for purchase in plan.purchases
    ]
    gallons_before = plan.miles_before_first_stop / mpg
    return present_plan(route, stops, gallons_before, candidates.warnings, vehicle)

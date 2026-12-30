"""Shapes a computed plan into the JSON that clients see. All rounding happens here."""

from dataclasses import dataclass

import numpy as np

from fuelroute.models import FuelStation


@dataclass(frozen=True)
class Stop:
    station: FuelStation
    route_mile: float
    offset: float  # miles off the route
    gallons: float


def present_location(location):
    return {
        "name": location.label,
        "latitude": round(location.latitude, 5),
        "longitude": round(location.longitude, 5),
    }


def present_plan(route, stops, gallons_before_first_stop, warnings, vehicle):
    fuel_stops = [_present_stop(order, stop) for order, stop in enumerate(stops, start=1)]
    before = {
        "gallons": round(gallons_before_first_stop, 2),
        "cost_usd": _cost(gallons_before_first_stop, stops[0].station) if stops else 0.0,
    }
    # Add up the rounded costs, so that the total matches its parts to the cent.
    total_cost = round(before["cost_usd"] + sum(stop["cost_usd"] for stop in fuel_stops), 2)
    gallons = gallons_before_first_stop + sum(stop.gallons for stop in stops)
    return {
        "route": {
            "distance_miles": round(route.distance_miles, 1),
            "duration_hours": round(route.duration_hours, 1),
        },
        "fuel": {
            "total_cost_usd": total_cost,
            "gallons_purchased": round(gallons, 2),
            "gallons_used": round(route.distance_miles / vehicle["miles_per_gallon"], 2),
            "average_price_per_gallon": round(total_cost / gallons, 3) if gallons else None,
            "stop_count": len(fuel_stops),
            "before_first_stop": before,
        },
        "vehicle": vehicle,
        "fuel_stops": fuel_stops,
        "warnings": warnings,
        "route_geojson": {
            "type": "LineString",
            "coordinates": np.round(route.points[:, ::-1], 5).tolist(),
        },
    }


def _present_stop(order, stop):
    station = stop.station
    return {
        "order": order,
        "station_id": station.opis_id,
        "name": station.name,
        "address": station.address,
        "city": station.city,
        "state": station.state,
        "latitude": station.latitude,
        "longitude": station.longitude,
        "location_precision": station.precision,
        "miles_from_start": round(stop.route_mile, 1),
        "miles_from_route": round(stop.offset, 1),
        "price_per_gallon": round(float(station.price), 3),
        "gallons": round(stop.gallons, 2),
        "cost_usd": _cost(stop.gallons, station),
    }


def _cost(gallons, station):
    return round(gallons * float(station.price), 2)

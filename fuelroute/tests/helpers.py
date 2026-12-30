"""Small builders shared by the tests."""

from decimal import Decimal
from unittest.mock import Mock

import numpy as np

from fuelroute.models import FuelStation
from fuelroute.services.geo import EARTH_RADIUS_MILES
from fuelroute.services.geocoding import Location
from fuelroute.services.routing import Route
from fuelroute.services.stations import StationIndex

START = Location("Start", 30.0, -95.0)


def latitude_at(mile):
    """Roads in the tests run due north, so a mile is a fixed step in latitude."""
    return START.latitude + np.degrees(mile / EARTH_RADIUS_MILES)


def straight_route(miles):
    points = np.array([START.point, (latitude_at(miles), START.longitude)])
    return Route(points, np.array([0.0, miles]), float(miles), miles / 60)


def station(opis_id, mile, price, longitude=START.longitude):
    return FuelStation(
        opis_id=opis_id, name=f"Station {opis_id}", address="I-45", city="X", state="TX",
        price=Decimal(str(price)), latitude=latitude_at(mile), longitude=longitude,
        precision=FuelStation.Precision.EXIT,
    )  # fmt: skip


def station_index(*miles_and_prices):
    return StationIndex(
        [station(number, *pair) for number, pair in enumerate(miles_and_prices, start=1)]
    )


def encode_polyline(points):
    """Minimal polyline6 encoder, for fake OSRM answers."""
    out, previous = [], (0, 0)
    for point in points:
        current = tuple(round(value * 1e6) for value in point)
        for new, old in zip(current, previous, strict=True):
            value = (new - old) << 1
            value = ~value if value < 0 else value
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1F)) + 63))
                value >>= 5
            out.append(chr(value + 63))
        previous = current
    return "".join(out)


def json_answer(data, status_code=200):
    return Mock(status_code=status_code, json=lambda: data)


def osrm_answer(miles=800, gaps=(5, 5)):
    """A straight road along the 40th parallel. `gaps` are metres from each end to it."""
    points = [(40.0, -100.0 + 15.0 * i / 1000) for i in range(1001)]
    route = {"geometry": encode_polyline(points), "distance": miles * 1609.344, "duration": 45000}
    waypoints = [{"distance": gap} for gap in gaps]
    return json_answer({"code": "Ok", "routes": [route], "waypoints": waypoints})

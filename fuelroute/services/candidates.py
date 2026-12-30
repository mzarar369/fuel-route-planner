"""Decides which stations a trip may use, and which of them may be its first stop."""

from dataclasses import dataclass, field

import numpy as np
from django.conf import settings

from fuelroute.exceptions import OutOfRangeError


@dataclass(frozen=True)
class Candidates:
    rows: np.ndarray  # indexes into StationIndex.stations
    route_miles: np.ndarray
    offsets: np.ndarray  # miles between the station and the route
    # How far the truck may drive to its first stop on fuel it did not declare.
    first_stop_limit: float = 0.0
    warnings: list[str] = field(default_factory=list)


def find_candidates(route, start_point, index, start_miles):
    """Return the stations that a truck with `start_miles` of fuel can choose from."""
    nearby = index.along(route, settings.STATION_CORRIDOR_MILES)
    if not len(nearby.rows):
        return _nearest_only(start_point, index)

    first = float(nearby.route_miles[0])
    # The optimizer counts in whole miles, so compare in whole miles too.
    has_enough = start_miles > 0 and np.ceil(first) <= int(start_miles)
    if has_enough or first > settings.VEHICLE_RANGE_MILES:
        return Candidates(nearby.rows, nearby.route_miles, nearby.offsets)

    zone = settings.FIRST_STOP_ZONE_MILES
    limit, warnings = zone, []
    if first > zone:
        limit = min(first + zone, settings.VEHICLE_RANGE_MILES)
        warnings.append(
            f"The first station in the price file is {first:.0f} miles into this route. "
            "The fuel needed to get there is priced at the first stop."
        )
    elif start_miles > 0:
        warnings.append(
            f"The starting fuel lasts {start_miles:.0f} miles, but the first station is "
            f"{first:.0f} miles into this route. The missing fuel is priced at the first stop."
        )
    return Candidates(nearby.rows, nearby.route_miles, nearby.offsets, limit, warnings)


def _nearest_only(start_point, index):
    row, distance = index.nearest(start_point)
    if distance > settings.NEAREST_STATION_LIMIT_MILES:
        raise OutOfRangeError(
            "The price file has no station along this route or within "
            f"{settings.NEAREST_STATION_LIMIT_MILES} miles of the start."
        )
    warning = (
        "The price file has no station along this route. The cost uses the price of the "
        f"nearest one, {distance:.0f} miles from the start."
    )
    return Candidates(np.array([row]), np.zeros(1), np.array([distance]), warnings=[warning])

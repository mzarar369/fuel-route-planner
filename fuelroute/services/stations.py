"""An in-memory index of fuel stations, for finding those along a route."""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from fuelroute.models import FuelStation

from .geo import MILES_PER_DEGREE, distance_miles, nearest_points, unit_vectors

CELL_DEGREES = 0.25
# Between samples this far apart, a station's distance is overstated by a few yards.
SAMPLE_MILES = 0.5


@dataclass(frozen=True)
class Nearby:
    rows: np.ndarray  # indexes into StationIndex.stations, sorted by route_miles
    route_miles: np.ndarray
    offsets: np.ndarray  # straight-line miles between the station and the route


class StationIndex:
    def __init__(self, stations):
        self.stations = stations
        self.points = np.array([(s.latitude, s.longitude) for s in stations]).reshape(-1, 2)
        self.prices = np.array([float(s.price) for s in stations])
        self._vectors = unit_vectors(self.points)
        self._cells = self._cell_ids(self.points)

    @staticmethod
    def _cell_ids(points):
        cells = np.floor(points / CELL_DEGREES).astype(np.int64)
        return cells[..., 0] * 10_000 + cells[..., 1]

    def along(self, route, corridor_miles):
        """Stations within `corridor_miles` of the route."""
        points, miles = route.sample(SAMPLE_MILES)

        # Compare cells first: it discards most of the country almost for free.
        lat_reach = corridor_miles / MILES_PER_DEGREE
        lng_reach = lat_reach / np.cos(np.radians(np.abs(points[:, 0]).max()))
        corners = [
            points + (lat, lng)
            for lat in np.linspace(
                -lat_reach, lat_reach, 1 + int(np.ceil(2 * lat_reach / CELL_DEGREES))
            )
            for lng in np.linspace(
                -lng_reach, lng_reach, 1 + int(np.ceil(2 * lng_reach / CELL_DEGREES))
            )
        ]
        cells = np.unique(self._cell_ids(np.concatenate(corners)))
        rows = np.flatnonzero(np.isin(self._cells, cells))

        nearest, offsets = nearest_points(self._vectors[rows], unit_vectors(points))
        inside = offsets <= corridor_miles
        rows, route_miles, offsets = rows[inside], miles[nearest[inside]], offsets[inside]
        order = np.argsort(route_miles, kind="stable")
        return Nearby(rows[order], route_miles[order], offsets[order])

    def nearest(self, point):
        """Return (row, miles) of the station closest to a point."""
        distances = distance_miles(self.points, np.array(point))
        row = int(distances.argmin())
        return row, float(distances[row])


@lru_cache(maxsize=1)
def get_station_index(import_id):
    """Built once per process and per price import."""
    return StationIndex(list(FuelStation.objects.order_by("opis_id")))

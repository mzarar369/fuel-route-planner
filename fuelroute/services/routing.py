"""Client for OSRM, a free routing API that needs no key."""

import logging
from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings
from django.core.cache import cache

from fuelroute.exceptions import NoRouteError, UpstreamError

from .geo import MILES_PER_METER, decode_polyline, distance_miles, simplify, thin

logger = logging.getLogger(__name__)
session = requests.Session()  # reuses connections, which saves a TLS handshake per call
session.headers["User-Agent"] = "fuel-route-planner/1.0"

POINT_SPACING_MILES = 0.1
# Invisible at any zoom level where a whole trip fits on screen, and it makes a cached
# coast-to-coast route about six times smaller.
LINE_TOLERANCE_MILES = 0.03
# Part of the cache key. Raise it when the Route class or its contents change.
CACHE_VERSION = 2


# What reading an incomplete or unexpected JSON answer can raise.
MALFORMED = (ValueError, KeyError, IndexError, TypeError, AttributeError)


@dataclass(frozen=True)
class Answer:
    """The parts of an OSRM answer that are used, already checked and converted."""

    points: np.ndarray
    distance_miles: float
    duration_hours: float
    miles_to_road: dict[str, float]


@dataclass(frozen=True)
class Route:
    points: np.ndarray  # (n, 2) latitude, longitude
    miles: np.ndarray  # (n,) driving distance from the start
    distance_miles: float
    duration_hours: float

    def sample(self, spacing):
        """Return (points, miles) at regular intervals, both ends included."""
        count = 1 + max(1, int(np.ceil(self.distance_miles / spacing)))
        miles = np.linspace(self.miles[0], self.miles[-1], count)
        columns = [np.interp(miles, self.miles, column) for column in self.points.T]
        return np.column_stack(columns), miles


def get_route(start, finish):
    """Return (route, number of API calls made)."""
    key = "route:{}:{}:{:.5f},{:.5f}:{:.5f},{:.5f}".format(
        CACHE_VERSION, settings.MAX_MILES_TO_ROAD, *start, *finish
    )
    route = cache.get(key)
    if route is not None:
        return route, 0
    answer, calls = _request(start, finish)
    route = _build_route(answer)
    cache.set(key, route, settings.ROUTE_CACHE_SECONDS)
    return route, calls


def _request(start, finish):
    path = f"/route/v1/driving/{start[1]},{start[0]};{finish[1]},{finish[0]}"
    params = {"overview": "full", "geometries": "polyline6", "steps": "false"}
    for calls, base_url in enumerate(settings.OSRM_BASE_URLS, start=1):
        try:
            response = session.get(
                base_url + path,
                params=params,
                timeout=settings.HTTP_TIMEOUT_SECONDS,
                allow_redirects=False,
            )
            data = response.json()
            code = data.get("code")
            if code == "Ok":
                return _read(data), calls
        except requests.RequestException as error:
            # The error text would contain the user's coordinates, so log only its type.
            logger.warning("Routing API %s failed: %s", base_url, type(error).__name__)
            continue
        except MALFORMED as error:
            logger.warning("Routing API %s sent an unusable answer: %r", base_url, error)
            continue
        if code in ("NoRoute", "NoSegment"):
            raise NoRouteError("There is no driving route between these locations.")
        logger.warning("Routing API %s returned HTTP %s: %s", base_url, response.status_code, code)
    raise UpstreamError("The routing service is unavailable. Please try again shortly.")


def _read(data):
    """Pick out what is needed. Only this step may blame the server for an error."""
    best, (start, finish) = data["routes"][0], data["waypoints"]
    points = decode_polyline(best["geometry"])
    if not len(points):
        raise ValueError("empty geometry")
    return Answer(
        points=points,
        distance_miles=float(best["distance"]) * MILES_PER_METER,
        duration_hours=float(best["duration"]) / 3600,
        miles_to_road={
            "start": float(start["distance"]) * MILES_PER_METER,
            "finish": float(finish["distance"]) * MILES_PER_METER,
        },
    )


def _build_route(answer):
    for name, gap in answer.miles_to_road.items():
        if gap > settings.MAX_MILES_TO_ROAD:
            raise NoRouteError(f"The {name} is {gap:.0f} miles from the nearest road.")
    legs = distance_miles(answer.points[:-1], answer.points[1:])
    miles = np.concatenate(([0.0], np.cumsum(legs)))
    if miles[-1] > 0:
        # Agree with the road distance that OSRM reports.
        miles *= answer.distance_miles / miles[-1]
    points, miles = thin(answer.points, miles, POINT_SPACING_MILES)
    keep = simplify(points, LINE_TOLERANCE_MILES)
    return Route(points[keep], miles[keep], answer.distance_miles, answer.duration_hours)

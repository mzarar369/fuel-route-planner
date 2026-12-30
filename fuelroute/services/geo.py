"""Vectorized geometry helpers. Points are (latitude, longitude) in degrees."""

from functools import lru_cache
from pathlib import Path

import numpy as np

EARTH_RADIUS_MILES = 3958.7613
MILES_PER_METER = 1 / 1609.344
MILES_PER_DEGREE = 69.0
# Piers and small islands are missing from the generalized boundary.
COAST_TOLERANCE_MILES = 1.5
# Close to Canada or Mexico the boundary is taken literally.
NEIGHBOUR_MARGIN_MILES = 3.0
BOUNDARY_FILE = Path(__file__).resolve().parent.parent / "data" / "us_boundary.npz"


def distance_miles(a, b):
    """Great-circle distance between two broadcastable arrays of points."""
    a, b = np.radians(a), np.radians(b)
    lat1, lat2 = a[..., 0], b[..., 0]
    h = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((b[..., 1] - a[..., 1]) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def unit_vectors(points):
    """Points on a unit sphere, for fast searches with nearest_points."""
    lat, lng = np.radians(points[:, 0]), np.radians(points[:, 1])
    return np.column_stack((np.cos(lat) * np.cos(lng), np.cos(lat) * np.sin(lng), np.sin(lat)))


def nearest_points(a, b):
    """For every unit vector in `a`: the index of the nearest one in `b`, and the miles to it.

    The largest dot product is the smallest distance, so only the winners need a square
    root. The chord is within a millionth of the arc at the few-mile scale it is used for.
    """
    dots = a @ b.T
    nearest = dots.argmax(axis=1)
    closest = dots[np.arange(len(a)), nearest]
    return nearest, EARTH_RADIUS_MILES * np.sqrt(np.maximum(2 - 2 * closest, 0))


def decode_polyline(encoded, precision=6):
    """Decode a Google/OSRM encoded polyline into an (n, 2) array."""
    chunks = np.frombuffer(encoded.encode("ascii"), dtype=np.uint8).astype(np.int64) - 63
    if not chunks.size:
        return np.empty((0, 2))
    ends = np.flatnonzero(chunks < 32)
    starts = np.concatenate(([0], ends[:-1] + 1))
    shifts = 5 * (np.arange(chunks.size) - np.repeat(starts, ends - starts + 1))
    values = np.add.reduceat((chunks & 31) << shifts, starts)
    deltas = np.where(values & 1, ~(values >> 1), values >> 1)
    return np.cumsum(deltas.reshape(-1, 2), axis=0) / 10**precision


def thin(points, miles, spacing):
    """Keep about one point per `spacing` miles, always including both ends."""
    buckets = (miles / spacing).astype(np.int64)
    keep = np.concatenate(([True], buckets[1:] != buckets[:-1]))
    keep[-1] = True
    return points[keep], miles[keep]


def simplify(points, tolerance_miles):
    """Douglas-Peucker: a mask of the points that are needed to keep the line's shape.

    The textbook version recurses into one segment at a time. This one splits all
    segments of a level together, which gives the same mask with far fewer NumPy calls.
    """
    scale = np.array([MILES_PER_DEGREE, MILES_PER_DEGREE * np.cos(np.radians(points[:, 0].mean()))])
    xy = points * scale
    keep = np.zeros(len(points), dtype=bool)
    keep[[0, -1]] = True
    open_points = np.arange(1, len(points) - 1)  # not kept, and in a segment that may still split
    while open_points.size:
        ends = np.flatnonzero(keep)
        segment = np.searchsorted(ends, open_points) - 1
        squared = _squared_distance_to_line(
            xy[open_points], xy[ends[segment]], xy[ends[segment + 1]]
        )
        starts = np.flatnonzero(np.diff(segment, prepend=-1))  # first open point of each segment
        sizes = np.diff(starts, append=len(segment))
        furthest = np.repeat(np.maximum.reduceat(squared, starts), sizes)
        splits = furthest > tolerance_miles**2

        winners = np.flatnonzero(splits & (squared == furthest))
        _, first_of_ties = np.unique(segment[winners], return_index=True)
        keep[open_points[winners[first_of_ties]]] = True
        open_points = open_points[splits]
        open_points = open_points[~keep[open_points]]
    return keep


def _squared_distance_to_line(points, starts, ends):
    """Row by row, from a point to the line between two others."""
    line, offsets = ends - starts, points - starts
    length_squared = line[:, 0] ** 2 + line[:, 1] ** 2
    along = offsets[:, 0] * line[:, 0] + offsets[:, 1] * line[:, 1]
    t = np.divide(along, length_squared, out=np.zeros_like(along), where=length_squared > 0)
    gaps = offsets - np.minimum(np.maximum(t, 0), 1)[:, None] * line
    return gaps[:, 0] ** 2 + gaps[:, 1] ** 2


@lru_cache(maxsize=1)
def _boundary():
    """Edges (lng1, lat1, lng2, lat2) of the USA, and of its neighbours near the border."""
    with np.load(BOUNDARY_FILE) as data:
        return data["edges"].astype(np.float64), data["neighbours"].astype(np.float64)


def is_in_usa(latitude, longitude):
    """Whether a point is on US land, or just off a US coast."""
    usa, neighbours = _boundary()
    if _is_inside(latitude, longitude, usa):
        return True
    return (
        _miles_to_edges(latitude, longitude, usa) <= COAST_TOLERANCE_MILES
        and _miles_to_edges(latitude, longitude, neighbours) > NEIGHBOUR_MARGIN_MILES
    )


def _is_inside(latitude, longitude, edges):
    """Even-odd ray casting."""
    lng1, lat1, lng2, lat2 = edges.T
    crosses = (lat1 > latitude) != (lat2 > latitude)
    lng1, lat1, lng2, lat2 = lng1[crosses], lat1[crosses], lng2[crosses], lat2[crosses]
    at = lng1 + (latitude - lat1) * (lng2 - lng1) / (lat2 - lat1)
    return bool(np.count_nonzero(at > longitude) % 2)


def _miles_to_edges(latitude, longitude, edges):
    """Distance to the nearest edge, on a plane centred on the point."""
    scale = np.array([MILES_PER_DEGREE * np.cos(np.radians(latitude)), MILES_PER_DEGREE])
    start = (edges[:, :2] - (longitude, latitude)) * scale
    line = (edges[:, 2:] - edges[:, :2]) * scale
    length_squared = np.maximum((line**2).sum(axis=1), 1e-12)
    t = np.clip(-(start * line).sum(axis=1) / length_squared, 0, 1)
    return float(np.sqrt(((start + t[:, None] * line) ** 2).sum(axis=1).min()))

"""Turns the raw OPIS price file into one located station per truck stop.

The file has no coordinates, repeats stations with different prices, and includes
Canada. Stations are located in two steps:

1. "I-44, EXIT 283" is looked up in a table of interstate exits, which is accurate to
   a few hundred yards.
2. Everything else falls back to the centre of its city.
"""

import csv
import gzip
import re
import statistics
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

import numpy as np

from fuelroute.models import FuelStation, Place

from .geo import distance_miles
from .names import STATE_CODES, place_key

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
# An exit further than this from the station's own city is some other exit.
MAX_EXIT_TO_CITY_MILES = 25

_INTERSTATE = re.compile(r"\bI-?\s?(\d+)")
_EXIT = re.compile(r"\bEX(?:ITS?)?\s*#?\s*(\d+)\s*-?\s*([A-Z]\b)?")


def _read_gzip_csv(name):
    with gzip.open(DATA_DIR / name, "rt", encoding="utf-8", newline="") as file:
        yield from csv.DictReader(file)


def read_places():
    for row in _read_gzip_csv("us_places.csv.gz"):
        yield Place(
            key=row["key"],
            name=row["name"],
            state=row["state"],
            latitude=float(row["latitude"]),
            longitude=float(row["longitude"]),
            population=int(row["population"]),
        )


def read_exits():
    exits = defaultdict(list)
    for row in _read_gzip_csv("interstate_exits.csv.gz"):
        point = (float(row["latitude"]), float(row["longitude"]))
        exits[row["state"], row["interstate"], row["exit"]].append(point)
    return exits


def locate_exit(address, state, city_point, exits):
    """Return the matching exit nearest to the city, or None."""
    address = address.upper()
    interstates = _INTERSTATE.findall(address)
    candidates = []
    for number, letter in _EXIT.findall(address):
        for interstate in interstates:
            exact = exits.get((state, interstate, number + letter))
            candidates += exact or exits.get((state, interstate, number), [])
    if not candidates:
        return None
    distances = distance_miles(np.array(candidates), np.array(city_point))
    nearest = int(distances.argmin())
    return candidates[nearest] if distances[nearest] <= MAX_EXIT_TO_CITY_MILES else None


def read_stations(path, places, exits):
    """Return (stations, report). `places` maps (key, state) to a point."""
    grouped = defaultdict(list)
    report = {"rows": 0, "outside_usa": 0, "invalid": 0, "unlocated": 0}
    with open(path, encoding="utf-8-sig", newline="") as file:
        for raw in csv.DictReader(file):
            report["rows"] += 1
            row = {key: " ".join((value or "").split()) for key, value in raw.items() if key}
            if row["State"] not in STATE_CODES:
                report["outside_usa"] += 1
                continue
            try:
                station_id, price = int(row["OPIS Truckstop ID"]), Decimal(row["Retail Price"])
            except (ValueError, InvalidOperation):
                station_id, price = 0, Decimal(0)
            if station_id <= 0 or not price.is_finite() or not 0 < price < 100:
                report["invalid"] += 1
                continue
            row["price"] = price
            grouped[station_id].append(row)

    stations = []
    for station_id, rows in grouped.items():
        row = rows[0]
        city_point = places.get((place_key(row["City"]), row["State"]))
        if city_point is None:
            report["unlocated"] += 1
            continue
        exit_point = locate_exit(row["Address"], row["State"], city_point, exits)
        latitude, longitude = exit_point or city_point
        stations.append(
            FuelStation(
                opis_id=station_id,
                name=row["Truckstop Name"],
                address=row["Address"],
                city=row["City"],
                state=row["State"],
                # Repeated rows carry no date, so none is "the latest". median_low is a
                # price that is really in the file and is not swayed by an outlier.
                price=statistics.median_low([r["price"] for r in rows]),
                latitude=latitude,
                longitude=longitude,
                precision=(
                    FuelStation.Precision.EXIT if exit_point else FuelStation.Precision.CITY
                ),
            )
        )
    report["stations"] = len(stations)
    report["at_exit"] = sum(s.precision == FuelStation.Precision.EXIT for s in stations)
    return stations, report

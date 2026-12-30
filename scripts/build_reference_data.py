"""Rebuild the reference files in fuelroute/data from their public sources.

You do not need this to run the project: the output is committed. It documents where
the data came from. Put these in one folder and pass it as the only argument:

  US.txt             https://download.geonames.org/export/dump/US.zip     (GeoNames, CC BY 4.0)
  zips/US.txt        https://download.geonames.org/export/zip/US.zip      (GeoNames, CC BY 4.0)
  nat/*.shp          https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_nation_5m.zip
  neighbours.json    Canada and Mexico from ne_10m_admin_0_countries.geojson
                     (Natural Earth, public domain)
  ov/<STATE>.json    Overpass API, OpenStreetMap contributors (ODbL). Query per state:
                       [out:json][timeout:120];area["ISO3166-2"="US-OK"]->.a;
                       way(area.a)[highway=motorway][ref~"I [0-9]"]->.w;
                       node(w.w)[highway=motorway_junction][ref]->.n;.w out body;.n out;
"""

import csv
import gzip
import json
import re
import sys
from collections import defaultdict
from io import TextIOWrapper
from pathlib import Path

import numpy as np
import shapefile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fuelroute.services.names import STATE_CODES, place_key  # noqa: E402

DATA = ROOT / "fuelroute" / "data"
NOT_CURRENT = {"PPLQ", "PPLH", "PPLW", "PPLCH"}  # abandoned, historical, destroyed
FAR_DEGREES = 0.2


def write_csv(name, header, rows):
    # mtime=0 keeps the archive byte-for-byte reproducible.
    with (
        open(DATA / name, "wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as archive,
        TextIOWrapper(archive, encoding="utf-8", newline="") as text,
    ):
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    print(name, len(rows))


def read_tsv(path):
    with open(path, encoding="utf-8") as lines:
        for line in lines:
            yield line.rstrip("\n").split("\t")


def build_places(source):
    zip_rows, by_city = [], defaultdict(list)
    for row in read_tsv(source / "zips" / "US.txt"):
        code, city, state, lat, lng = row[1], row[2], row[4], float(row[9]), float(row[10])
        if state in STATE_CODES:
            zip_rows.append((code, city, state, lat, lng, 0))
            by_city[place_key(city), state].append((lat, lng, city))

    candidates = defaultdict(list)
    for row in read_tsv(source / "US.txt"):
        if row[6] != "P" or row[7] in NOT_CURRENT or row[10] not in STATE_CODES:
            continue
        name, population = row[2] or row[1], int(row[14])
        entry = (population, float(row[4]), float(row[5]), name)
        candidates[place_key(name), row[10]].append(entry)
        if name.endswith(" City") and population > 100_000:  # "New York City" -> "New York"
            short = name.removesuffix(" City")
            candidates[place_key(short), row[10]].append((*entry[:3], short))

    places = {}
    for key, options in candidates.items():
        zips = by_city.get(key, [])

        def near_zip(option, zips=zips):
            return any(
                abs(option[1] - z[0]) < FAR_DEGREES and abs(option[2] - z[1]) < FAR_DEGREES
                for z in zips
            )

        # Truck stop addresses use postal city names, so where a state has several places
        # with the same name, the one that the postal service knows wins.
        population, lat, lng, name = max(options, key=lambda o: (near_zip(o), o[0]))
        if zips and not near_zip((population, lat, lng)) and population < 10_000:
            lat, lng = (sum(z[i] for z in zips) / len(zips) for i in (0, 1))
        places[key] = (key[0], name, key[1], round(lat, 5), round(lng, 5), population)
    for key, zips in by_city.items():
        if key not in places:
            lat, lng = (round(sum(z[i] for z in zips) / len(zips), 5) for i in (0, 1))
            places[key] = (key[0], zips[0][2], key[1], lat, lng, 0)
    for row in zip_rows:
        places.setdefault((row[0], row[2]), row)
    write_csv(
        "us_places.csv.gz",
        ["key", "name", "state", "latitude", "longitude", "population"],
        sorted(places.values()),
    )


def build_exits(source):
    exits = set()
    for path in sorted((source / "ov").glob("*.json")):
        elements = json.loads(path.read_text())["elements"]
        interstates = defaultdict(set)
        for way in elements:
            if way["type"] == "way":
                for number in re.findall(r"\bI (\d+)", way["tags"]["ref"]):
                    for node in way["nodes"]:
                        interstates[node].add(number)
        for node in elements:
            if node["type"] != "node":
                continue
            for ref in re.split(r"[;,]", node["tags"]["ref"]):
                match = re.match(r"\s*(\d+)\s*-?\s*([A-Z]?)", ref.upper())
                if match:
                    for number in interstates[node["id"]]:
                        lat, lng = round(node["lat"], 5), round(node["lon"], 5)
                        exits.add((path.stem, number, "".join(match.groups()), lat, lng))
    write_csv(
        "interstate_exits.csv.gz",
        ["state", "interstate", "exit", "latitude", "longitude"],
        sorted(exits),
    )


def build_boundary(source):
    edges = usa_edges(source).astype(np.float32)
    neighbours = neighbour_edges(source).astype(np.float32)
    # Only the parts near the USA matter: compare cells of half a degree.
    cells = {tuple(cell) for cell in np.floor(edges[:, :2] * 2).astype(int).tolist()}
    near = [
        any((x + dx, y + dy) in cells for dx in (-1, 0, 1) for dy in (-1, 0, 1))
        for x, y in np.floor(neighbours[:, :2] * 2).astype(int).tolist()
    ]
    np.savez_compressed(DATA / "us_boundary.npz", edges=edges, neighbours=neighbours[near])
    print("us_boundary.npz", len(edges), sum(near))


def neighbour_edges(source):
    edges = []
    for feature in json.loads((source / "neighbours.json").read_text())["features"]:
        for polygon in feature["geometry"]["coordinates"]:
            for ring in polygon:
                points = np.array(ring)[:, :2]
                edges.append(np.hstack([points[:-1], points[1:]]))
    return np.vstack(edges)


def usa_edges(source):
    edges = []
    # Close the files: Windows cannot delete a folder that holds an open one.
    with shapefile.Reader(str(next((source / "nat").glob("*.shp")))) as reader:
        for shape in reader.shapes():
            points, starts = np.array(shape.points), [*shape.parts, len(shape.points)]
            for first, last in zip(starts, starts[1:], strict=False):
                ring = points[first:last]
                edges.append(np.hstack([ring[:-1], ring[1:]]))
    return np.vstack(edges)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    build_places(folder)
    build_exits(folder)
    build_boundary(folder)

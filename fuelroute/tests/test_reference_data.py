"""Runs scripts/build_reference_data.py on a miniature copy of its sources."""

import csv
import gzip
import json
import runpy
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch

import numpy as np
from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = settings.BASE_DIR / "scripts" / "build_reference_data.py"


def geoname(name, state, lat, lng, population, kind="P", code="PPL"):
    row = [""] * 19
    row[1], row[2], row[4], row[5] = name, name, str(lat), str(lng)
    row[6], row[7], row[10], row[14] = kind, code, state, str(population)
    return "\t".join(row)


def zip_code(code, city, state, lat, lng):
    return "\t".join(["US", code, city, "", state, "", "", "", "", str(lat), str(lng), "4"])


@skipUnless(find_spec("shapefile"), "needs requirements-dev.txt")
class ReferenceDataTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.source, cls.output = Path(folder.name) / "in", Path(folder.name) / "out"
        cls.output.mkdir()
        cls.write_sources()
        # Redirect the output folder: the script writes to <its parent>/fuelroute/data.
        (cls.output / "fuelroute" / "data").mkdir(parents=True)
        real_resolve = Path.resolve

        def resolve(path, *args, **kwargs):
            if path.name == SCRIPT.name:
                return cls.output / "scripts" / SCRIPT.name
            return real_resolve(path, *args, **kwargs)

        with (
            patch.object(Path, "resolve", resolve),
            patch.object(sys, "argv", [str(SCRIPT), str(cls.source)]),
            patch.object(sys, "path", [*sys.path]),
            patch("builtins.print"),
        ):
            runpy.run_path(str(SCRIPT), run_name="build")
            runpy.run_path(str(SCRIPT), run_name="__main__")

    @classmethod
    def write_sources(cls):
        import shapefile

        for name in ("zips", "ov", "nat"):
            (cls.source / name).mkdir(parents=True)
        (cls.source / "US.txt").write_text(
            "\n".join(
                [
                    geoname("New York City", "NY", 40.7, -74.0, 8_000_000),
                    geoname("Midway", "TX", 31.0, -95.0, 200),
                    geoname("Midway", "TX", 35.0, -101.0, 0),
                    geoname("Farville", "TX", 30.0, -95.0, 10),
                    geoname("Ghost Town", "TX", 30.0, -95.0, 5, code="PPLQ"),
                    geoname("Some Lake", "TX", 30.0, -95.0, 0, kind="H", code="LK"),
                ]
            ),
            encoding="utf-8",
        )
        (cls.source / "zips" / "US.txt").write_text(
            "\n".join(
                [
                    zip_code("79001", "Midway", "TX", 35.01, -101.01),
                    zip_code("77001", "Farville", "TX", 33.0, -97.0),
                    zip_code("77002", "Postal Only", "TX", 32.0, -96.0),
                    zip_code("09001", "Base", "AE", 50.0, 8.0),
                ]
            ),
            encoding="utf-8",
        )
        elements = [
            {"type": "way", "tags": {"ref": "I 44;US 75"}, "nodes": [1, 2]},
            {"type": "node", "id": 1, "lat": 36.5, "lon": -95.2, "tags": {"ref": "283;284 A"}},
            {"type": "node", "id": 2, "lat": 36.6, "lon": -95.1, "tags": {"ref": "Toll"}},
        ]
        (cls.source / "ov" / "OK.json").write_text(json.dumps({"elements": elements}))
        with shapefile.Writer(str(cls.source / "nat" / "nation")) as writer:
            writer.field("NAME", "C")
            writer.poly([[[-100, 30], [-100, 40], [-90, 40], [-90, 30], [-100, 30]]])
            writer.record("USA")
        near = [[-100, 40], [-90, 40], [-90, 50], [-100, 50], [-100, 40]]
        features = [{"geometry": {"coordinates": [[near]]}}]
        (cls.source / "neighbours.json").write_text(json.dumps({"features": features}))

    def rows(self, name):
        path = self.output / "fuelroute" / "data" / name
        with gzip.open(path, "rt", encoding="utf-8") as file:
            return list(csv.DictReader(file))

    def test_places(self):
        places = {(row["key"], row["state"]): row for row in self.rows("us_places.csv.gz")}
        self.assertIn(("newyork", "NY"), places)  # short form of New York City
        self.assertEqual(places["midway", "TX"]["latitude"], "35.0")  # the one with a post office
        self.assertEqual(places["farville", "TX"]["latitude"], "33.0")  # moved to its ZIP code
        self.assertIn(("postalonly", "TX"), places)
        self.assertIn(("77002", "TX"), places)
        for key in ("ghosttown", "somelake", "base"):
            self.assertFalse([place for place in places if place[0] == key])

    def test_exits(self):
        exits = [(row["interstate"], row["exit"]) for row in self.rows("interstate_exits.csv.gz")]
        self.assertEqual(exits, [("44", "283"), ("44", "284A")])

    def test_boundary(self):
        with np.load(self.output / "fuelroute" / "data" / "us_boundary.npz") as data:
            self.assertEqual(data["edges"].shape, (4, 4))
            # Of the neighbour's four edges, two start next to the USA.
            self.assertEqual(data["neighbours"].shape, (2, 4))

from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import TestCase

from fuelroute.models import FuelPriceImport, FuelStation, Place
from fuelroute.services.station_import import read_exits, read_places

from .test_station_import import HEADER

COMMAND = "fuelroute.management.commands.load_fuel_data"


class LoadFuelDataTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "prices.csv"
        # The real place list has 209,000 rows, so the tests bring a short one.
        places = patch(f"{COMMAND}.read_places", side_effect=self.places)
        exits = patch(f"{COMMAND}.read_exits", return_value={})
        for patcher in (places, exits):
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def places():
        return [Place(key="bigcabin", name="Big Cabin", state="OK", latitude=36.5, longitude=-95)]

    def load(self, *rows, **options):
        self.path.write_text(HEADER + "\n".join(rows), encoding="utf-8")
        out = StringIO()
        call_command("load_fuel_data", self.path, stdout=out, **options)
        return out.getvalue()

    def test_loads_and_replaces(self):
        self.assertIn("stations: 1", self.load("7,OLD,US-69,Big Cabin,OK,307,3.1"))
        self.load("8,NEW,US-69,Big Cabin,OK,307,3.2")
        self.assertEqual(list(FuelStation.objects.values_list("name", flat=True)), ["NEW"])
        self.assertEqual(Place.objects.count(), 1)
        self.assertEqual(FuelPriceImport.objects.count(), 2)

    def test_if_empty_keeps_what_is_loaded(self):
        self.load("7,OLD,US-69,Big Cabin,OK,307,3.1", if_empty=True)
        output = self.load("8,NEW,US-69,Big Cabin,OK,307,3.2", if_empty=True)
        self.assertIn("already loaded", output)
        self.assertEqual(FuelStation.objects.get().name, "OLD")

    def test_a_useless_file_changes_nothing(self):
        self.load("7,OLD,US-69,Big Cabin,OK,307,3.1")
        with self.assertRaisesMessage(CommandError, "nothing was changed"):
            self.load("8,NEW,HWY-1,Toronto,ON,307,3.2")
        self.assertEqual(FuelStation.objects.get().name, "OLD")

    def test_a_failure_halfway_rolls_back(self):
        self.load("7,OLD,US-69,Big Cabin,OK,307,3.1")
        with (
            patch(f"{COMMAND}.FuelPriceImport.objects.create", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.load("8,NEW,US-69,Big Cabin,OK,307,3.2")
        self.assertEqual(FuelStation.objects.get().name, "OLD")

    def test_missing_file(self):
        with self.assertRaisesMessage(CommandError, "File not found"):
            call_command("load_fuel_data", Path("missing.csv"))


class BundledDataTests(TestCase):
    def test_reference_files_are_readable(self):
        places = {(p.key, p.state): p for p in read_places()}
        self.assertGreater(places["newyork", "NY"].population, 8_000_000)
        self.assertIn(("10001", "NY"), places)
        latitude, longitude = read_exits()["OK", "44", "283"][0]
        self.assertAlmostEqual(latitude, 36.5, delta=0.3)
        self.assertAlmostEqual(longitude, -95.2, delta=0.3)

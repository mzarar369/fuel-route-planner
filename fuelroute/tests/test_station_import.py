import tempfile
from decimal import Decimal
from pathlib import Path
from unittest import TestCase

from fuelroute.services.station_import import locate_exit, read_stations

HEADER = "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"
PLACES = {("bigcabin", "OK"): (36.54, -95.22)}
EXITS = {("OK", "44", "283"): [(36.56, -95.21), (30.0, -90.0)]}


class StationImportTests(TestCase):
    def load(self, *rows):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "prices.csv"
            path.write_text(HEADER + "\n".join(rows), encoding="utf-8")
            return read_stations(path, PLACES, EXITS)

    def test_uses_the_exit_nearest_to_the_city(self):
        stations, _ = self.load('7,WOODSHED,"I-44, EXIT 283 & US-69",Big Cabin   ,OK,307,3.007')
        self.assertEqual((stations[0].latitude, stations[0].longitude), (36.56, -95.21))
        self.assertEqual((stations[0].city, stations[0].precision), ("Big Cabin", "exit"))

    def test_falls_back_to_the_city(self):
        stations, _ = self.load("7,WOODSHED,US-69,Big Cabin,OK,307,3.007")
        self.assertEqual((stations[0].latitude, stations[0].precision), (36.54, "city"))

    def test_merges_repeated_stations_at_their_median_price(self):
        row = "7,WOODSHED,US-69,Big Cabin,OK,307,"
        stations, _ = self.load(row + "3.10", row + "9.99", row + "3.20")
        self.assertEqual([s.price for s in stations], [Decimal("3.20")])

    def test_skips_canada_and_bad_rows(self):
        stations, report = self.load(
            "1,A,HWY-400,Concord,ON,1,3.1",
            "2,B,US-69,Big Cabin,OK,1,n/a",
            "3,C,US-69,Nowhere,OK,1,3.1",
            "4,D,US-69,Big Cabin,OK,1,NaN",
            "5,E,US-69,Big Cabin,OK,1,-1",
            "0,F,US-69,Big Cabin,OK,1,3.1",
        )
        self.assertEqual(stations, [])
        self.assertEqual((report["outside_usa"], report["invalid"], report["unlocated"]), (1, 4, 1))

    def test_exit_may_be_abbreviated(self):
        point = locate_exit("I-44 EX 283", "OK", (36.54, -95.22), EXITS)
        self.assertEqual(point, (36.56, -95.21))

    def test_an_exit_far_from_the_city_is_ignored(self):
        exits = {("OK", "44", "283"): [(30.0, -90.0)]}
        self.assertIsNone(locate_exit("I-44, EXIT 283", "OK", (36.54, -95.22), exits))

    def test_exit_letters(self):
        exits = {("MI", "75", "144B"): [(43.3, -83.9)], ("MI", "75", "144"): [(43.31, -83.9)]}
        city = (43.35, -83.88)
        self.assertEqual(locate_exit("I-75, EXIT 144-B", "MI", city, exits), (43.3, -83.9))
        self.assertEqual(locate_exit("I-75 Exit 144A", "MI", city, exits), (43.31, -83.9))
        self.assertIsNone(locate_exit("US-10, EXIT 144", "MI", city, exits))

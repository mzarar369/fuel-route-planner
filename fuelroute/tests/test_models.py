from django.test import SimpleTestCase

from fuelroute.models import FuelPriceImport, Place

from .helpers import station


class ModelNameTests(SimpleTestCase):
    def test_readable_names(self):
        self.assertEqual(str(station(1, 0, 3)), "Station 1, X, TX")
        self.assertEqual(str(Place(name="Dallas", state="TX")), "Dallas, TX")
        self.assertEqual(
            str(FuelPriceImport(source="a.csv", station_count=2)), "a.csv (2 stations)"
        )

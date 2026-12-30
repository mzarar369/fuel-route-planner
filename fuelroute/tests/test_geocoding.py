from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import TestCase

from fuelroute.exceptions import LocationError, UpstreamError
from fuelroute.models import Place
from fuelroute.services.geocoding import geocode

from .helpers import json_answer


@patch("fuelroute.services.geocoding.session.get")
class GeocodingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for key, name, state, population in [
            ("dallas", "Dallas", "TX", 1_300_000),
            ("dallas", "Dallas", "GA", 14_000),
            ("75201", "Dallas", "TX", 0),
            ("10001", "New York", "NY", 0),
            ("newyork", "New York", "NY", 8_000_000),
            ("portwashington", "Port Washington", "NY", 16_000),
            ("washington", "Washington", "DC", 600_000),
            ("corona", "Corona", "CA", 164_000),
            ("coronaca", "Coronaca", "SC", 200),
            ("77002", "Houston", "TX", 0),
            ("berlin", "Berlin", "NH", 9_000),
        ]:
            Place.objects.create(
                key=key, name=name, state=state, population=population, latitude=40, longitude=-90
            )

    def setUp(self):
        cache.clear()

    def test_understands_common_spellings_without_an_outside_call(self, get):
        for text, label in {
            "Dallas, TX": "Dallas, TX",
            "dallas texas": "Dallas, TX",
            "Dallas": "Dallas, TX",  # the larger one
            "Dallas, Georgia": "Dallas, GA",
            "Dallas, TX, USA": "Dallas, TX",
            "75201": "Dallas, TX 75201",
            "75201-1234": "Dallas, TX 75201",
            "Dallas, TX 75201": "Dallas, TX 75201",
            "Dallas TX 75201-1234": "Dallas, TX 75201",
            "Dallas 75201": "Dallas, TX 75201",
            "Dallas, TX 99999": "Dallas, TX",  # unknown ZIP code
            "Dallas, TX 10001": "Dallas, TX",  # ZIP code of another state
            "New York": "New York, NY",
            "New York New York": "New York, NY",
            "Port Washington": "Port Washington, NY",
            "Corona CA": "Corona, CA",
            "corona ca": "Corona, CA",
            "Corona, CA": "Corona, CA",
            "Coronaca": "Coronaca, SC",
            "Coronaca SC": "Coronaca, SC",
            "Dallas, TX 77002": "Dallas, TX",  # ZIP code of another city
            "Berlin 10001": "Berlin, NH",
            "Little Dallas, TX 75201": "Dallas, TX 75201",  # unlisted name, right state
            "Washington, District of Columbia": "Washington, DC",
            "Washington DC": "Washington, DC",
        }.items():
            with self.subTest(text):
                self.assertEqual(geocode(text).label, label)
        get.assert_not_called()

    def test_coordinates(self, get):
        self.assertEqual(geocode(" 40.7128 , -74.0060 ").point, (40.7128, -74.006))
        for text in ("91,-74", "40,-181", "51.5,-0.12"):
            with self.subTest(text), self.assertRaises(LocationError):
                geocode(text)

    def test_unknown_places(self, get):
        for text in ("Toronto, ON", "Dallas, Paris", "Nowhere", "Nowhere 75201", "Nowhere TX"):
            with self.subTest(text), self.assertRaises(LocationError):
                geocode(text)
        get.assert_not_called()

    def test_street_addresses_are_looked_up_once(self, get):
        match = {"matchedAddress": "1 MAIN ST", "coordinates": {"x": -90.5, "y": 40.5}}
        get.return_value = json_answer({"result": {"addressMatches": [match]}})
        for _ in range(2):
            self.assertEqual(geocode("1 Main St, Dallas, TX 75201").point, (40.5, -90.5))
        self.assertEqual(get.call_count, 1)

    def test_an_address_that_does_not_exist(self, get):
        get.return_value = json_answer({"result": {"addressMatches": []}})
        with self.assertRaises(LocationError):
            geocode("1 Nowhere St, Dallas, TX")

    def test_a_broken_geocoder_is_reported_without_logging_the_address(self, get):
        for bad in (
            {"side_effect": requests.Timeout("1 Main St")},
            {"side_effect": None, "return_value": json_answer({"result": None})},
            {"return_value": json_answer({"result": {"addressMatches": [{"x": 1}]}})},
        ):
            get.configure_mock(**bad)
            with self.subTest(bad), self.assertLogs("fuelroute", "WARNING") as logs:
                with self.assertRaises(UpstreamError):
                    geocode("1 Main St, Dallas, TX")
                self.assertNotIn("Main", " ".join(logs.output))

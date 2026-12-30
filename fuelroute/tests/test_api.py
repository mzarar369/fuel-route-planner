from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from fuelroute.models import FuelPriceImport, FuelStation, Place
from fuelroute.services.stations import get_station_index

from .helpers import json_answer, osrm_answer

SESSION_GET = "fuelroute.services.routing.session.get"


class RouteApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for key, name, state, lng in [
            ("alpha", "Alpha", "NE", -100.0),
            ("omega", "Omega", "OH", -85.0),
            ("68001", "Alpha", "NE", -100.0),
        ]:
            Place.objects.create(key=key, name=name, state=state, latitude=40.0, longitude=lng)
        for opis_id, lng, price, latitude in [
            (1, -99.9, "3.50", 40.0),
            (2, -96.25, "3.00", 40.02),  # mile 200, cheap
            (3, -88.75, "3.40", 40.0),  # mile 600
            (4, -95.0, "1.00", 41.0),  # cheapest, but 69 miles off the route
        ]:
            FuelStation.objects.create(
                opis_id=opis_id, name=f"Station {opis_id}", address="I-80", city="X", state="NE",
                price=price, latitude=latitude, longitude=lng, precision="exit",
            )  # fmt: skip
        FuelPriceImport.objects.create(source="test", station_count=4)

    def setUp(self):
        cache.clear()
        get_station_index.cache_clear()  # rolled-back tests reuse import ids

    def get(self, name="route", **params):
        params = {"start": "Alpha, NE", "finish": "Omega, OH"} | params
        return self.client.get(reverse(name), params)

    @patch(SESSION_GET)
    def test_plans_the_cheapest_trip_with_one_routing_call(self, get):
        get.return_value = osrm_answer()
        response = self.get()
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(get.call_count, 1)
        self.assertEqual(body["meta"]["routing_api_calls"], 1)
        self.assertEqual([s["station_id"] for s in body["fuel_stops"]], [1, 2, 3])
        self.assertAlmostEqual(body["fuel"]["gallons_purchased"], 80, places=1)
        self.assertAlmostEqual(body["fuel"]["total_cost_usd"], 20 * 3.5 + 50 * 3 + 10 * 3.4, 0)
        self.assertEqual(
            body["fuel"]["total_cost_usd"],
            round(
                sum(stop["cost_usd"] for stop in body["fuel_stops"])
                + body["fuel"]["before_first_stop"]["cost_usd"],
                2,
            ),
        )
        self.assertEqual(body["route_geojson"]["coordinates"][0], [-100.0, 40.0])

    @patch(SESSION_GET)
    def test_repeat_requests_and_the_map_use_the_cache(self, get):
        get.return_value = osrm_answer()
        body = self.get().json()
        self.assertEqual(self.get(start="68001").json()["meta"]["routing_api_calls"], 0)
        page = self.client.get(body["map_url"])
        self.assertContains(page, "Station 2")
        self.assertEqual(page["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertEqual(get.call_count, 1)

    @patch(SESSION_GET)
    def test_new_prices_replace_cached_plans_without_a_new_routing_call(self, get):
        get.return_value = osrm_answer()
        before = self.get().json()["fuel"]["total_cost_usd"]
        FuelStation.objects.update(price="2.00")
        FuelPriceImport.objects.create(source="new", station_count=4)
        self.assertLess(self.get().json()["fuel"]["total_cost_usd"], before)
        self.assertEqual(get.call_count, 1)

    @patch(SESSION_GET)
    def test_full_tank_costs_less(self, get):
        get.return_value = osrm_answer()
        fuel = self.get(starting_fuel_gallons=50).json()["fuel"]
        self.assertAlmostEqual(fuel["gallons_purchased"], 30, places=1)

    @patch(SESSION_GET)
    def test_falls_back_to_the_second_routing_server(self, get):
        get.side_effect = [requests.ConnectionError("down"), osrm_answer()]
        self.assertEqual(self.get().json()["meta"]["routing_api_calls"], 2)

    @patch(SESSION_GET, side_effect=requests.Timeout("slow"))
    def test_reports_an_unavailable_routing_service(self, get):
        response = self.get()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "upstream_unavailable")

    @patch(SESSION_GET)
    def test_no_road_between_the_places(self, get):
        get.return_value = json_answer({"code": "NoRoute"}, 400)
        self.assertEqual(self.get().json()["error"]["code"], "no_route")

    @patch(SESSION_GET)
    def test_no_station_within_range(self, get):
        get.return_value = osrm_answer(miles=3000)
        response = self.get()
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "no_feasible_fuel_plan")

    @patch(SESSION_GET)
    def test_bad_input_never_reaches_the_routing_api(self, get):
        cases = [
            ({"start": ""}, "invalid_request"),
            ({"starting_fuel_gallons": "51"}, "invalid_request"),
            ({"starting_fuel_gallons": "nan"}, "invalid_request"),
            ({"finish": "Toronto, ON"}, "invalid_location"),
            ({"finish": "43.65,-79.38"}, "invalid_location"),
            ({"finish": "Alpha, Nebraska"}, "invalid_location"),
        ]
        for params, code in cases:
            with self.subTest(params):
                response = self.get(**params)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"]["code"], code)
        get.assert_not_called()

    @patch(SESSION_GET)
    def test_street_address_uses_the_census_geocoder(self, get):
        match = {"matchedAddress": "1 MAIN ST, ALPHA, NE", "coordinates": {"x": -100.0, "y": 40.0}}
        census = json_answer({"result": {"addressMatches": [match]}})
        get.side_effect = [census, osrm_answer()]
        body = self.get(start="1 Main St, Alpha, NE").json()
        self.assertEqual(body["start"]["name"], "1 MAIN ST, ALPHA, NE")

    def test_errors_on_the_map_page_are_readable_and_escaped(self):
        page = self.get("route-map", start="<script>alert()</script>")
        self.assertContains(page, "was not found", status_code=400)
        self.assertNotContains(page, "<script>alert", status_code=400)

    @patch(SESSION_GET)
    def test_map_sends_a_strict_content_security_policy(self, get):
        get.return_value = osrm_answer()
        page = self.get("route-map")
        policy = page["Content-Security-Policy"]
        self.assertIn("default-src 'none'", policy)
        self.assertNotIn("unsafe", policy)
        nonce = policy.split("'nonce-")[1].split("'")[0]
        self.assertContains(page, f'nonce="{nonce}"', count=4)
        self.assertEqual(page["X-Frame-Options"], "DENY")

    @patch("rest_framework.throttling.AnonRateThrottle.get_rate", return_value="2/min")
    def test_rate_limit_ignores_a_forged_client_address(self, _):
        codes = [
            self.client.get(reverse("route"), headers={"x-forwarded-for": f"10.0.0.{i}"})
            for i in range(3)
        ]
        self.assertEqual([r.status_code for r in codes], [400, 400, 429])
        self.assertEqual(codes[-1].json()["error"]["code"], "throttled")
        self.assertIn("Retry-After", codes[-1])

    def test_only_reading_is_allowed(self):
        response = self.client.post(reverse("route"))
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.json()["error"]["code"], "method_not_allowed")

    @patch(SESSION_GET, side_effect=requests.ConnectionError("/driving/-100.0,40.0"))
    def test_logs_do_not_contain_the_users_location(self, _):
        with self.assertLogs("fuelroute", "WARNING") as logs:
            self.get()
        self.assertNotIn("-100.0", " ".join(logs.output))

    @patch(SESSION_GET)
    def test_a_trip_uses_few_queries(self, get):
        get.return_value = osrm_answer()
        self.get()
        with self.assertNumQueries(3):  # price version, start, finish
            self.get()

    @patch(SESSION_GET)
    def test_an_unexpected_failure_is_not_disguised(self, get):
        get.return_value = osrm_answer()
        self.client.raise_request_exception = False
        with (
            patch("fuelroute.views.plan_trip", side_effect=RuntimeError("bug")),
            self.assertLogs("django.request", "ERROR"),
        ):
            self.assertEqual(self.get().status_code, 500)


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": "redis://127.0.0.1:1/0",  # nothing listens here
        }
    }
)
class RedisOutageTests(SimpleTestCase):
    def test_api_and_map_answer_503(self):
        query = {"start": "Alpha", "finish": "Omega"}
        with self.assertLogs("fuelroute", "ERROR"):
            response = self.client.get(reverse("route"), query)
            page = self.client.get(reverse("route-map"), query)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "upstream_unavailable")
        self.assertContains(page, "temporarily unavailable", status_code=503)

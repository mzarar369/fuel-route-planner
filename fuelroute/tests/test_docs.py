from io import StringIO

from django.core.management import call_command
from django.test import SimpleTestCase
from django.urls import reverse

from fuelroute.serializers import TripPlanSerializer
from fuelroute.services.geocoding import Location
from fuelroute.services.planner import _build_plan
from fuelroute.services.presentation import present_location

from .helpers import START, station_index, straight_route


class ContractTests(SimpleTestCase):
    def test_the_serializer_returns_everything_the_planner_produces(self):
        """A field that is missing from the serializers would silently disappear."""
        plan = {
            "start": present_location(START),
            "finish": present_location(Location("Finish", 34.0, -95.0)),
            **_build_plan(straight_route(300), START, station_index((60, 3)), 1.0),
            "map_url": "http://testserver/map",
            "meta": {"routing_api_calls": 1, "response_time_ms": 1.0},
        }
        self.assertTrue(plan["fuel_stops"] and plan["warnings"])
        self.assertEqual(TripPlanSerializer(plan).data, plan)


class SchemaTests(SimpleTestCase):
    def schema(self):
        return self.client.get(reverse("schema")).json()

    def test_schema_is_valid_and_free_of_warnings(self):
        call_command("spectacular", "--validate", "--fail-on-warn", stdout=StringIO())

    def test_describes_parameters_and_answers(self):
        operation = self.schema()["paths"]["/api/v1/route/"]["get"]
        required = {p["name"]: p.get("required", False) for p in operation["parameters"]}
        self.assertEqual(required, {"start": True, "finish": True, "starting_fuel_gallons": False})
        self.assertEqual(set(operation["responses"]), {"200", "400", "422", "429", "503"})

    def test_lists_only_the_public_endpoints(self):
        self.assertEqual(set(self.schema()["paths"]), {"/api/v1/route/", "/api/v1/route/map/"})


class DocsPageTests(SimpleTestCase):
    def test_may_call_this_api_but_run_no_foreign_script(self):
        page = self.client.get(reverse("docs"))
        self.assertContains(page, reverse("schema"))
        policy = page["Content-Security-Policy"]
        self.assertIn("connect-src 'self'", policy)
        self.assertNotIn("unsafe", policy)
        nonce = policy.split("'nonce-")[1].split("'")[0]
        self.assertContains(page, f'nonce="{nonce}"', count=3)
        self.assertContains(page, "integrity=", count=2)

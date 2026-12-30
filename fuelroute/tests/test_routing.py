from unittest.mock import patch

import numpy as np
import requests
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from fuelroute.exceptions import NoRouteError, UpstreamError
from fuelroute.services.routing import get_route

from .helpers import json_answer, osrm_answer, straight_route

START, FINISH = (40.0, -100.0), (40.0, -85.0)


@patch("fuelroute.services.routing.session.get")
class RoutingTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_reads_the_route_and_caches_it(self, get):
        get.return_value = osrm_answer(miles=800)
        route, calls = get_route(START, FINISH)
        self.assertEqual(calls, 1)
        self.assertAlmostEqual(route.distance_miles, 800, places=3)
        self.assertAlmostEqual(route.miles[-1], 800, places=3)
        self.assertEqual(route.duration_hours, 12.5)
        self.assertEqual(len(route.points), 2)  # a straight road needs no more
        self.assertEqual(get_route(START, FINISH)[1], 0)
        self.assertEqual(get.call_count, 1)

    def test_sends_longitude_first(self, get):
        get.return_value = osrm_answer()
        get_route(START, FINISH)
        self.assertIn("/driving/-100.0,40.0;-85.0,40.0", get.call_args.args[0])

    def test_uses_the_second_server_after_any_kind_of_bad_answer(self, get):
        incomplete = json_answer({"code": "Ok", "routes": [{}], "waypoints": []})
        for bad in (
            requests.ConnectionError("down"),
            incomplete,
            json_answer({"code": "Ok"}),
            json_answer(["unexpected"]),
            json_answer({"code": "TooBig"}, 400),
        ):
            with self.subTest(bad=bad), self.assertLogs("fuelroute", "WARNING"):
                cache.clear()
                get.side_effect = [bad, osrm_answer()]
                self.assertEqual(get_route(START, FINISH)[1], 2)

    def test_a_malformed_answer_is_explained_in_the_log(self, get):
        get.return_value = json_answer({"code": "Ok", "routes": [{}], "waypoints": [{}, {}]})
        with self.assertLogs("fuelroute", "WARNING") as logs, self.assertRaises(UpstreamError):
            get_route(START, FINISH)
        self.assertIn("KeyError('geometry')", logs.output[0])

    def test_an_empty_line_is_a_malformed_answer(self, get):
        answer = osrm_answer().json()
        answer["routes"][0]["geometry"] = ""
        get.return_value = json_answer(answer)
        with self.assertLogs("fuelroute", "WARNING"), self.assertRaises(UpstreamError):
            get_route(START, FINISH)

    def test_our_own_bugs_are_not_blamed_on_the_server(self, get):
        get.return_value = osrm_answer()
        with (
            patch("fuelroute.services.routing.simplify", side_effect=TypeError("bug")),
            self.assertRaisesMessage(TypeError, "bug"),
        ):
            get_route(START, FINISH)

    def test_a_stricter_road_limit_applies_to_cached_routes(self, get):
        get.return_value = osrm_answer(gaps=(5, 3_219))  # two miles
        get_route(START, FINISH)
        with override_settings(MAX_MILES_TO_ROAD=1), self.assertRaises(NoRouteError):
            get_route(START, FINISH)

    def test_gives_up_when_every_server_fails(self, get):
        get.return_value = json_answer({"code": "Ok", "routes": []})
        with self.assertLogs("fuelroute", "WARNING"), self.assertRaises(UpstreamError):
            get_route(START, FINISH)

    def test_no_route_is_final(self, get):
        get.return_value = json_answer({"code": "NoRoute"}, 400)
        with self.assertRaises(NoRouteError):
            get_route(START, FINISH)
        self.assertEqual(get.call_count, 1)

    def test_refuses_a_place_far_from_any_road(self, get):
        get.return_value = osrm_answer(gaps=(5, 96_561))
        with self.assertRaisesMessage(NoRouteError, "The finish is 60 miles from"):
            get_route(START, FINISH)

    def test_both_ends_on_the_same_spot_of_road(self, get):
        answer = osrm_answer(miles=0).json()
        answer["routes"][0]["geometry"] = "_izlhA~rlgdF??"
        get.return_value = json_answer(answer)
        self.assertEqual(get_route(START, FINISH)[0].distance_miles, 0)


class RouteSampleTests(SimpleTestCase):
    def test_samples_are_evenly_spaced_and_include_both_ends(self):
        points, miles = straight_route(10).sample(0.5)
        np.testing.assert_allclose(miles, np.arange(0, 10.5, 0.5))
        self.assertEqual(len(points), 21)

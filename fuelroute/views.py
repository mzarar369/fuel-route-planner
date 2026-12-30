import time
from urllib.parse import urlencode

from django.conf import settings
from django.urls import reverse
from django.utils.csp import CSP
from django.utils.decorators import method_decorator
from django.views.decorators.csp import csp_override
from django.views.generic import TemplateView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework.renderers import TemplateHTMLRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import ErrorSerializer, TripPlanSerializer, TripQuerySerializer
from .services.planner import plan_trip

ERRORS = dict.fromkeys((400, 422, 429, 503), ErrorSerializer)


class TripView(APIView):
    """Reads the trip from the query string. Errors go to exceptions.exception_handler."""

    def plan(self, request):
        query = TripQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        plan, calls = plan_trip(**query.validated_data)
        return plan, calls, query.validated_data


class RouteView(TripView):
    @extend_schema(
        operation_id="plan_route",
        summary="Plan a trip with the cheapest fuel stops",
        description=(
            "Returns the driving route, where to refuel, how much to buy at each stop and the "
            "total fuel cost, for a vehicle with a 500 mile range that does 10 miles per gallon."
        ),
        parameters=[TripQuerySerializer],
        responses={200: TripPlanSerializer, **ERRORS},
        examples=[
            OpenApiExample(
                "Unknown place",
                value={
                    "error": {
                        "code": "invalid_location",
                        "message": '"Toronto, ON" was not found in the USA.',
                        "field": "start",
                    }
                },
                response_only=True,
                status_codes=["400"],
            )
        ],
    )
    def get(self, request):
        started = time.perf_counter()
        plan, calls, query = self.plan(request)
        map_url = request.build_absolute_uri(f"{reverse('route-map')}?{urlencode(query)}")
        meta = {
            "routing_api_calls": calls,
            "response_time_ms": round((time.perf_counter() - started) * 1000, 1),
        }
        return Response(TripPlanSerializer({**plan, "map_url": map_url, "meta": meta}).data)


class RouteMapView(TripView):
    renderer_classes = [TemplateHTMLRenderer]
    template_name = "fuelroute/map.html"

    @extend_schema(
        operation_id="show_route_map",
        summary="Show the same trip on an interactive map",
        description="An HTML page for a browser. It is served from cache after a plan_route call.",
        parameters=[TripQuerySerializer],
        responses={(200, "text/html"): OpenApiTypes.STR},
    )
    def get(self, request):
        plan, _, _ = self.plan(request)
        return Response({"plan": plan})


# Swagger UI also has to fetch the schema and call the API, which the site-wide policy forbids.
@method_decorator(csp_override({**settings.SECURE_CSP, "connect-src": [CSP.SELF]}), "dispatch")
class DocsView(TemplateView):
    template_name = "fuelroute/docs.html"

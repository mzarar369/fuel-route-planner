"""The public contract of the API: what comes in, what goes out, and the generated docs."""

from django.conf import settings
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import FuelStation


class TripQuerySerializer(serializers.Serializer):
    start = serializers.CharField(
        max_length=200,
        help_text='"City, ST", a city, a ZIP code, "lat,lng" or a street address in the USA.',
    )
    finish = serializers.CharField(max_length=200, help_text="Same formats as start.")
    starting_fuel_gallons = serializers.FloatField(
        default=0.0,
        min_value=0,
        help_text="Fuel already in the tank. Only fuel beyond this is charged.",
    )

    def validate_starting_fuel_gallons(self, value):
        tank = settings.VEHICLE_RANGE_MILES / settings.VEHICLE_MPG
        if not value <= tank:  # also rejects NaN
            raise serializers.ValidationError(f"The tank holds {tank:g} gallons.")
        return value


class LocationSerializer(serializers.Serializer):
    name = serializers.CharField()
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()


class RouteSummarySerializer(serializers.Serializer):
    distance_miles = serializers.FloatField()
    duration_hours = serializers.FloatField()


class FuelBeforeFirstStopSerializer(serializers.Serializer):
    gallons = serializers.FloatField()
    cost_usd = serializers.FloatField()


class FuelSummarySerializer(serializers.Serializer):
    total_cost_usd = serializers.FloatField()
    gallons_purchased = serializers.FloatField()
    gallons_used = serializers.FloatField()
    average_price_per_gallon = serializers.FloatField(allow_null=True)
    stop_count = serializers.IntegerField()
    before_first_stop = FuelBeforeFirstStopSerializer(
        help_text="Fuel burned to reach the first stop, charged at that stop's price."
    )


class VehicleSerializer(serializers.Serializer):
    range_miles = serializers.FloatField()
    miles_per_gallon = serializers.FloatField()
    starting_fuel_gallons = serializers.FloatField()


class FuelStopSerializer(serializers.Serializer):
    order = serializers.IntegerField()
    station_id = serializers.IntegerField(help_text="OPIS Truckstop ID from the price file.")
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    location_precision = serializers.ChoiceField(choices=FuelStation.Precision.choices)
    miles_from_start = serializers.FloatField()
    miles_from_route = serializers.FloatField()
    price_per_gallon = serializers.FloatField()
    gallons = serializers.FloatField()
    cost_usd = serializers.FloatField()


@extend_schema_field(
    {
        "type": "array",
        "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
        "example": [[-74.00597, 40.71427], [-118.24368, 34.05223]],
    }
)
class CoordinatesField(serializers.Field):
    """[longitude, latitude] pairs, passed through as they are: there can be thousands."""

    def to_representation(self, value):
        return value


class LineStringSerializer(serializers.Serializer):
    type = serializers.CharField(help_text="Always LineString.")
    coordinates = CoordinatesField()


class MetaSerializer(serializers.Serializer):
    routing_api_calls = serializers.IntegerField(help_text="0 when the route was cached.")
    response_time_ms = serializers.FloatField()


class TripPlanSerializer(serializers.Serializer):
    start = LocationSerializer()
    finish = LocationSerializer()
    route = RouteSummarySerializer()
    fuel = FuelSummarySerializer()
    vehicle = VehicleSerializer()
    fuel_stops = FuelStopSerializer(many=True)
    warnings = serializers.ListField(child=serializers.CharField())
    map_url = serializers.URLField(help_text="An interactive map of this trip.")
    route_geojson = LineStringSerializer()
    meta = MetaSerializer()


class ErrorDetailSerializer(serializers.Serializer):
    code = serializers.CharField(help_text="Stable, for programs to act on.")
    message = serializers.CharField(help_text="For people to read.")
    field = serializers.CharField(required=False, help_text="The parameter that was not usable.")
    fields = serializers.DictField(
        child=serializers.ListField(child=serializers.CharField()),
        required=False,
        help_text="Validation messages for each parameter.",
    )


class ErrorSerializer(serializers.Serializer):
    error = ErrorDetailSerializer()

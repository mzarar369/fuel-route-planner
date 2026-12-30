"""Domain errors, and the one place that turns any error into an API response."""

import logging

from redis.exceptions import RedisError
from rest_framework import exceptions, views
from rest_framework.response import Response

logger = logging.getLogger(__name__)


class PlanningError(Exception):
    """A problem worth explaining to the API client."""

    status_code = 422
    code = "planning_error"
    field = None


class LocationError(PlanningError):
    status_code = 400
    code = "invalid_location"

    def __init__(self, message, field=None):
        super().__init__(message)
        self.field = field


class NoRouteError(PlanningError):
    code = "no_route"


class OutOfRangeError(PlanningError):
    code = "no_feasible_fuel_plan"


class UpstreamError(PlanningError):
    status_code = 503
    code = "upstream_unavailable"


def exception_handler(error, context):
    """Give every error the shape {"error": {"code", "message", ...}}."""
    if isinstance(error, RedisError):
        # Without the cache there is no rate limit either, so refuse rather than let
        # unlimited traffic through to the free routing API.
        logger.error("Redis is unavailable: %s", type(error).__name__)
        error = UpstreamError("The service is temporarily unavailable. Please try again shortly.")
    if isinstance(error, PlanningError):
        body = {"code": error.code, "message": str(error)}
        if error.field:
            body["field"] = error.field
        return Response({"error": body}, status=error.status_code)

    # Keeps headers such as Retry-After.
    response = views.exception_handler(error, context)
    if response is None:
        return None  # a bug: let Django log it and answer 500
    if isinstance(error, exceptions.ValidationError):
        body = {
            "code": "invalid_request",
            "message": "Check these fields: " + ", ".join(error.detail) + ".",
            "fields": error.detail,
        }
    else:
        body = {"code": error.get_codes(), "message": str(error.detail)}
    response.data = {"error": body}
    return response

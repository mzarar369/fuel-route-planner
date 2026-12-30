"""Resolves user input to a point, without an external call in the common cases."""

import hashlib
import logging
import re
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from fuelroute.exceptions import LocationError, UpstreamError
from fuelroute.models import Place

from .geo import is_in_usa
from .names import place_key, state_code
from .routing import MALFORMED, session

logger = logging.getLogger(__name__)

_COORDINATES = re.compile(r"\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*")
_ZIP = re.compile(r"\d{5}(?:-\d{4})?")
_CITY_AND_ZIP = re.compile(r"(\D+?)[\s,]+(\d{5})(?:-\d{4})?")
# The geocoder needs a street address, so a ZIP code alone is not worth a call.
_HOUSE_NUMBER = re.compile(r"\d.*[A-Za-z]")
_COUNTRY = re.compile(r"[\s,]+(?:USA|U\.S\.A\.|US|United States(?: of America)?)\s*$", re.I)


@dataclass(frozen=True)
class Location:
    label: str
    latitude: float
    longitude: float

    @property
    def point(self):
        return self.latitude, self.longitude


def geocode(text):
    """Accepts "lat,lng", a ZIP code, "City, State", a city name, or a street address."""
    if match := _COORDINATES.fullmatch(text):
        return _from_coordinates(float(match[1]), float(match[2]))
    text = _COUNTRY.sub("", text).strip(" ,")
    location = _from_places(text)
    if location is None and _HOUSE_NUMBER.search(text):
        location = _from_census(text)
    if location is None:
        raise LocationError(
            f'"{text}" was not found in the USA. Try "City, ST", a ZIP code, '
            'a full street address, or "latitude,longitude".'
        )
    return location


def _from_coordinates(latitude, longitude):
    if abs(latitude) > 90 or abs(longitude) > 180:
        raise LocationError("Coordinates must be given as latitude,longitude.")
    if not is_in_usa(latitude, longitude):
        raise LocationError("These coordinates are not within the USA.")
    return Location(f"{latitude:.5f}, {longitude:.5f}", latitude, longitude)


def _from_places(text):
    if _ZIP.fullmatch(text):
        place = _find_place(text[:5])
    elif match := _CITY_AND_ZIP.fullmatch(text):
        place = _find_city_with_zip(match[1], match[2])
    else:
        place = _find_city(text)
    if place is None:
        return None
    zip_suffix = f" {place.key}" if place.key.isdigit() else ""
    label = f"{place.name}, {place.state}{zip_suffix}"
    return Location(label, place.latitude, place.longitude)


def _find_city_with_zip(text, zip_code):
    """The ZIP code is the more exact of the two, as long as both mean the same place."""
    by_zip = _find_place(zip_code)
    city, state = _split_state(text)
    if by_zip is None or state not in (None, by_zip.state):
        return _find_city(text)
    if place_key(by_zip.name) == place_key(city):
        return by_zip
    # Another name: trust the city. A ZIP code in the right state still helps if the city
    # is not listed, because the post office may use a different name for it.
    return _find_city(text) or (by_zip if state else None)


def _find_city(text):
    city, state = _split_state(text)
    in_state = (place_key(city), state)
    if state is None or "," in text:
        return _find_place(*in_state)
    # "Corona CA" is in California, although South Carolina has a Coronaca. But "Port
    # Washington" is a full name, and only then possibly a "Port" in Washington state.
    full_name = (place_key(text), None)
    ends_with_code = len(text.split()[-1]) == 2
    first, second = (in_state, full_name) if ends_with_code else (full_name, in_state)
    return _find_place(*first) or _find_place(*second)


def _find_place(key, state=None):
    places = Place.objects.filter(key=key)
    if state:
        places = places.filter(state=state)
    return places.order_by("-population", "state").first()


def _split_state(text):
    """'Dallas, TX' and 'Dallas Texas' both become ('Dallas', 'TX')."""
    if "," in text:
        city, _, state = text.rpartition(",")
        if code := state_code(state):
            return city, code
        return text, None
    words = text.split()
    for size in (3, 2, 1):  # "District of Columbia", "New York", "Texas"
        if len(words) > size and (code := state_code(" ".join(words[-size:]))):
            return " ".join(words[:-size]), code
    return text, None


def _from_census(address):
    key = "census:" + hashlib.sha256(place_key(address).encode()).hexdigest()
    if location := cache.get(key):
        return location
    params = {"address": address, "benchmark": "Public_AR_Current", "format": "json"}
    try:
        response = session.get(
            settings.CENSUS_GEOCODER_URL,
            params=params,
            timeout=settings.HTTP_TIMEOUT_SECONDS,
            allow_redirects=False,
        )
        response.raise_for_status()
        matches = response.json()["result"]["addressMatches"]
        if not matches:
            return None
        point = matches[0]["coordinates"]
        location = Location(matches[0]["matchedAddress"], float(point["y"]), float(point["x"]))
    except (requests.RequestException, *MALFORMED) as error:
        # The error text would contain the user's address, so log only its type.
        logger.warning("Census geocoder failed: %s", type(error).__name__)
        raise UpstreamError(
            'The address lookup service is unavailable. "City, ST" and ZIP codes still work.'
        ) from error
    cache.set(key, location, settings.ROUTE_CACHE_SECONDS)
    return location

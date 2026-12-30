import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")  # real environment variables win over the file


def env_list(name, default):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


def env_bool(name, default):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes")


# Secure by default: development has to be switched on, production does not.
DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY is not set. For local development, copy .env.example to .env."
    )
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = ["rest_framework", "drf_spectacular", "fuelroute"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.common.CommonMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.csp"]},
    }
]

DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}", conn_max_age=600, conn_health_checks=True
    )
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

if os.environ.get("REDIS_URL"):
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": os.environ["REDIS_URL"],
            # Fail fast: a stuck cache must not hold every request.
            "OPTIONS": {"socket_connect_timeout": 1, "socket_timeout": 2},
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# How many reverse proxies stand in front of the app. With 0, X-Forwarded-* headers are
# ignored, so a client cannot dodge the rate limit by inventing an address.
TRUSTED_PROXIES = int(os.environ.get("DJANGO_TRUSTED_PROXIES", "0"))

REST_FRAMEWORK = {
    "EXCEPTION_HANDLER": "fuelroute.exceptions.exception_handler",
    "NUM_PROXIES": TRUSTED_PROXIES,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    # Protects the free routing API as much as this one.
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.AnonRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"anon": "60/min"},
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Fuel route API",
    "DESCRIPTION": "Plans a drive in the USA with the cheapest fuel stops along the way.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True

# OpenStreetMap's tile servers reject requests that carry no Referer, and Django's
# default policy ("same-origin") strips it from cross-origin requests.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_CSP = {
    "default-src": [CSP.NONE],
    "script-src": [CSP.NONCE],
    "style-src": [CSP.NONCE],
    "img-src": [CSP.SELF, "data:", "https://tile.openstreetmap.org"],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.NONE],
    "frame-ancestors": [CSP.NONE],
}
X_FRAME_OPTIONS = "DENY"

if env_bool("DJANGO_HTTPS", not DEBUG):
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    if TRUSTED_PROXIES:
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

SILENCED_SYSTEM_CHECKS = [
    "security.W003",  # CSRF: the API is read-only and uses no cookies or sessions
    "security.W005",  # HSTS for subdomains and preloading are the domain owner's decision
    "security.W021",
]

# --- Fuel route planner -----------------------------------------------------------
VEHICLE_RANGE_MILES = 500
VEHICLE_MPG = 10

# How far off the route a station may be and still be considered.
STATION_CORRIDOR_MILES = 8
# A truck that starts without fuel makes its first stop within this many miles, or within
# this many miles of the first station if that one is further away.
FIRST_STOP_ZONE_MILES = 50
# With no station along the route, the nearest one to the start sets the price, up to here.
NEAREST_STATION_LIMIT_MILES = 150
# A start or finish further than this from any road is refused.
MAX_MILES_TO_ROAD = 5
# What pulling over is worth, in dollars. It stops the optimizer from splitting a
# trip into many tiny purchases to save cents. It is never added to reported costs.
STOP_PENALTY_USD = 5.0

# Tried in order; the second is only called when the first one fails.
OSRM_BASE_URLS = env_list(
    "OSRM_BASE_URLS",
    "https://router.project-osrm.org,https://routing.openstreetmap.de/routed-car",
)
CENSUS_GEOCODER_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
HTTP_TIMEOUT_SECONDS = (3, 10)
ROUTE_CACHE_SECONDS = 60 * 60 * 24

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"fuelroute": {"handlers": ["console"], "level": "INFO"}},
}

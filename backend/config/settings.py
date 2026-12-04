"""Settings for the truck routing API. Stateless service: no database, no auth."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Local development convenience: read KEY=value lines from backend/.env if present.
_env_file = BASE_DIR / ".env"
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        if "=" in _line and not _line.lstrip().startswith("#"):
            _key, _value = _line.split("=", 1)
            os.environ.setdefault(_key.strip(), _value.strip())


def env_list(name: str, default: str = "") -> list[str]:
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-not-for-production")
DEBUG = os.environ.get("DJANGO_DEBUG", "false").lower() == "true"
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
if os.environ.get("RENDER_EXTERNAL_HOSTNAME"):       # set automatically on Render
    ALLOWED_HOSTS.append(os.environ["RENDER_EXTERNAL_HOSTNAME"])

INSTALLED_APPS = [
    "corsheaders",
    "rest_framework",
    "planner",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024    # client-relayed forecasts can be about 1 MB

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {}

# Forecasts change slowly; cache them in memory so repeat searches are instant.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "OPTIONS": {"MAX_ENTRIES": 20000},
    }
}
WEATHER_CACHE_SECONDS = 60 * 60
ROUTE_CACHE_SECONDS = 15 * 60

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
}

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:5173")

USE_TZ = True
TIME_ZONE = "UTC"

# Third-party services
TOMTOM_API_KEY = os.environ.get("TOMTOM_API_KEY", "")
GEOCODE_COUNTRIES = os.environ.get("GEOCODE_COUNTRIES", "US,CA,MX")
OPEN_METEO_API_KEY = os.environ.get("OPEN_METEO_API_KEY", "")   # optional, raises rate limits

# The user enters cargo weight; road restrictions apply to gross weight, so an
# empty tractor-trailer is added when asking for a truck route.
TRUCK_TARE_LB = 35_000
TRUCK_MAX_SPEED_KMH = 105      # about 65 mph, a common governed speed for US trucks

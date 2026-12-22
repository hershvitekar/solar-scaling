"""Central settings and model assumptions.

Every number the estimate depends on lives here so it can be reviewed and
overridden from the environment without touching the model code.
"""
import os
from dotenv import load_dotenv

load_dotenv()


def _f(name: str, default: float) -> float:
    return float(os.getenv(name, default))


# Which backend answers geocoding / imagery requests: "google" or "fixture".
SOLAR_PROVIDER = os.getenv("SOLAR_PROVIDER", "google").lower()
GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY") or None
FIXTURE_DIR = os.getenv(
    "SOLAR_FIXTURE_DIR",
    os.path.join(os.path.dirname(os.path.dirname(__file__)), "tests", "fixtures"),
)

# Service area: a box around Chhatrapati Sambhajinagar. Geocodes outside it are rejected.
CITY_SUFFIX = ", Chhatrapati Sambhajinagar, Maharashtra, India"
CITY_BOUNDS = {"lat_min": 19.70, "lat_max": 20.05, "lng_min": 75.15, "lng_max": 75.55}

# Satellite tile request
IMAGE_ZOOM = 20
IMAGE_SIZE_PX = 400

# Electricity (MSEDCL residential, blended). Used to turn a bill into units.
FIXED_CHARGE_PER_MONTH = _f("FIXED_CHARGE_PER_MONTH", 130.0)   # Rs, fixed/meter charge
EFFECTIVE_TARIFF = _f("EFFECTIVE_TARIFF", 9.0)                 # Rs per unit, energy + taxes
EXPORT_TARIFF = _f("EXPORT_TARIFF", 3.0)                       # Rs per unit exported (net metering)

# Generation
SPECIFIC_YIELD = _f("SPECIFIC_YIELD", 1450.0)   # kWh per kWp per year, unshaded, this region
AREA_PER_KW_M2 = _f("AREA_PER_KW_M2", 10.0)     # shadow-free roof area per kW (MNRE norm)
DEFAULT_USABLE_FRACTION = 0.65                  # parapets, access paths, setbacks

# Cost
COST_PER_KW = _f("COST_PER_KW", 55000.0)

# Subsidy rates live in a dated data file, not in code: schemes change or end.
# Off unless the file says enabled, SUBSIDY_ENABLED=1, or a request asks for it.
SUBSIDY_CONFIG_PATH = os.getenv(
    "SUBSIDY_CONFIG", os.path.join(os.path.dirname(__file__), "data", "subsidy.json"))


def load_subsidy_config() -> dict:
    import json
    with open(SUBSIDY_CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    env = os.getenv("SUBSIDY_ENABLED")
    if env is not None:
        cfg["enabled"] = env.strip().lower() in ("1", "true", "yes", "on")
    return cfg

# Residential bounds
MIN_KW = 1.0
MAX_KW = 10.0

# Roof priors (sq ft of roof) when neither the image nor the caller gives one.
# Rough neighbourhood averages; only a fallback, and it lowers confidence.
AREA_PROFILES_SQFT = {
    "cidco": 1200,
    "garkheda": 1000,
    "ulkanagari": 1600,
    "shreya nagar": 1600,
    "osmanpura": 900,
    "shahgunj": 600,
    "samarth nagar": 1000,
}
DEFAULT_ROOF_SQFT = 1000
# A flat owner's share of a shared terrace when nothing better is known.
APARTMENT_ROOF_SHARE_SQFT = 200

# Analysis results are reused only for (almost) the same point: a neighbour's
# roof is a different roof.
IMAGE_CACHE_RADIUS_M = 3.0

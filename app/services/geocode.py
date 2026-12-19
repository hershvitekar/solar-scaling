"""Address -> location, through the configured provider, with checks."""
from dataclasses import dataclass
from typing import Optional

from .. import config

PIN = "USER_PIN"  # coordinates the user gave for their roof
PRECISE_TYPES = {"ROOFTOP", "RANGE_INTERPOLATED", PIN}


class GeocodeError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class Location:
    lat: float
    lng: float
    formatted_address: str
    location_type: str
    partial_match: bool

    @property
    def precise(self) -> bool:
        return self.location_type in PRECISE_TYPES and not self.partial_match


def build_query(address: str) -> str:
    q = " ".join(address.split())
    low = q.lower()
    if "chhatrapati sambhajinagar" not in low and "aurangabad" not in low:
        q += config.CITY_SUFFIX
    return q


def normalise(query: str) -> str:
    return " ".join(query.lower().replace(",", " , ").split())


def in_service_area(lat: float, lng: float) -> bool:
    b = config.CITY_BOUNDS
    return b["lat_min"] <= lat <= b["lat_max"] and b["lng_min"] <= lng <= b["lng_max"]


def pinned_location(lat: float, lng: float) -> Location:
    if not in_service_area(lat, lng):
        raise GeocodeError(f"The pinned location ({lat:.5f}, {lng:.5f}) is outside Chhatrapati Sambhajinagar.", 422)
    return Location(lat=lat, lng=lng, formatted_address=f"Pinned location {lat:.5f}, {lng:.5f}",
                    location_type=PIN, partial_match=False)


def parse_geocode_response(data: dict) -> Location:
    status = data.get("status")
    if status == "ZERO_RESULTS" or (status == "OK" and not data.get("results")):
        raise GeocodeError("Could not find that address.", 400)
    if status != "OK":
        msg = data.get("error_message")
        raise GeocodeError(f"Geocoding failed ({status})" + (f": {msg}" if msg else "."), 502)
    top = data["results"][0]
    loc = top["geometry"]["location"]
    result = Location(
        lat=float(loc["lat"]), lng=float(loc["lng"]),
        formatted_address=top.get("formatted_address", ""),
        location_type=top["geometry"].get("location_type", "APPROXIMATE"),
        partial_match=bool(top.get("partial_match", False)),
    )
    if not in_service_area(result.lat, result.lng):
        raise GeocodeError(
            f"The address resolved to '{result.formatted_address}', outside Chhatrapati Sambhajinagar.", 422)
    return result

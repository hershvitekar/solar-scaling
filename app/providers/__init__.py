"""Backends for the paid external calls (geocoding, satellite imagery).

Both providers speak the same shapes as Google's APIs: geocode() returns the
Geocoding API JSON body, satellite_image() returns the Static Maps PNG bytes.
That lets tests swap in recorded/synthetic fixtures without touching the app.
"""
from typing import Optional, Protocol

from .. import config


class ProviderError(Exception):
    """The backend could not be reached or is not configured."""


class Provider(Protocol):
    name: str

    def geocode(self, query: str) -> dict: ...

    def satellite_image(self, lat: float, lng: float, zoom: int, size_px: int) -> Optional[bytes]: ...


def get_provider() -> Provider:
    if config.SOLAR_PROVIDER == "fixture":
        from .fixture import FixtureProvider
        return FixtureProvider(config.FIXTURE_DIR)
    if config.SOLAR_PROVIDER == "google":
        from .google import GoogleProvider
        return GoogleProvider(config.GOOGLE_MAPS_API_KEY)
    raise ProviderError(f"Unknown SOLAR_PROVIDER '{config.SOLAR_PROVIDER}'")

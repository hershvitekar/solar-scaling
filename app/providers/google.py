from typing import Optional

import requests

from . import ProviderError

GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
STATIC_MAP_URL = "https://maps.googleapis.com/maps/api/staticmap"


class GoogleProvider:
    name = "google"

    def __init__(self, api_key: Optional[str]):
        self.api_key = api_key

    def _require_key(self):
        if not self.api_key:
            raise ProviderError("GOOGLE_MAPS_API_KEY is not set, so addresses cannot be located.")

    def geocode(self, query: str) -> dict:
        self._require_key()
        try:
            r = requests.get(GEOCODE_URL, params={"address": query, "region": "in", "key": self.api_key}, timeout=5)
            r.raise_for_status()
            return r.json()
        except requests.RequestException as e:
            raise ProviderError(f"Geocoding request failed: {e}") from e

    def satellite_image(self, lat: float, lng: float, zoom: int, size_px: int) -> Optional[bytes]:
        self._require_key()
        params = {
            "center": f"{lat},{lng}", "zoom": zoom, "size": f"{size_px}x{size_px}",
            "maptype": "satellite", "key": self.api_key,
        }
        try:
            r = requests.get(STATIC_MAP_URL, params=params, timeout=10)
            r.raise_for_status()
        except requests.RequestException as e:
            print(f"Satellite image request failed: {e}")
            return None
        if "image" not in r.headers.get("Content-Type", ""):
            return None
        return r.content

from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import ProviderError

GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
STATIC_MAP_URL = "https://maps.googleapis.com/maps/api/staticmap"
# (connect, read) seconds. Retries cover brief Wi-Fi or network stalls.
TIMEOUT = (5, 10)
RETRY = Retry(total=2, connect=2, read=2, status=2, backoff_factor=0.5,
              status_forcelist=(500, 502, 503, 504), allowed_methods=("GET",), raise_on_status=False)


def _session() -> requests.Session:
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=RETRY))
    return s


def _network_error(what: str, e: Exception) -> ProviderError:
    if isinstance(e, (requests.Timeout, requests.ConnectionError)):
        return ProviderError(f"Google Maps didn't respond to the {what} request after 3 tries. "
                             "Check the server's internet connection and try again.")
    return ProviderError(f"{what.capitalize()} request failed: {e}")


class GoogleProvider:
    name = "google"

    def __init__(self, api_key: Optional[str]):
        self.api_key = api_key
        self.http = _session()

    def _require_key(self):
        if not self.api_key:
            raise ProviderError("GOOGLE_MAPS_API_KEY is not set, so addresses cannot be located.")

    def geocode(self, query: str) -> dict:
        self._require_key()
        try:
            r = self.http.get(GEOCODE_URL, params={"address": query, "region": "in", "key": self.api_key},
                              timeout=TIMEOUT)
            r.raise_for_status()
            return r.json()
        except requests.RequestException as e:
            raise _network_error("geocoding", e) from e

    def satellite_image(self, lat: float, lng: float, zoom: int, size_px: int) -> Optional[bytes]:
        self._require_key()
        params = {
            "center": f"{lat},{lng}", "zoom": zoom, "size": f"{size_px}x{size_px}",
            "maptype": "satellite", "key": self.api_key,
        }
        try:
            r = self.http.get(STATIC_MAP_URL, params=params, timeout=TIMEOUT)
        except requests.RequestException as e:
            raise _network_error("satellite image", e) from e
        if r.status_code in (401, 403):
            raise ProviderError(f"Google Static Maps refused the request: {r.text[:200]}")
        if not r.ok:
            print(f"Satellite image request failed: HTTP {r.status_code}")
            return None
        if "image" not in r.headers.get("Content-Type", ""):
            return None
        return r.content

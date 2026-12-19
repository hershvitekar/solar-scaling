"""Offline provider backed by files in tests/fixtures.

geocode.json maps the exact query string to a Geocoding API response body.
images/<lat>_<lng>.png holds the satellite tile for that point (5 decimals).
Unknown queries return ZERO_RESULTS, like the real API.
"""
import json
import os
import time
from typing import Optional

from ..utils.distance import haversine


class FixtureProvider:
    name = "fixture"

    def __init__(self, fixture_dir: str):
        self.dir = fixture_dir
        with open(os.path.join(fixture_dir, "geocode.json"), encoding="utf-8") as f:
            self.geocodes = json.load(f)
        self.calls = {"geocode": 0, "satellite_image": 0}
        # Optional simulated network latency (seconds per call), for UI checks.
        self.latency = float(os.getenv("FIXTURE_LATENCY_S", "0"))

    def geocode(self, query: str) -> dict:
        self.calls["geocode"] += 1
        time.sleep(self.latency)
        return self.geocodes.get(query, {"results": [], "status": "ZERO_RESULTS"})

    def satellite_image(self, lat: float, lng: float, zoom: int, size_px: int) -> Optional[bytes]:
        self.calls["satellite_image"] += 1
        time.sleep(self.latency)
        img_dir = os.path.join(self.dir, "images")
        if not os.path.isdir(img_dir):
            return None
        for name in sorted(os.listdir(img_dir)):
            if not name.endswith(".png"):
                continue
            try:
                f_lat, f_lng = (float(v) for v in name[:-4].split("_"))
            except ValueError:
                continue
            if haversine(lat, lng, f_lat, f_lng) <= 2.0:
                with open(os.path.join(img_dir, name), "rb") as f:
                    return f.read()
        return None

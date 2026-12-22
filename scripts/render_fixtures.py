"""Build offline test fixtures from tests/fixtures/api_standin.json.

api_standin.json was written by a Claude subagent acting as the Google
Geocoding and Static Maps APIs (no real API was called). This script:
  * writes tests/fixtures/geocode.json (query -> Geocoding API response)
  * renders each scene description into a synthetic 400x400 satellite tile
    at tests/fixtures/images/<lat>_<lng>.png

Run: ./venv/bin/python scripts/render_fixtures.py
"""
import json
import math
import os

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")
SIZE = 400

OBSTRUCTION_COLORS = {"water_tank": (35, 38, 52), "stair_headroom": (120, 116, 108), "dish": (245, 245, 245)}


def rect(img, cx, cy, w_px, h_px, angle_deg, color):
    box = cv2.boxPoints(((cx, cy), (w_px, h_px), angle_deg)).astype(np.int32)
    cv2.fillPoly(img, [box], color)


def render(scene: dict, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    mpp = scene["meters_per_pixel"]
    img = np.zeros((SIZE, SIZE, 3), np.uint8)
    img[:] = scene["ground_color_rgb"]
    for n in scene.get("neighbour_roofs", []):
        rect(img, n["x_px"], n["y_px"], n["width_m"] / mpp, n["length_m"] / mpp, 0, n["color_rgb"])
    roof = scene["central_roof"]
    ang = roof.get("rotation_deg", 0)
    rect(img, 200, 200, roof["width_m"] / mpp, roof["length_m"] / mpp, ang, roof["color_rgb"])
    a = math.radians(ang)
    for ob in scene.get("obstructions_on_roof", []):
        dx, dy = ob["x_offset_m"] / mpp, ob["y_offset_m"] / mpp
        cx = 200 + dx * math.cos(a) - dy * math.sin(a)
        cy = 200 + dx * math.sin(a) + dy * math.cos(a)
        s = ob["size_m"] / mpp
        color = OBSTRUCTION_COLORS.get(ob["type"], (90, 90, 90))
        if ob["type"] == "water_tank":
            cv2.circle(img, (int(cx), int(cy)), int(s / 2), color, -1)
        else:
            rect(img, cx, cy, s, s, ang, color)
    for t in scene.get("trees", []):
        r = int(t["radius_m"] / mpp)
        cv2.circle(img, (t["x_px"], t["y_px"]), r, (52, 96, 40), -1)
        cv2.circle(img, (t["x_px"] - r // 4, t["y_px"] - r // 4), max(1, r // 2), (70, 120, 52), -1)
    noise = rng.normal(0, 4, img.shape)
    return np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)


def main():
    with open(os.path.join(FIX, "api_standin.json"), encoding="utf-8") as f:
        data = json.load(f)
    with open(os.path.join(FIX, "geocode.json"), "w", encoding="utf-8") as f:
        json.dump(data["geocode"], f, indent=1, ensure_ascii=False)
    out = os.path.join(FIX, "images")
    os.makedirs(out, exist_ok=True)
    for i, (key, scene) in enumerate(sorted(data["scenes"].items())):
        lat, lng = (float(v) for v in key.split(","))
        rgb = render(scene, seed=i)
        cv2.imwrite(os.path.join(out, f"{lat:.5f}_{lng:.5f}.png"), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    print(f"wrote {len(data['geocode'])} geocodes and {len(data['scenes'])} images")


if __name__ == "__main__":
    main()

import json
import os

import pytest
from PIL import Image

from app.services.image_analysis import analyze_rooftop_image, meters_per_pixel

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
SCENES = json.load(open(os.path.join(FIX, "api_standin.json")))["scenes"]
# The mausoleum is a domed monument, not a flat roof; skip it for area checks.
ROOF_SCENES = {k: v for k, v in SCENES.items() if "mausoleum" not in v["description"]}


def analyse(key):
    lat, lng = map(float, key.split(","))
    return analyze_rooftop_image(Image.open(os.path.join(FIX, "images", f"{lat:.5f}_{lng:.5f}.png")), lat)


def test_ground_resolution_matches_google_zoom20():
    assert meters_per_pixel(19.874, 20) == pytest.approx(0.1404, abs=0.001)


@pytest.mark.parametrize("key", sorted(ROOF_SCENES))
def test_roof_area_close_to_truth(key):
    r = analyse(key)
    assert r["roof_found"]
    expected = ROOF_SCENES[key]["expected"]["roof_area_m2"]
    assert r["roof_area_m2"] == pytest.approx(expected, rel=0.30)
    assert 0 < r["usable_fraction"] <= 0.8


def test_trees_reduce_shading_factor():
    leafy = analyse("19.86118,75.32034")   # Ulkanagari, many trees
    open_ = analyse("19.87412,75.36385")   # CIDCO, few trees
    assert leafy["shading_factor"] < open_["shading_factor"]
    assert leafy["green_ratio"] > open_["green_ratio"]


def test_blank_image_has_no_roof():
    r = analyze_rooftop_image(Image.new("RGB", (400, 400), (150, 140, 128)), 19.87)
    assert r["roof_found"] is False and r["roof_area_m2"] is None

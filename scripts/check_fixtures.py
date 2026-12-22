"""Print image-analysis output next to the subagent's expected values."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image  # noqa: E402
from app.services.image_analysis import analyze_rooftop_image  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests", "fixtures")
scenes = json.load(open(os.path.join(FIX, "api_standin.json")))["scenes"]
for key, s in sorted(scenes.items()):
    lat, lng = map(float, key.split(","))
    r = analyze_rooftop_image(Image.open(os.path.join(FIX, "images", f"{lat:.5f}_{lng:.5f}.png")), lat)
    e = s["expected"]
    print(f"{s['description'][:26]:26s} area exp={e['roof_area_m2']:>6} got={r['roof_area_m2']}  "
          f"usable exp={e['usable_fraction']} got={r['usable_fraction']}  shade={r['shading_factor']} "
          f"near_trees={r['nearby_tree_fraction']} obs={r['obstruction_fraction']} ({e['shading_expectation']})")

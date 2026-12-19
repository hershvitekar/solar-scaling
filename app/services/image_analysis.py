"""Rooftop analysis of a top-down satellite tile centred on the address.

This is a classical-CV heuristic, not a trained model:
  1. Roof: region-grow from the image centre on colour similarity, then take
     the filled outline of that region. Area comes from the real ground
     resolution of the tile (Web Mercator, depends on latitude and zoom).
  2. Obstructions: pixels inside the outline that are not roof-coloured
     (tanks, stair headrooms, dishes). They and a clearance around them are
     taken out of the usable area.
  3. Trees: excess-green vegetation index. Trees over the roof remove area;
     trees in a ring around the roof reduce generation (shading).
If the centre region cannot be isolated as a plausible roof, roof_area_m2 is
None and the estimator falls back to other sources with lower confidence.
"""
import math
from typing import Any, Dict, Optional

import cv2
import numpy as np
from PIL import Image

MIN_ROOF_M2 = 15.0
SHADE_RING_M = 6.0
EDGE_SETBACK = 0.80          # share of a clear roof that panels can use (parapet, walkways)
OBSTRUCTION_CLEARANCE = 1.5  # obstruction footprint is scaled up for its shadow and access


def meters_per_pixel(lat: float, zoom: int, scale: int = 1) -> float:
    return 156543.03392 * math.cos(math.radians(lat)) / (2 ** zoom) / scale


def _vegetation_mask(rgb: np.ndarray) -> np.ndarray:
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    exg = 2 * g - r - b
    mask = ((exg > 60) & (g > r) & (g > b)).astype(np.uint8)
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))


def _roof_region(rgb: np.ndarray, veg: np.ndarray) -> Optional[np.ndarray]:
    """Return a mask of the roof-coloured component containing the centre."""
    h, w = rgb.shape[:2]
    smooth = cv2.medianBlur(rgb, 5)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)
    cy, cx = h // 2, w // 2
    patch = lab[cy - 10:cy + 11, cx - 10:cx + 11].reshape(-1, 3)
    ref = np.median(patch, axis=0)
    dist = np.linalg.norm(lab - ref, axis=2)
    # Low-threshold edges act as walls so a roof that is close in colour to
    # the ground or a neighbour does not leak into it.
    edges = cv2.Canny(cv2.cvtColor(smooth, cv2.COLOR_RGB2GRAY), 12, 30)
    walls = cv2.dilate(edges, np.ones((2, 2), np.uint8)) > 0
    mask = ((dist < 14) & (veg == 0) & ~walls).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, labels = cv2.connectedComponents(mask)
    if n <= 1:
        return None
    centre_label = labels[cy, cx]
    if centre_label == 0:
        # centre pixel lost to noise: take the largest component in the centre patch
        window = labels[cy - 10:cy + 11, cx - 10:cx + 11].ravel()
        window = window[window > 0]
        if window.size == 0:
            return None
        centre_label = np.bincount(window).argmax()
    return (labels == centre_label).astype(np.uint8)


OVERLAY_LEGEND = {
    "roof outline": "#00ff66",
    "clear roof (usable)": "#7fdc9b",
    "obstructions (tanks, headrooms)": "#ff3030",
    "trees over roof": "#ff9900",
    "trees in 6 m shade ring": "#ffe600",
    "shade ring edge": "#00d0ff",
}


def analyze_rooftop_image(img: Image.Image, lat: float, zoom: int = 20) -> Dict[str, Any]:
    return _analyse(img, lat, zoom)[0]


def render_overlay(img: Image.Image, lat: float, zoom: int = 20) -> Optional[bytes]:
    """PNG of the tile with what the analysis found drawn on it, or None if no roof."""
    result, masks = _analyse(img, lat, zoom)
    rgb = np.array(img.convert("RGB"))
    if not result["roof_found"]:
        return None
    out = rgb.astype(np.float32)
    clear = masks["roof"].astype(bool)
    out[clear] = out[clear] * 0.55 + np.array([0, 255, 102]) * 0.45
    for key, color in (("obstruction", (255, 48, 48)), ("tree_on_roof", (255, 153, 0)), ("tree_ring", (255, 230, 0))):
        m = masks[key].astype(bool)
        out[m] = out[m] * 0.3 + np.array(color) * 0.7
    out = out.clip(0, 255).astype(np.uint8)
    for key, color in (("outline", (0, 255, 102)), ("ring_area", (0, 208, 255))):
        cs, _ = cv2.findContours(masks[key], cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(out, cs, -1, color, 2)
    ok, png = cv2.imencode(".png", cv2.cvtColor(out, cv2.COLOR_RGB2BGR))
    return png.tobytes() if ok else None


def _analyse(img: Image.Image, lat: float, zoom: int):
    rgb = np.array(img.convert("RGB"))
    h, w = rgb.shape[:2]
    mpp = meters_per_pixel(lat, zoom)
    px_area = mpp * mpp

    veg = _vegetation_mask(rgb)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edge_density = float(np.mean(cv2.Canny(gray, 100, 200)) / 255.0)

    result: Dict[str, Any] = {
        "meters_per_pixel": round(mpp, 4),
        "green_ratio": round(float(veg.mean()), 3),
        "edge_density": round(edge_density, 3),
        "roof_found": False,
        "roof_area_m2": None,
        "obstruction_fraction": None,
        "roof_tree_overlap": None,
        "nearby_tree_fraction": None,
        "usable_fraction": None,
        "shading_factor": None,
    }

    region = _roof_region(rgb, veg)
    if region is None:
        return result, {}

    contours, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    outline = np.zeros_like(region)
    cv2.drawContours(outline, [max(contours, key=cv2.contourArea)], -1, 1, thickness=-1)

    # Trees overhanging the roof hide part of it: include them in the outline
    # only where they sit inside the roof's convex hull.
    hull = np.zeros_like(region)
    cv2.fillPoly(hull, [cv2.convexHull(max(contours, key=cv2.contourArea))], 1)
    outline = np.maximum(outline, hull & veg)

    filled_px = int(outline.sum())
    roof_area = filled_px * px_area
    ys, xs = np.nonzero(outline)
    touches_edges = sum([ys.min() == 0, xs.min() == 0, ys.max() == h - 1, xs.max() == w - 1])
    if roof_area < MIN_ROOF_M2 or touches_edges >= 2 or filled_px > 0.9 * h * w:
        return result, {}

    roof_px = int((region & outline).sum())
    tree_on_roof = int((veg & outline).sum())
    obstruction_px = max(0, filled_px - roof_px - tree_on_roof)
    obstruction_fraction = obstruction_px / filled_px
    roof_tree_overlap = tree_on_roof / filled_px

    ring_px = max(1, int(SHADE_RING_M / mpp))
    ring = cv2.dilate(outline, np.ones((2 * ring_px + 1, 2 * ring_px + 1), np.uint8)) - outline
    nearby_tree_fraction = float((veg & ring).sum() / max(1, ring.sum()))

    usable = EDGE_SETBACK * (1 - OBSTRUCTION_CLEARANCE * obstruction_fraction - roof_tree_overlap)
    usable = max(0.0, min(EDGE_SETBACK, usable))
    shading = 1.0 - 0.6 * nearby_tree_fraction - 0.5 * roof_tree_overlap
    shading = max(0.6, min(1.0, shading))

    result.update({
        "roof_found": True,
        "roof_area_m2": round(roof_area, 1),
        "obstruction_fraction": round(obstruction_fraction, 3),
        "roof_tree_overlap": round(roof_tree_overlap, 3),
        "nearby_tree_fraction": round(nearby_tree_fraction, 3),
        "usable_fraction": round(usable, 3),
        "shading_factor": round(shading, 3),
    })
    clear_roof = region & outline
    masks = {
        "outline": outline,
        "roof": clear_roof,
        "tree_on_roof": veg & outline,
        "obstruction": outline & (1 - clear_roof) & (1 - veg),
        "tree_ring": veg & ring,
        "ring_area": np.maximum(ring, outline),
    }
    return result, masks

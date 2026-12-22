"""Rooftop analysis of a top-down satellite tile centred on the address.

This is a classical-CV heuristic, not a trained model:
  1. Roof: GrabCut (colour-model segmentation) seeded at the image centre.
     Real tiles of dense Indian neighbourhoods have textured roofs that share
     colours with streets and neighbours, which defeats simple region growing.
     If the centre is not on a plausible roof (geocodes often land on the
     street in front), nearby roof-like patches within SEARCH_RADIUS_M are
     tried as seeds. Area comes from the ground resolution of the tile.
  2. Obstructions: pixels inside the outline that are not roof-coloured
     (tanks, stair headrooms, dishes). They and a clearance around them are
     taken out of the usable area.
  3. Trees: excess-green index, relative to the surrounding area (real tree
     canopy is dull olive, not bright green). Trees over the roof remove area;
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
MAX_ROOF_M2 = 5000.0
MIN_RECTANGULARITY = 0.55    # roof outline area / its minimum bounding rectangle
SEARCH_RADIUS_M = 10.0       # how far from the centre to look for the roof
MAX_GRABCUTS = 5             # segmentation attempts per image (about 0.5 s each)
MIN_OBSTRUCTION_M2 = 0.8     # smaller off-colour patches are stains or texture, not tanks
SEGMENT_MAX_PX = 450         # images are segmented at most this size (GrabCut speed)
SHADE_RING_M = 6.0
EDGE_SETBACK = 0.80          # share of a clear roof that panels can use (parapet, walkways)
OBSTRUCTION_CLEARANCE = 1.5  # obstruction footprint is scaled up for its shadow and access


def meters_per_pixel(lat: float, zoom: int, scale: int = 1) -> float:
    return 156543.03392 * math.cos(math.radians(lat)) / (2 ** zoom) / scale


def _vegetation_mask(rgb: np.ndarray) -> np.ndarray:
    r, g, b = (rgb[..., i].astype(np.float32) for i in range(3))
    exg = 2 * g - r - b
    k = max(15, (min(rgb.shape[:2]) // 6) | 1)
    excess = exg - cv2.blur(exg, (k, k))
    mask = ((exg > 15) & (excess > 12) & (g >= r) & (g > b)).astype(np.uint8)
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))


def _plausible(mask: np.ndarray, mpp: float, veg: np.ndarray) -> Optional[float]:
    """Score a candidate roof mask (higher is better), or None if it is not roof-like."""
    h, w = mask.shape
    px = int(mask.sum())
    if px == 0 or px > 0.9 * h * w:
        return None
    area = px * mpp * mpp
    if not MIN_ROOF_M2 <= area <= MAX_ROOF_M2:
        return None
    ys, xs = np.nonzero(mask)
    if sum([ys.min() == 0, xs.min() == 0, ys.max() == h - 1, xs.max() == w - 1]) >= 2:
        return None
    if (veg & mask).sum() > 0.5 * px:
        return None
    cs, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    c = max(cs, key=cv2.contourArea)
    (_, _), (rw, rh), _ = cv2.minAreaRect(c)
    rect = cv2.contourArea(c) / max(1.0, rw * rh)
    return rect if rect >= MIN_RECTANGULARITY else None


def _grabcut(rgb: np.ndarray, seed, mpp: float) -> Optional[np.ndarray]:
    """Filled mask of the object GrabCut finds around seed (y, x), or None."""
    h, w = rgb.shape[:2]
    sy, sx = seed
    mask = np.full((h, w), cv2.GC_BGD, np.uint8)
    cv2.circle(mask, (sx, sy), max(3, int(60 / mpp)), cv2.GC_PR_BGD, -1)
    cv2.circle(mask, (sx, sy), max(2, int(3 / mpp)), cv2.GC_PR_FGD, -1)
    cv2.circle(mask, (sx, sy), max(1, int(1 / mpp)), cv2.GC_FGD, -1)
    bgd, fgd = np.zeros((1, 65)), np.zeros((1, 65))
    cv2.setRNGSeed(20)  # GrabCut's k-means start is random: fix it so results repeat
    try:
        cv2.grabCut(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), mask, None, bgd, fgd, 4, cv2.GC_INIT_WITH_MASK)
    except cv2.error:  # flat images have no colour model to fit
        return None
    fg = ((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, labels = cv2.connectedComponents(fg)
    if labels[sy, sx] == 0:
        return None
    comp = (labels == labels[sy, sx]).astype(np.uint8)
    cs, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(comp)
    cv2.drawContours(filled, [max(cs, key=cv2.contourArea)], -1, 1, thickness=-1)
    return filled


def _candidate_seeds(rgb: np.ndarray, veg: np.ndarray, mpp: float) -> list:
    """Centroids of roof-like flat-colour patches near the centre, nearest first."""
    h, w = rgb.shape[:2]
    cy, cx = h // 2, w // 2
    smooth = cv2.bilateralFilter(rgb, 7, 40, 5)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)
    walls = cv2.dilate(cv2.Canny(cv2.cvtColor(smooth, cv2.COLOR_RGB2GRAY), 20, 50), np.ones((2, 2), np.uint8)) > 0
    found = []
    for rm in (3.0, 6.0, 9.0):
        for k in range(8):
            a = k * math.pi / 4
            sy, sx = int(cy + rm / mpp * math.sin(a)), int(cx + rm / mpp * math.cos(a))
            if not (3 <= sy < h - 3 and 3 <= sx < w - 3):
                continue
            ref = np.median(lab[sy - 3:sy + 4, sx - 3:sx + 4].reshape(-1, 3), axis=0)
            m = ((np.linalg.norm(lab - ref, axis=2) < 13) & (veg == 0) & ~walls).astype(np.uint8)
            n, labels = cv2.connectedComponents(m, connectivity=4)
            win = labels[sy - 3:sy + 4, sx - 3:sx + 4].ravel()
            win = win[win > 0]
            if win.size == 0:
                continue
            region = cv2.morphologyEx((labels == np.bincount(win).argmax()).astype(np.uint8),
                                      cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
            if _plausible(region, mpp, veg) is None:
                continue
            ys, xs = np.nonzero(region)
            py, px = int(np.median(ys)), int(np.median(xs))
            if not region[py, px]:
                py, px = sy, sx
            d = math.hypot(py - cy, px - cx) * mpp
            if d <= SEARCH_RADIUS_M and all(math.hypot(py - q[0], px - q[1]) * mpp > 2 for _, q in found):
                found.append((d, (py, px)))
    return [q for _, q in sorted(found)]


def _roof_outline(rgb: np.ndarray, veg: np.ndarray, mpp: float) -> Optional[np.ndarray]:
    """Filled outline of the roof at (or, failing that, near) the image centre."""
    h, w = rgb.shape[:2]
    f = min(1.0, SEGMENT_MAX_PX / max(h, w))
    small = cv2.resize(rgb, (round(w * f), round(h * f)), interpolation=cv2.INTER_AREA) if f < 1 else rgb
    small_veg = cv2.resize(veg, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST) if f < 1 else veg
    smpp = mpp / f
    sh, sw = small.shape[:2]
    cy, cx = sh // 2, sw // 2
    seeds = [(cy, cx)]
    best = None
    for i, seed in enumerate(seeds[:MAX_GRABCUTS]):
        m = _grabcut(small, seed, smpp)
        if m is not None and _plausible(m, smpp, small_veg) is not None:
            best = m
            break
        if i == 0:
            # Centre is not on a roof: try roof-like patches nearby, then fixed offsets.
            seeds += _candidate_seeds(small, small_veg, smpp)
            for dy, dx in ((-4, 0), (0, 4), (4, 0), (0, -4)):
                seeds.append((int(cy + dy / smpp), int(cx + dx / smpp)))
    if best is None:
        return None
    if f < 1:
        best = cv2.resize(best, (w, h), interpolation=cv2.INTER_NEAREST)
    return best


def _clear_roof(rgb: np.ndarray, outline: np.ndarray, veg: np.ndarray, mpp: float) -> np.ndarray:
    """Pixels of the outline in the roof's main colour: the roof surface without tanks etc."""
    lab = cv2.cvtColor(cv2.medianBlur(rgb, 3), cv2.COLOR_RGB2LAB).astype(np.float32)
    inside = outline.astype(bool) & (veg == 0)
    ref = np.median(lab[inside], axis=0) if inside.any() else np.median(lab[outline.astype(bool)], axis=0)
    close = np.linalg.norm(lab - ref, axis=2) < 26
    clear = cv2.morphologyEx((close & inside).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) & outline
    # Small off-colour patches are stains and texture on real roofs, not tanks.
    other = (outline.astype(bool) & ~clear.astype(bool) & (veg == 0)).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(other)
    small = np.isin(labels, [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] * mpp * mpp < MIN_OBSTRUCTION_M2])
    return (clear.astype(bool) | small).astype(np.uint8)


OVERLAY_LEGEND = {
    "roof outline": "#00ff66",
    "clear roof (usable)": "#7fdc9b",
    "obstructions (tanks, headrooms)": "#ff3030",
    "trees over roof": "#ff9900",
    "trees in 6 m shade ring": "#ffe600",
    "shade ring edge": "#00d0ff",
}


def analyze_rooftop_image(img: Image.Image, lat: float, zoom: int = 20,
                          mpp: Optional[float] = None) -> Dict[str, Any]:
    """mpp overrides the scale worked out from lat and zoom (for uploaded images)."""
    return _analyse(img, lat, zoom, mpp)[0]


def render_overlay(img: Image.Image, lat: float, zoom: int = 20, mpp: Optional[float] = None) -> Optional[bytes]:
    """PNG of the tile with what the analysis found drawn on it, or None if no roof."""
    result, masks = _analyse(img, lat, zoom, mpp)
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


def _analyse(img: Image.Image, lat: float, zoom: int, mpp: Optional[float] = None):
    rgb = np.array(img.convert("RGB"))
    h, w = rgb.shape[:2]
    mpp = mpp or meters_per_pixel(lat, zoom)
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

    outline = _roof_outline(rgb, veg, mpp)
    if outline is None:
        return result, {}
    region = _clear_roof(rgb, outline, veg, mpp)
    contours, _ = cv2.findContours(outline, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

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

"""Caches for the paid API calls only.

The estimate itself is cheap and is recomputed on every request, so the bill,
property type and roof area always count. What is cached:
  * geocode results, keyed by the normalised query string
  * image analysis, keyed by location (reused only within a few metres)
"""
import json
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from .. import config
from ..models import GeocodeCache, ImageAnalysisCache
from ..utils.distance import haversine
from .geocode import Location


def get_geocode(db: Session, query: str) -> Optional[Location]:
    row = db.query(GeocodeCache).filter(GeocodeCache.query == query).first()
    if not row:
        return None
    return Location(row.latitude, row.longitude, row.formatted_address, row.location_type, bool(row.partial_match))


def put_geocode(db: Session, query: str, loc: Location) -> None:
    db.add(GeocodeCache(query=query, latitude=loc.lat, longitude=loc.lng, formatted_address=loc.formatted_address,
                        location_type=loc.location_type, partial_match=loc.partial_match))
    db.commit()


def get_image_analysis(db: Session, lat: float, lng: float, zoom: int) -> Tuple[bool, Optional[dict], Optional[bytes]]:
    """Return (hit, analysis, tile png)."""
    # ~0.0001 deg is ~11 m: a cheap box filter before the exact distance check.
    d = 0.0001
    rows = (db.query(ImageAnalysisCache)
            .filter(ImageAnalysisCache.zoom == zoom,
                    ImageAnalysisCache.latitude.between(lat - d, lat + d),
                    ImageAnalysisCache.longitude.between(lng - d, lng + d))
            .all())
    best = None
    for row in rows:
        dist = haversine(lat, lng, row.latitude, row.longitude)
        if dist <= config.IMAGE_CACHE_RADIUS_M and (best is None or dist < best[0]):
            best = (dist, row)
    if best is None:
        return False, None, None
    row = best[1]
    return True, (json.loads(row.analysis_json) if row.image_found else None), row.image_png


def put_image_analysis(db: Session, lat: float, lng: float, zoom: int, analysis: Optional[dict],
                       png: Optional[bytes] = None) -> None:
    db.add(ImageAnalysisCache(latitude=lat, longitude=lng, zoom=zoom, image_found=analysis is not None,
                              analysis_json=json.dumps(analysis) if analysis is not None else None,
                              image_png=png))
    db.commit()

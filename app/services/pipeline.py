"""The estimate pipeline, shared by the API endpoint and the Streamlit UI.

`progress`, if given, is called as progress(step, detail) at each step so a
caller can show what is happening. Steps, in order: geocode, image, analysis,
sizing, save, done.
"""
import base64
import io
from typing import Callable, Optional

from PIL import Image
from sqlalchemy.orm import Session

from .. import config
from ..models import SolarEstimate
from ..providers import Provider, ProviderError
from ..schemas import EstimateRequest, EstimateResponse
from . import cache
from .geocode import GeocodeError, build_query, normalise, parse_geocode_response, pinned_location
from .image_analysis import OVERLAY_LEGEND, analyze_rooftop_image, render_overlay
from .solar import calculate_solar_estimate

STEPS = ["geocode", "image", "analysis", "sizing", "save", "done"]
Progress = Callable[[str, str], None]


class EstimateError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def run_estimate(request: EstimateRequest, db: Session, provider: Provider,
                 progress: Optional[Progress] = None) -> EstimateResponse:
    report = progress or (lambda step, detail: None)
    calls = {"geocode": 0, "satellite_image": 0}

    # 1. Address -> location (cached per normalised query). A pinned location
    #    from the user wins: Indian addresses often geocode only to an area.
    query = build_query(request.address)
    key = normalise(query)
    if request.latitude is not None:
        report("geocode", "Using your pinned location")
        try:
            location = pinned_location(request.latitude, request.longitude)
        except GeocodeError as e:
            raise EstimateError(e.status_code, str(e))
    elif (location := cache.get_geocode(db, key)) is not None:
        report("geocode", "Address from cache")
    else:
        report("geocode", f"Looking up address ({provider.name})")
        try:
            raw = provider.geocode(query)
            calls["geocode"] += 1
            location = parse_geocode_response(raw)
        except ProviderError as e:
            raise EstimateError(503, str(e))
        except GeocodeError as e:
            raise EstimateError(e.status_code, str(e))
        cache.put_geocode(db, key, location)

    # 2. Satellite image, only when the point is a specific building.
    #    An area-level geocode lands on an arbitrary roof, so its tile says
    #    nothing about this customer's roof.
    cv_analysis: Optional[dict] = None
    png: Optional[bytes] = None
    if not location.precise:
        report("image", "Skipped: address is only an area")
        report("analysis", "Skipped")
    else:
        hit, cv_analysis, png = cache.get_image_analysis(db, location.lat, location.lng, config.IMAGE_ZOOM)
        if hit:
            report("image", "Image from cache")
            report("analysis", "Analysis from cache")
        else:
            report("image", f"Fetching image ({provider.name})")
            try:
                png = provider.satellite_image(location.lat, location.lng, config.IMAGE_ZOOM, config.IMAGE_SIZE_PX)
                calls["satellite_image"] += 1
            except ProviderError as e:
                raise EstimateError(503, str(e))
            if png:
                report("analysis", "Measuring roof, tanks, trees")
                cv_analysis = analyze_rooftop_image(Image.open(io.BytesIO(png)), location.lat, config.IMAGE_ZOOM)
                cache.put_image_analysis(db, location.lat, location.lng, config.IMAGE_ZOOM, cv_analysis, png)
            else:
                report("analysis", "No satellite image available")

    # 3. Estimate (always recomputed from this request's inputs)
    report("sizing", "Sizing system, cost, payback")
    est = calculate_solar_estimate(
        address=request.address,
        monthly_bill=request.monthly_bill,
        property_type=request.property_type,
        roof_area_sqft=request.roof_area_sqft,
        cv_analysis=cv_analysis,
        precise_location=location.precise,
        include_subsidy=request.include_subsidy,
    )

    images = None
    if request.include_images and png:
        overlay = render_overlay(Image.open(io.BytesIO(png)), location.lat, config.IMAGE_ZOOM)
        images = {
            "satellite_png_base64": base64.b64encode(png).decode(),
            "overlay_png_base64": base64.b64encode(overlay).decode() if overlay else None,
            "legend": OVERLAY_LEGEND,
        }

    # 4. History
    report("save", "Saving estimate")
    db.add(SolarEstimate(
        address=request.address, latitude=location.lat, longitude=location.lng,
        system_size_kw=est["recommended_kw"], system_size_min=est["system_size_kw"]["min"],
        system_size_max=est["system_size_kw"]["max"], monthly_bill=request.monthly_bill,
        property_type=request.property_type, roof_area_m2=est["roof_area_m2"],
        roof_area_source=est["roof_area_source"], annual_savings=est["annual_savings"], cost=est["cost"],
        subsidy=est["subsidy"]["amount"] if est["subsidy"] else None,
        net_cost=est["subsidy"]["net_cost"] if est["subsidy"] else None,
        payback=est["payback"], confidence=est["confidence"],
        green_ratio=est["green_ratio"], edge_density=est["edge_density"], shading_score=est["shading_score"],
        explanation=est["explanation"],
    ))
    db.commit()
    report("done", "Done")

    return EstimateResponse(
        latitude=location.lat, longitude=location.lng, formatted_address=location.formatted_address,
        location_precision="precise" if location.precise else "approximate",
        image_used=cv_analysis is not None and bool(cv_analysis.get("roof_found")) and location.precise,
        api_calls=calls, image_analysis=cv_analysis, images=images, **est,
    )

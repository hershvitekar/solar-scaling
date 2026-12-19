import base64
import io
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException
from PIL import Image
from sqlalchemy.orm import Session

from . import config
from .database import get_db, init_db
from .models import SolarEstimate
from .providers import Provider, ProviderError, get_provider
from .schemas import EstimateRequest, EstimateResponse
from .services import cache
from .services.geocode import GeocodeError, build_query, normalise, parse_geocode_response
from .services.image_analysis import OVERLAY_LEGEND, analyze_rooftop_image, render_overlay
from .services.solar import calculate_solar_estimate

init_db()

app = FastAPI(title="Solar Rooftop Pre-Screening API", version="1.1.0")


def provider_dependency() -> Provider:
    try:
        return get_provider()
    except ProviderError as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.post("/estimate", response_model=EstimateResponse)
def estimate_solar(request: EstimateRequest, db: Session = Depends(get_db),
                   provider: Provider = Depends(provider_dependency)):
    calls = {"geocode": 0, "satellite_image": 0}

    # 1. Address -> location (cached per normalised query)
    query = build_query(request.address)
    key = normalise(query)
    location = cache.get_geocode(db, key)
    if location is None:
        try:
            raw = provider.geocode(query)
            calls["geocode"] += 1
            location = parse_geocode_response(raw)
        except ProviderError as e:
            raise HTTPException(status_code=503, detail=str(e))
        except GeocodeError as e:
            raise HTTPException(status_code=e.status_code, detail=str(e))
        cache.put_geocode(db, key, location)

    # 2. Satellite analysis, only when the point is a specific building.
    #    An area-level geocode lands on an arbitrary roof, so its tile says
    #    nothing about this customer's roof.
    cv_analysis: Optional[dict] = None
    png: Optional[bytes] = None
    if location.precise:
        hit, cv_analysis, png = cache.get_image_analysis(db, location.lat, location.lng, config.IMAGE_ZOOM)
        if not hit:
            try:
                png = provider.satellite_image(location.lat, location.lng, config.IMAGE_ZOOM, config.IMAGE_SIZE_PX)
                calls["satellite_image"] += 1
            except ProviderError as e:
                raise HTTPException(status_code=503, detail=str(e))
            if png:
                cv_analysis = analyze_rooftop_image(Image.open(io.BytesIO(png)), location.lat, config.IMAGE_ZOOM)
                cache.put_image_analysis(db, location.lat, location.lng, config.IMAGE_ZOOM, cv_analysis, png)

    # 3. Estimate (always recomputed from this request's inputs)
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
        tile = Image.open(io.BytesIO(png))
        overlay = render_overlay(tile, location.lat, config.IMAGE_ZOOM)
        images = {
            "satellite_png_base64": base64.b64encode(png).decode(),
            "overlay_png_base64": base64.b64encode(overlay).decode() if overlay else None,
            "legend": OVERLAY_LEGEND,
        }

    # 4. History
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

    return EstimateResponse(
        latitude=location.lat, longitude=location.lng, formatted_address=location.formatted_address,
        location_precision="precise" if location.precise else "approximate",
        image_used=cv_analysis is not None and bool(cv_analysis.get("roof_found")) and location.precise,
        api_calls=calls, image_analysis=cv_analysis, images=images, **est,
    )


@app.get("/")
def health_check():
    return {"status": "healthy", "service": "Solar Scaling API", "provider": config.SOLAR_PROVIDER}

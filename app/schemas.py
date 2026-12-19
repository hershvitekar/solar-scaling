from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EstimateRequest(BaseModel):
    address: str = Field(min_length=3)
    monthly_bill: Optional[float] = Field(default=None, ge=0, description="Average monthly electricity bill, Rs")
    property_type: Literal["independent", "apartment"] = "independent"
    roof_area_sqft: Optional[float] = Field(default=None, gt=0, le=50000,
                                            description="Roof area (or your share of a terrace), if known")
    include_subsidy: Optional[bool] = Field(default=None, description="Show subsidy figures; default from subsidy config")
    include_images: bool = Field(default=False, description="Return the satellite tile and analysis overlay")
    latitude: Optional[float] = Field(default=None, ge=-90, le=90,
                                      description="Exact roof location; skips geocoding when given with longitude")
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    roof_image_base64: Optional[str] = Field(
        default=None, max_length=14_000_000,
        description="Your own top-down image of the roof (PNG/JPEG, base64), roof in the middle. "
                    "Used instead of the satellite image.")
    roof_image_width_m: Optional[float] = Field(
        default=None, gt=3, le=1000,
        description="How many metres across the uploaded image covers; without it the roof area is not measured")

    @model_validator(mode="after")
    def _both_or_neither(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Give both latitude and longitude, or neither.")
        return self


class SystemSizeRange(BaseModel):
    min: float
    max: float


class SubsidyInfo(BaseModel):
    scheme: Optional[str] = None
    as_of: Optional[str] = None
    source: Optional[str] = None
    eligible: bool
    amount: float
    net_cost: float
    payback: Optional[float] = None


class AnalysisImages(BaseModel):
    satellite_png_base64: str
    overlay_png_base64: Optional[str] = None
    legend: dict


class EstimateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    latitude: float
    longitude: float
    formatted_address: Optional[str] = None
    location_precision: Literal["precise", "approximate"]
    system_size_kw: SystemSizeRange
    recommended_kw: float
    feasible: bool
    size_limited_by: Literal["bill", "roof", "residential_cap"]
    monthly_units: Optional[float] = None
    roof_area_m2: float
    roof_area_source: Literal["image", "user", "area_prior"]
    image_source: Optional[Literal["satellite", "upload"]] = None
    usable_fraction: float
    shading_factor: float
    roof_capacity_kw: float
    annual_generation_kwh: float
    annual_savings: float
    cost: float = Field(description="System cost, Rs (no subsidy)")
    payback: Optional[float] = Field(description="Years, on full cost")
    subsidy: Optional[SubsidyInfo] = Field(default=None, description="Present only when subsidy is enabled")
    confidence: Literal["low", "medium", "high"]
    confidence_reasons: List[str]
    green_ratio: Optional[float] = None
    edge_density: Optional[float] = None
    shading_score: Optional[float] = None
    explanation: Optional[str] = None
    image_used: bool
    image_analysis: Optional[dict] = None
    images: Optional[AnalysisImages] = None
    source: Literal["computed"] = "computed"
    api_calls: dict = Field(description="Paid API calls made for this request (0 when served from cache)")

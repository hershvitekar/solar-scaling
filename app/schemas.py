from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class EstimateRequest(BaseModel):
    address: str = Field(min_length=3)
    monthly_bill: Optional[float] = Field(default=None, ge=0, description="Average monthly electricity bill, Rs")
    property_type: Literal["independent", "apartment"] = "independent"
    roof_area_sqft: Optional[float] = Field(default=None, gt=0, le=50000,
                                            description="Roof area (or your share of a terrace), if known")


class SystemSizeRange(BaseModel):
    min: float
    max: float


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
    usable_fraction: float
    shading_factor: float
    roof_capacity_kw: float
    annual_generation_kwh: float
    annual_savings: float
    cost: float = Field(description="Gross system cost before subsidy, Rs")
    subsidy: float
    net_cost: float
    payback: Optional[float] = Field(description="Years, on net cost")
    confidence: Literal["low", "medium", "high"]
    confidence_reasons: List[str]
    green_ratio: Optional[float] = None
    edge_density: Optional[float] = None
    shading_score: Optional[float] = None
    explanation: Optional[str] = None
    image_used: bool
    source: Literal["computed"] = "computed"
    api_calls: dict = Field(description="Paid API calls made for this request (0 when served from cache)")

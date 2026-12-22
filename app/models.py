from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean, Text, LargeBinary
from sqlalchemy.sql import func
from .database import Base


class SolarEstimate(Base):
    """History of estimates served (not used as a cache)."""
    __tablename__ = "solar_estimates"

    id = Column(Integer, primary_key=True, index=True)
    address = Column(String, index=True)
    latitude = Column(Float)
    longitude = Column(Float)
    system_size_kw = Column(Float)        # recommended size
    system_size_min = Column(Float)
    system_size_max = Column(Float)
    monthly_bill = Column(Float, nullable=True)
    property_type = Column(String, nullable=True)
    roof_area_m2 = Column(Float, nullable=True)
    roof_area_source = Column(String, nullable=True)
    annual_savings = Column(Float)
    cost = Column(Float)
    subsidy = Column(Float, nullable=True)
    net_cost = Column(Float, nullable=True)
    payback = Column(Float, nullable=True)
    confidence = Column(String)
    green_ratio = Column(Float, nullable=True)
    edge_density = Column(Float, nullable=True)
    shading_score = Column(Float, nullable=True)
    explanation = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class GeocodeCache(Base):
    """One row per normalised query: avoids paying twice for the same address."""
    __tablename__ = "geocode_cache"

    id = Column(Integer, primary_key=True)
    query = Column(String, unique=True, index=True)
    latitude = Column(Float)
    longitude = Column(Float)
    formatted_address = Column(String)
    location_type = Column(String)
    partial_match = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ImageAnalysisCache(Base):
    """Satellite analysis per point: avoids refetching the same tile."""
    __tablename__ = "image_analysis_cache"

    id = Column(Integer, primary_key=True)
    latitude = Column(Float, index=True)
    longitude = Column(Float, index=True)
    zoom = Column(Integer)
    image_found = Column(Boolean)
    analysis_json = Column(Text, nullable=True)
    image_png = Column(LargeBinary, nullable=True)  # the tile analysed, kept for display
    created_at = Column(DateTime(timezone=True), server_default=func.now())

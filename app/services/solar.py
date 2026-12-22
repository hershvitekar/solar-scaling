"""Rooftop solar sizing and financials.

Size = what the household needs (from its bill), capped by what the roof can
hold. Every input records where it came from so confidence and the
explanation can say what the estimate rests on.
"""
from typing import Any, Dict, List, Optional

from .. import config

SQFT_PER_M2 = 10.7639


def bill_to_monthly_units(monthly_bill: float) -> float:
    """Approximate MSEDCL residential units from a monthly bill in rupees."""
    energy_part = max(0.0, monthly_bill - config.FIXED_CHARGE_PER_MONTH)
    return energy_part / config.EFFECTIVE_TARIFF


def subsidy_amount(system_kw: float, property_type: str, cfg: Optional[dict] = None) -> float:
    """Subsidy from the slab table in the subsidy config file.

    Only property types listed in the file qualify (a flat owner usually cannot
    claim the household scheme for a shared terrace).
    """
    cfg = cfg or config.load_subsidy_config()
    if property_type not in cfg.get("property_types", []):
        return 0.0
    remaining, subsidy = system_kw, 0.0
    for slab in cfg["slabs"]:
        take = min(remaining, float(slab["kw"]))
        subsidy += take * float(slab["per_kw"])
        remaining -= take
        if remaining <= 0:
            break
    return min(subsidy, float(cfg.get("cap", subsidy)))


def area_prior_sqft(address: str, property_type: str) -> float:
    if property_type == "apartment":
        return float(config.APARTMENT_ROOF_SHARE_SQFT)
    addr = address.lower()
    for area, sqft in config.AREA_PROFILES_SQFT.items():
        if area in addr:
            return float(sqft)
    return float(config.DEFAULT_ROOF_SQFT)


def calculate_solar_estimate(
    address: str,
    monthly_bill: Optional[float] = None,
    property_type: str = "independent",
    roof_area_sqft: Optional[float] = None,
    cv_analysis: Optional[Dict[str, Any]] = None,
    precise_location: bool = True,
    include_subsidy: Optional[bool] = None,
    image_source: str = "satellite",
) -> Dict[str, Any]:
    """image_source "upload" means the user supplied the image of their own roof,
    so it counts even when the address was only located approximately."""
    notes: List[str] = []
    cv = cv_analysis or {}
    uploaded = image_source == "upload"
    image_roof = bool(cv.get("roof_found")) and (precise_location or uploaded)

    # 1. Roof area and how much of it panels can use
    if roof_area_sqft:
        roof_m2 = roof_area_sqft / SQFT_PER_M2
        roof_source = "user"
        if property_type == "apartment":
            notes.append("Using the roof area you gave as your share of the terrace.")
    elif image_roof and property_type == "independent" and cv.get("roof_area_m2") is not None:
        roof_m2 = float(cv["roof_area_m2"])
        roof_source = "image"
    else:
        roof_m2 = area_prior_sqft(address, property_type) / SQFT_PER_M2
        roof_source = "area_prior"
        if property_type == "apartment":
            notes.append("Assumed a typical per-flat share of a shared terrace; give your share for a better figure.")
        elif image_roof:
            notes.append("Roof size is a neighbourhood average because the image has no scale; give the "
                         "image's width in metres or the roof area to measure it.")
        else:
            notes.append("Roof size is a neighbourhood average, not measured; a house number or roof area would sharpen it.")

    if image_roof and cv.get("usable_fraction") is not None:
        usable_fraction = float(cv["usable_fraction"])
    else:
        usable_fraction = config.DEFAULT_USABLE_FRACTION
    if image_roof and cv.get("shading_factor") is not None:
        shading = float(cv["shading_factor"])
    else:
        shading = 0.9  # unknown surroundings: assume some shading
    roof_capacity_kw = roof_m2 * usable_fraction / config.AREA_PER_KW_M2

    # 2. What the household needs
    yield_per_kw = config.SPECIFIC_YIELD * shading
    monthly_units = None
    need_kw = None
    if monthly_bill is not None and monthly_bill > 0:
        monthly_units = bill_to_monthly_units(monthly_bill)
        need_kw = monthly_units * 12 / yield_per_kw

    # 3. Size = need capped by roof, within residential bounds
    if need_kw is None:
        size_kw = roof_capacity_kw
        limited_by = "roof"
        notes.append("No bill given, so the size fills the usable roof.")
    elif need_kw <= roof_capacity_kw:
        size_kw = need_kw
        limited_by = "bill"
    else:
        size_kw = roof_capacity_kw
        limited_by = "roof"
        notes.append(f"Your usage needs about {need_kw:.1f} kW but the roof fits about {roof_capacity_kw:.1f} kW.")

    if size_kw > config.MAX_KW:
        size_kw, limited_by = config.MAX_KW, "residential_cap"
        notes.append(f"Capped at {config.MAX_KW:.0f} kW, the residential limit used here.")
    feasible = roof_capacity_kw >= config.MIN_KW
    if not feasible:
        notes.append("The usable roof looks too small for a 1 kW system.")
    size_kw = max(config.MIN_KW, size_kw) if feasible else max(0.0, size_kw)
    size_kw = round(size_kw, 2)

    # 4. Confidence
    reasons: List[str] = []
    score = 0
    if roof_source == "image":
        score += 2
        reasons.append("roof measured from your image" if uploaded else "roof measured from satellite image")
    elif roof_source == "user":
        score += 2
        reasons.append("roof area given by you")
    else:
        reasons.append("roof size assumed")
    if precise_location:
        score += 1
        reasons.append("address located precisely")
    else:
        reasons.append("address located only approximately")
    if monthly_bill:
        score += 1
        reasons.append("sized from your bill")
    if cv:
        score += 1
    else:
        reasons.append("no satellite image")
    confidence = "high" if score >= 5 else "medium" if score >= 3 else "low"
    spread = {"high": 0.10, "medium": 0.20, "low": 0.30}[confidence]
    size_min = round(max(config.MIN_KW if feasible else 0.0, size_kw * (1 - spread)), 2)
    size_max = round(min(size_kw * (1 + spread), max(roof_capacity_kw, size_kw)), 2)

    # 5. Financials
    annual_generation = size_kw * yield_per_kw
    annual_use = monthly_units * 12 if monthly_units is not None else annual_generation
    self_used = min(annual_generation, annual_use)
    exported = annual_generation - self_used
    annual_savings = self_used * config.EFFECTIVE_TARIFF + exported * config.EXPORT_TARIFF
    gross_cost = size_kw * config.COST_PER_KW
    payback = gross_cost / annual_savings if annual_savings > 0 else None

    subsidy_cfg = config.load_subsidy_config()
    use_subsidy = subsidy_cfg.get("enabled", False) if include_subsidy is None else include_subsidy
    subsidy_info = None
    if use_subsidy:
        amount = subsidy_amount(size_kw, property_type, subsidy_cfg)
        net_cost = gross_cost - amount
        subsidy_info = {
            "scheme": subsidy_cfg.get("scheme"),
            "as_of": subsidy_cfg.get("as_of"),
            "source": subsidy_cfg.get("source"),
            "eligible": amount > 0,
            "amount": round(amount, 2),
            "net_cost": round(net_cost, 2),
            "payback": round(net_cost / annual_savings, 2) if annual_savings > 0 else None,
        }

    # 6. Explanation
    if limited_by == "bill":
        lead = f"Sized to cover about {monthly_units:.0f} units a month from your bill."
    elif limited_by == "roof":
        lead = f"Sized to the usable roof (about {roof_m2 * usable_fraction:.0f} m² of {roof_m2:.0f} m²)."
    else:
        lead = "Sized to the residential cap."
    if image_roof and (cv.get("nearby_tree_fraction") or 0) > 0.08:
        notes.append("Trees around the roof will cut generation somewhat.")
    if image_roof and (cv.get("obstruction_fraction") or 0) > 0.08:
        notes.append("Tanks and structures on the roof reduce the usable area.")
    if subsidy_info and subsidy_info["eligible"]:
        notes.append(f"Payback is on full cost; with the subsidy (rates as of {subsidy_info['as_of']}) "
                     f"it would be {subsidy_info['payback']} years.")
    explanation = " ".join([lead] + notes)

    return {
        "system_size_kw": {"min": size_min, "max": size_max},
        "recommended_kw": size_kw,
        "feasible": feasible,
        "size_limited_by": limited_by,
        "monthly_units": round(monthly_units, 1) if monthly_units is not None else None,
        "roof_area_m2": round(roof_m2, 1),
        "roof_area_source": roof_source,
        "usable_fraction": round(usable_fraction, 3),
        "shading_factor": round(shading, 3),
        "roof_capacity_kw": round(roof_capacity_kw, 2),
        "annual_generation_kwh": round(annual_generation, 0),
        "annual_savings": round(annual_savings, 2),
        "cost": round(gross_cost, 2),
        "subsidy": subsidy_info,
        "payback": round(payback, 2) if payback is not None else None,
        "confidence": confidence,
        "confidence_reasons": reasons,
        "explanation": explanation,
        "green_ratio": cv.get("green_ratio"),
        "edge_density": cv.get("edge_density"),
        "shading_score": round(shading, 2),
    }

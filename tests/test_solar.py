import pytest

from app.services.solar import bill_to_monthly_units, calculate_solar_estimate, pm_surya_ghar_subsidy

CV_GOOD = {"roof_found": True, "roof_area_m2": 140.0, "usable_fraction": 0.7, "shading_factor": 0.98,
           "obstruction_fraction": 0.05, "nearby_tree_fraction": 0.0, "green_ratio": 0.02, "edge_density": 0.03}


@pytest.mark.parametrize("kw,expected", [(1, 30000), (2, 60000), (2.5, 69000), (3, 78000), (5, 78000), (10, 78000)])
def test_subsidy_slabs(kw, expected):
    assert pm_surya_ghar_subsidy(kw, "independent") == pytest.approx(expected)


def test_no_household_subsidy_for_apartment():
    assert pm_surya_ghar_subsidy(3, "apartment") == 0


def test_bill_drives_size():
    sizes = [calculate_solar_estimate("x", bill, cv_analysis=CV_GOOD)["recommended_kw"] for bill in (1500, 3000, 5000)]
    assert sizes[0] < sizes[1] < sizes[2]
    # roughly proportional: doubling the energy part of the bill roughly doubles size
    assert sizes[1] / sizes[0] > 1.8


def test_roof_caps_size():
    small = dict(CV_GOOD, roof_area_m2=30.0)
    est = calculate_solar_estimate("x", 8000, cv_analysis=small)
    assert est["size_limited_by"] == "roof"
    assert est["recommended_kw"] == pytest.approx(30 * 0.7 / 10, abs=0.01)
    assert est["system_size_kw"]["max"] <= est["roof_capacity_kw"] + 1e-6


def test_units_from_bill():
    assert bill_to_monthly_units(130) == 0
    assert bill_to_monthly_units(1030) == pytest.approx(100)


def test_payback_uses_net_cost():
    est = calculate_solar_estimate("x", 3000, cv_analysis=CV_GOOD)
    assert est["net_cost"] == pytest.approx(est["cost"] - est["subsidy"])
    assert est["payback"] == pytest.approx(est["net_cost"] / est["annual_savings"], abs=0.01)
    assert est["subsidy"] > 0


def test_confidence_high_only_with_measured_roof():
    assert calculate_solar_estimate("x", 3000, cv_analysis=CV_GOOD)["confidence"] == "high"
    no_image = calculate_solar_estimate("x", 3000, cv_analysis=None)
    assert no_image["confidence"] == "low"
    assert no_image["roof_area_source"] == "area_prior"
    user_roof = calculate_solar_estimate("x", 3000, roof_area_sqft=1200, cv_analysis=None)
    assert user_roof["confidence"] == "medium"


def test_imprecise_location_ignores_image():
    est = calculate_solar_estimate("cidco", 3000, cv_analysis=CV_GOOD, precise_location=False)
    assert est["roof_area_source"] == "area_prior"
    assert est["confidence"] == "low"


def test_apartment_uses_terrace_share_not_building_roof():
    est = calculate_solar_estimate("x", 3000, property_type="apartment", cv_analysis=dict(CV_GOOD, roof_area_m2=400))
    assert est["roof_area_source"] == "area_prior"
    assert est["roof_area_m2"] < 25


def test_tiny_roof_is_flagged_infeasible():
    est = calculate_solar_estimate("x", 3000, cv_analysis=dict(CV_GOOD, roof_area_m2=10))
    assert est["feasible"] is False


def test_no_bill_fills_roof_and_stays_in_bounds():
    est = calculate_solar_estimate("x", None, cv_analysis=dict(CV_GOOD, roof_area_m2=2000))
    assert est["recommended_kw"] == 10
    assert est["size_limited_by"] == "residential_cap"

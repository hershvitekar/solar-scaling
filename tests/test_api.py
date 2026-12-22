import pytest

from app import config
from app.main import app, provider_dependency
from app.providers.google import GoogleProvider

CIDCO = "Plot 12, N-4 CIDCO"


def post(client, **body):
    return client.post("/estimate", json=body)


def test_precise_address_uses_image_and_is_high_confidence(client, provider):
    r = post(client, address=CIDCO, monthly_bill=3500)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["location_precision"] == "precise"
    assert j["image_used"] and j["roof_area_source"] == "image"
    assert j["confidence"] == "high"
    assert j["subsidy"] is None  # off by default
    assert provider.calls == {"geocode": 1, "satellite_image": 1}


def test_repeat_request_hits_cache_and_does_not_drift(client, provider):
    first = post(client, address=CIDCO, monthly_bill=3500).json()
    for _ in range(3):
        again = post(client, address=CIDCO, monthly_bill=3500).json()
    assert again["system_size_kw"] == first["system_size_kw"]
    assert again["api_calls"] == {"geocode": 0, "satellite_image": 0}
    assert provider.calls == {"geocode": 1, "satellite_image": 1}


def test_cache_respects_bill_and_property_type(client, provider):
    low = post(client, address=CIDCO, monthly_bill=1500).json()
    high = post(client, address=CIDCO, monthly_bill=4500).json()
    flat = post(client, address=CIDCO, monthly_bill=4500, property_type="apartment").json()
    assert low["recommended_kw"] < high["recommended_kw"]
    assert flat["recommended_kw"] < high["recommended_kw"]
    assert provider.calls == {"geocode": 1, "satellite_image": 1}


def test_nearby_different_building_is_not_reused(client, provider):
    post(client, address="Plot 12, N-4 CIDCO", monthly_bill=3000)
    house7 = post(client, address="Bibi ka Maqbara Road House 7, Chhatrapati Sambhajinagar", monthly_bill=3000)
    maqbara = post(client, address="Bibi Ka Maqbara, Chhatrapati Sambhajinagar", monthly_bill=3000)
    assert house7.status_code == maqbara.status_code == 200
    assert house7.json()["roof_area_m2"] == pytest.approx(99, rel=0.3)
    # 17 m away, approximate geocode: no image reuse, falls back with low confidence
    assert maqbara.json()["image_used"] is False
    assert maqbara.json()["confidence"] == "low"


def test_area_level_address_skips_image(client, provider):
    j = post(client, address="Garkheda Parisar", monthly_bill=2500).json()
    assert j["location_precision"] == "approximate"
    assert j["image_used"] is False and j["roof_area_source"] == "area_prior"
    assert j["confidence"] == "low"
    assert provider.calls["satellite_image"] == 0


def test_user_roof_area_lifts_confidence(client):
    j = post(client, address="Garkheda Parisar", monthly_bill=2500, roof_area_sqft=700).json()
    assert j["roof_area_source"] == "user"
    assert j["roof_area_m2"] == pytest.approx(700 / 10.7639, abs=0.2)


def test_unknown_address_is_400(client):
    assert post(client, address="asdfqwerty nowhere", monthly_bill=2000).status_code == 400


def test_out_of_city_match_is_rejected(client):
    r = post(client, address="Baker Street", monthly_bill=2000)
    assert r.status_code == 422 and "outside" in r.json()["detail"]


def test_missing_image_is_not_high_confidence(client, provider, monkeypatch):
    monkeypatch.setattr(provider, "satellite_image", lambda *a, **k: None)
    j = post(client, address=CIDCO, monthly_bill=3500).json()
    assert j["image_used"] is False
    assert j["confidence"] != "high"


def test_missing_api_key_is_an_error_not_a_fake_location(client):
    app.dependency_overrides[provider_dependency] = lambda: GoogleProvider(None)
    r = post(client, address="Anywhere 1", monthly_bill=2000)
    assert r.status_code == 503
    assert "GOOGLE_MAPS_API_KEY" in r.json()["detail"]


def test_bad_input_rejected(client):
    assert post(client, address="CIDCO", monthly_bill=-5).status_code == 422
    assert post(client, address="CIDCO", property_type="villa").status_code == 422


def test_subsidy_opt_in_shows_both_paybacks(client):
    house = post(client, address=CIDCO, monthly_bill=3500, include_subsidy=True).json()
    flat = post(client, address=CIDCO, monthly_bill=3500, property_type="apartment", include_subsidy=True).json()
    assert house["subsidy"]["eligible"] and house["subsidy"]["payback"] < house["payback"]
    assert house["subsidy"]["as_of"]
    assert flat["subsidy"]["eligible"] is False and flat["subsidy"]["amount"] == 0


def test_images_returned_on_request_even_from_cache(client, provider):
    import base64
    assert post(client, address=CIDCO, monthly_bill=3500).json()["images"] is None
    j = post(client, address=CIDCO, monthly_bill=3500, include_images=True).json()
    assert j["api_calls"]["satellite_image"] == 0  # served from the stored tile
    for k in ("satellite_png_base64", "overlay_png_base64"):
        assert base64.b64decode(j["images"][k])[:8] == b"\x89PNG\r\n\x1a\n"
    assert j["image_analysis"]["roof_found"]


def test_no_images_for_area_level_address(client):
    j = post(client, address="Garkheda Parisar", monthly_bill=2500, include_images=True).json()
    assert j["images"] is None


PIN = (19.87412, 75.36385)  # a fixture tile


def test_pinned_location_skips_geocoding_and_measures_roof(client, provider):
    r = post(client, address="H.No. 3, near Meraj Masjid, Nizamgunj Colony", monthly_bill=3500,
             latitude=PIN[0], longitude=PIN[1])
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["location_precision"] == "precise" and j["image_used"]
    assert provider.calls == {"geocode": 0, "satellite_image": 1}
    assert (j["latitude"], j["longitude"]) == PIN


def test_pinned_location_outside_city_is_rejected(client, provider):
    r = post(client, address="anywhere", latitude=18.52, longitude=73.85)
    assert r.status_code == 422 and "outside" in r.json()["detail"]
    assert provider.calls == {"geocode": 0, "satellite_image": 0}


def test_half_a_pin_is_rejected(client, provider):
    assert post(client, address="anywhere", latitude=PIN[0]).status_code == 422


def _upload_b64():
    import base64, pathlib
    png = pathlib.Path(__file__).parent / "fixtures" / "images" / "19.87412_75.36385.png"
    return base64.b64encode(png.read_bytes()).decode()


def test_uploaded_image_replaces_satellite_call(client, provider):
    # zoom-20 fixture tile here is 400 px * 0.1404 m = 56.2 m across
    j = post(client, address=CIDCO, monthly_bill=3500, roof_image_base64=_upload_b64(),
             roof_image_width_m=56.16).json()
    sat = post(client, address="Plot 12, N-4 CIDCO, again", monthly_bill=3500,
               latitude=19.87412, longitude=75.36385).json()
    assert j["image_source"] == "upload" and j["image_used"] and j["roof_area_source"] == "image"
    assert j["api_calls"]["satellite_image"] == 0
    assert j["roof_area_m2"] == pytest.approx(sat["roof_area_m2"], rel=0.05)


def test_uploaded_image_without_scale_uses_shading_but_not_area(client, provider):
    j = post(client, address=CIDCO, monthly_bill=3500, roof_image_base64=_upload_b64()).json()
    assert j["image_used"] and j["roof_area_source"] == "area_prior"
    assert j["image_analysis"]["scale_known"] is False and j["image_analysis"]["roof_area_m2"] is None
    assert "no scale" in j["explanation"] or any("scale" in n for n in j.get("notes", []))


def test_unreadable_upload_is_rejected(client, provider):
    r = post(client, address=CIDCO, roof_image_base64="bm90IGFuIGltYWdl")
    assert r.status_code == 422 and "image" in r.json()["detail"]

"""Streamlit front end for the solar estimate API.

Run (on the HP):  ./venv/bin/streamlit run streamlit_app.py
By default it calls the API in-process. Set SOLAR_API_URL (e.g. http://127.0.0.1:8000)
to call a separately running uvicorn instead. SOLAR_PROVIDER=fixture keeps it offline.
"""
import base64
import json
import os

import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("SOLAR_API_URL")
FIXTURE_GEOCODES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "fixtures", "geocode.json")


@st.cache_resource
def _client():
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)


def call_api(body: dict):
    if API_URL:
        r = requests.post(f"{API_URL.rstrip('/')}/estimate", json=body, timeout=60)
    else:
        r = _client().post("/estimate", json=body)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {"detail": r.text}


def rupees(x):
    return "—" if x is None else f"₹{x:,.0f}"


st.set_page_config(page_title="Rooftop solar estimate", page_icon="☀️", layout="wide")
st.title("Rooftop solar estimate")
provider = os.getenv("SOLAR_PROVIDER", "google")
st.caption(f"Chhatrapati Sambhajinagar · data source: **{provider}**"
           + (" (offline test data, no Google calls)" if provider == "fixture" else ""))

with st.sidebar:
    st.header("Inputs")
    if provider == "fixture" and os.path.exists(FIXTURE_GEOCODES):
        samples = list(json.load(open(FIXTURE_GEOCODES)).keys())
        address = st.selectbox("Address (test addresses)", samples, accept_new_options=True)
    else:
        address = st.text_input("Address", placeholder="House no., street, area")
    know_bill = st.checkbox("I know my monthly bill", value=True)
    monthly_bill = st.number_input("Monthly electricity bill (₹)", min_value=0.0, value=3000.0, step=100.0,
                                   disabled=not know_bill)
    property_type = st.radio("Property type", ["independent", "apartment"], horizontal=True)
    know_roof = st.checkbox("I know the roof area (or my share of the terrace)")
    roof_area = st.number_input("Roof area (sq ft)", min_value=1.0, value=1000.0, step=50.0, disabled=not know_roof)
    include_subsidy = st.checkbox("Show PM Surya Ghar subsidy", value=False,
                                  help="Off by default: the scheme's rates can change or end.")
    go = st.button("Estimate", type="primary", width="stretch")

if not go:
    st.info("Fill in the inputs on the left and press **Estimate**.")
    st.stop()

body = {
    "address": address,
    "monthly_bill": monthly_bill if know_bill else None,
    "property_type": property_type,
    "roof_area_sqft": roof_area if know_roof else None,
    "include_subsidy": include_subsidy,
    "include_images": True,
}
with st.spinner("Estimating…"):
    status, res = call_api(body)

if status != 200:
    st.error(f"{status}: {res.get('detail')}")
    st.stop()

# Headline
conf_icon = {"high": "🟢", "medium": "🟡", "low": "🔴"}[res["confidence"]]
st.subheader(f"{res['recommended_kw']} kW recommended  ·  {conf_icon} {res['confidence']} confidence")
st.write(res["explanation"])
if not res["feasible"]:
    st.warning("The usable roof looks too small for a 1 kW system.")

c = st.columns(3)
c[0].metric("System size", f"{res['system_size_kw']['min']:.1f}–{res['system_size_kw']['max']:.1f} kW")
c[1].metric("Cost", rupees(res["cost"]))
c[2].metric("Payback (full cost)", "—" if res["payback"] is None else f"{res['payback']} yrs")
c = st.columns(3)
c[0].metric("Savings / year", rupees(res["annual_savings"]))
c[1].metric("Generation / year", f"{res['annual_generation_kwh']:,.0f} kWh")
c[2].metric("Roof capacity", f"{res['roof_capacity_kw']} kW")

sub = res.get("subsidy")
if sub:
    if sub["eligible"]:
        s = st.columns(3)
        s[0].metric("Subsidy", rupees(sub["amount"]))
        s[1].metric("Cost after subsidy", rupees(sub["net_cost"]))
        s[2].metric("Payback with subsidy", f"{sub['payback']} yrs")
    else:
        st.info("Not eligible for the household subsidy with this property type.")
    st.caption(f"{sub['scheme']} · rates as of {sub['as_of']} · check {sub['source']} for current rates")

# Images
st.divider()
st.subheader("Images used")
imgs = res.get("images")
if imgs:
    left, right = st.columns(2)
    left.image(base64.b64decode(imgs["satellite_png_base64"]), caption="Satellite tile (zoom 20)",
               width="stretch")
    if imgs.get("overlay_png_base64"):
        right.image(base64.b64decode(imgs["overlay_png_base64"]), caption="What the analysis found",
                    width="stretch")
        right.markdown("<br>".join(
            f"<span style='display:inline-block;width:12px;height:12px;background:{v};"
            f"border-radius:2px;margin-right:6px'></span>{k}" for k, v in imgs["legend"].items()),
            unsafe_allow_html=True)
    else:
        right.info("No roof could be isolated in this image, so it was not used for sizing.")
elif res["location_precision"] == "approximate":
    st.info("The address matched only an area, not a building, so no satellite image was used. "
            "Add a house or plot number, or enter the roof area.")
else:
    st.info("No satellite image was available for this location.")

# Details
st.divider()
d1, d2 = st.columns(2)
with d1:
    st.subheader("Location and roof")
    st.table(pd.DataFrame({"value": {
        "Matched address": res.get("formatted_address"),
        "Coordinates": f"{res['latitude']:.5f}, {res['longitude']:.5f}",
        "Location precision": res["location_precision"],
        "Roof area": f"{res['roof_area_m2']} m² ({res['roof_area_source']})",
        "Usable fraction": res["usable_fraction"],
        "Shading factor": res["shading_factor"],
        "Roof capacity": f"{res['roof_capacity_kw']} kW",
        "Size limited by": res["size_limited_by"],
        "Monthly units (from bill)": res.get("monthly_units"),
    }}).astype(str))
with d2:
    st.subheader("Why this confidence")
    for r in res["confidence_reasons"]:
        st.write(f"• {r}")
    if res.get("image_analysis"):
        st.subheader("Image analysis")
        st.table(pd.DataFrame({"value": res["image_analysis"]}).astype(str))
    st.caption(f"Paid API calls for this request: {res['api_calls']}")

with st.expander("Full API response"):
    trimmed = {k: v for k, v in res.items() if k != "images"}
    st.json(trimmed)

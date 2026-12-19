"""Streamlit front end for the solar estimate API.

Run (on the HP):  scripts/run_ui.sh   (or ./venv/bin/streamlit run streamlit_app.py)
By default it calls the API in-process. Set SOLAR_API_URL (e.g. http://127.0.0.1:8000)
to call a separately running uvicorn instead. SOLAR_PROVIDER=fixture keeps it offline.
"""
import base64
import json
import os

import requests
import streamlit as st

API_URL = os.getenv("SOLAR_API_URL")
PROVIDER = os.getenv("SOLAR_PROVIDER", "google")
FIXTURE_GEOCODES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "fixtures", "geocode.json")
CONFIDENCE_BADGE = {
    "high": ("green", ":material/check_circle:"),
    "medium": ("orange", ":material/info:"),
    "low": ("red", ":material/warning:"),
}
LIMITED_BY = {"bill": "your bill", "roof": "roof space", "residential_cap": "the 10 kW residential cap"}
ROOF_SOURCE = {"image": "measured from satellite image", "user": "entered by you", "area_prior": "neighbourhood average"}


STEP_PROGRESS = {"geocode": 0.15, "image": 0.40, "analysis": 0.65, "sizing": 0.80, "save": 0.90, "done": 1.0}
STEP_ICON = {"geocode": ":material/location_on:", "image": ":material/satellite_alt:",
             "analysis": ":material/roofing:", "sizing": ":material/calculate:",
             "save": ":material/save:", "done": ":material/check_circle:"}


@st.cache_resource
def database():
    from app.database import SessionLocal, init_db

    init_db()
    return SessionLocal


@st.cache_data
def sample_addresses() -> list[str]:
    with open(FIXTURE_GEOCODES, encoding="utf-8") as f:
        return list(json.load(f).keys())


def call_api(body: dict, on_step) -> tuple[int, dict]:
    """Run an estimate, calling on_step(step, detail) as each step starts."""
    if API_URL:  # remote API: one request, no per-step updates
        on_step("geocode", f"Calling the API at {API_URL}")
        r = requests.post(f"{API_URL.rstrip('/')}/estimate", json=body, timeout=60)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {"detail": r.text}

    from app.providers import ProviderError, get_provider
    from app.schemas import EstimateRequest
    from app.services.pipeline import EstimateError, run_estimate

    db = database()()
    try:
        result = run_estimate(EstimateRequest(**body), db, get_provider(), progress=on_step)
        return 200, result.model_dump(mode="json")
    except EstimateError as e:
        return e.status_code, {"detail": e.detail}
    except ProviderError as e:
        return 503, {"detail": str(e)}
    finally:
        db.close()


def rupees(x: float | None) -> str:
    return "—" if x is None else f"₹{x:,.0f}"


st.set_page_config(page_title="Rooftop solar estimate", page_icon=":material/solar_power:", layout="wide")
st.session_state.setdefault("result", None)
st.session_state.setdefault("steps", [])

st.title("Rooftop solar estimate")
st.caption(
    f"Chhatrapati Sambhajinagar · data source: **{PROVIDER}**"
    + (" (offline test data, no Google calls)" if PROVIDER == "fixture" else "")
)

# Inputs: a form, so nothing runs until "Estimate" is pressed.
with st.sidebar:
    with st.form("inputs", border=False):
        st.header("Inputs")
        if PROVIDER == "fixture" and os.path.exists(FIXTURE_GEOCODES):
            address = st.selectbox("Address (test addresses)", sample_addresses(), accept_new_options=True,
                                   key="address")
        else:
            address = st.text_input("Address", placeholder="House no., street, area", key="address")
        monthly_bill = st.number_input("Monthly electricity bill (₹)", min_value=0.0, value=None, step=100.0,
                                       placeholder="e.g. 3000", key="monthly_bill",
                                       help="Leave empty if unknown: the roof sets the size.")
        property_type = st.segmented_control("Property type", ["independent", "apartment"], default="independent",
                                             required=True, format_func=str.capitalize, key="property_type")
        roof_area = st.number_input("Roof area (sq ft), if known", min_value=1.0, value=None, step=50.0,
                                    placeholder="Optional", key="roof_area_sqft",
                                    help="For a flat, your share of the terrace.")
        include_subsidy = st.toggle("Show PM Surya Ghar subsidy", value=False, key="include_subsidy",
                                    help="Off by default: the scheme's rates can change or end.")
        submitted = st.form_submit_button("Estimate", type="primary", icon=":material/calculate:",
                                          width="stretch", key="estimate")

if submitted:
    body = {
        "address": address,
        "monthly_bill": monthly_bill,
        "property_type": property_type,
        "roof_area_sqft": roof_area,
        "include_subsidy": include_subsidy,
        "include_images": True,
    }
    steps: list[tuple[str, str]] = []
    with st.status("Estimating…", expanded=True) as status_box:
        bar = st.progress(0.0, text="Starting")

        def on_step(step: str, detail: str) -> None:
            steps.append((step, detail))
            bar.progress(STEP_PROGRESS.get(step, 0.0), text=detail)
            if step != "done":
                st.markdown(f"{STEP_ICON.get(step, '')} {detail}")

        code, payload = call_api(body, on_step)
        if code == 200:
            status_box.update(label="Estimate ready", state="complete", expanded=False)
        else:
            status_box.update(label="Estimate failed", state="error", expanded=True)
    st.session_state.result = (code, payload)
    st.session_state.steps = steps
elif st.session_state.steps:
    with st.status("Estimate ready" if st.session_state.result[0] == 200 else "Estimate failed",
                   state="complete" if st.session_state.result[0] == 200 else "error", expanded=False):
        for step, detail in st.session_state.steps:
            if step != "done":
                st.markdown(f"{STEP_ICON.get(step, '')} {detail}")

if st.session_state.result is None:
    st.info("Fill in the inputs on the left and press **Estimate**.", icon=":material/arrow_back:")
    st.stop()

status, res = st.session_state.result
if status != 200:
    st.error(res.get("detail"), title=f"Could not estimate (error {status})", icon=":material/error:")
    st.stop()

# Headline
color, icon = CONFIDENCE_BADGE[res["confidence"]]
with st.container(horizontal=True, vertical_alignment="center"):
    st.subheader(f"{res['recommended_kw']} kW recommended")
    st.badge(f"{res['confidence'].capitalize()} confidence", color=color, icon=icon)
st.markdown(res["explanation"])
if not res["feasible"]:
    st.warning("The usable roof looks too small for a 1 kW system.", icon=":material/roofing:")

row = st.columns(3)
row[0].metric("System size (kW)", f"{res['system_size_kw']['min']:.1f}–{res['system_size_kw']['max']:.1f}",
              border=True, height="stretch", help=f"Size limited by {LIMITED_BY[res['size_limited_by']]}")
row[1].metric("Cost", rupees(res["cost"]), border=True, height="stretch")
row[2].metric("Payback (full cost)", "—" if res["payback"] is None else f"{res['payback']} yrs",
              border=True, height="stretch")
row = st.columns(3)
row[0].metric("Savings / year", rupees(res["annual_savings"]), border=True, height="stretch")
row[1].metric("Generation (kWh / year)", f"{res['annual_generation_kwh']:,.0f}", border=True, height="stretch")
row[2].metric("Roof capacity", f"{res['roof_capacity_kw']} kW", border=True, height="stretch")

sub = res.get("subsidy")
if sub:
    if sub["eligible"]:
        row = st.columns(3)
        row[0].metric("Subsidy", rupees(sub["amount"]), border=True, height="stretch")
        row[1].metric("Cost after subsidy", rupees(sub["net_cost"]), border=True, height="stretch")
        row[2].metric("Payback with subsidy", f"{sub['payback']} yrs", border=True, height="stretch")
    else:
        st.info("This property type doesn't qualify for the household subsidy.", icon=":material/info:")
    st.caption(f"{sub['scheme']} · rates as of {sub['as_of']} · check {sub['source']} for current rates")

# Images
st.subheader("Images used")
imgs = res.get("images")
if imgs:
    left, right = st.columns(2)
    left.image(base64.b64decode(imgs["satellite_png_base64"]), caption="Satellite tile (zoom 20)", width="stretch",
               alt=f"Top-down satellite view centred on {res.get('formatted_address') or 'the address'}")
    if imgs.get("overlay_png_base64"):
        right.image(base64.b64decode(imgs["overlay_png_base64"]), caption="What the analysis found", width="stretch",
                    alt=(f"Same view with the detected roof of about {res['roof_area_m2']:.0f} m² outlined, "
                         "obstructions and nearby trees highlighted"))
        right.markdown(
            "- :green[:material/crop_square:] **Green outline**: roof edge\n"
            "- :green[:material/square:] **Light green fill**: usable roof\n"
            "- :red[:material/square:] **Red**: tanks, headrooms and other obstructions\n"
            "- :orange[:material/square:] **Orange**: trees over the roof\n"
            "- :yellow[:material/square:] **Yellow**: trees within 6 m (shade)\n"
            "- :blue[:material/crop_square:] **Blue outline**: 6 m shade ring"
        )
    else:
        right.info("No roof could be isolated in this image, so it was not used for sizing.",
                   icon=":material/image_not_supported:")
elif res["location_precision"] == "approximate":
    st.info("Add a house or plot number, or enter the roof area.", title="Address matched only an area",
            icon=":material/location_off:")
else:
    st.info("No satellite image was available for this location.", icon=":material/image_not_supported:")

# Details
left, right = st.columns(2)
with left:
    st.subheader("Location and roof")
    st.table({
        "Matched address": res.get("formatted_address") or "—",
        "Coordinates": f"{res['latitude']:.5f}, {res['longitude']:.5f}",
        "Location precision": res["location_precision"],
        "Roof area": f"{res['roof_area_m2']} m² ({ROOF_SOURCE[res['roof_area_source']]})",
        "Usable fraction": f"{res['usable_fraction']:.0%}",
        "Shading factor": f"{res['shading_factor']:.0%}",
        "Roof capacity": f"{res['roof_capacity_kw']} kW",
        "Size limited by": LIMITED_BY[res["size_limited_by"]],
        "Monthly units (from bill)": "—" if res.get("monthly_units") is None else f"{res['monthly_units']:.0f}",
    }, border="horizontal", alt="Location match and roof measurements behind the estimate")
with right:
    st.subheader("Why this confidence")
    st.markdown("\n".join(f"- {r}" for r in res["confidence_reasons"]))
    if res.get("image_analysis"):
        st.subheader("Image analysis")
        st.table({k: "—" if v is None else str(v) for k, v in res["image_analysis"].items()},
                 border="horizontal", alt="Raw measurements from the satellite image analysis")
    st.caption(f"Paid API calls for this request: {res['api_calls']}")

with st.expander("Full API response", icon=":material/data_object:"):
    st.json({k: v for k, v in res.items() if k != "images"})

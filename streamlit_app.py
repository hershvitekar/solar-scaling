"""Streamlit front end for the rooftop solar estimate.

Run (on the HP):  scripts/run_ui.sh [google]
Runs the estimate pipeline in-process so each step can be shown live. Set
SOLAR_API_URL (e.g. http://127.0.0.1:8000) to call a separate API instead
(no per-step updates then). SOLAR_PROVIDER=fixture keeps it offline.
"""
import base64
import json
import os
import re
import time

import requests
import streamlit as st

API_URL = os.getenv("SOLAR_API_URL")
PROVIDER = os.getenv("SOLAR_PROVIDER", "google")
FIXTURE_GEOCODES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "fixtures", "geocode.json")
YEARS = 25

STEPS = [  # (key, title, icon)
    ("geocode", "Locate", ":material/location_on:"),
    ("image", "Image", ":material/satellite_alt:"),
    ("analysis", "Roof", ":material/roofing:"),
    ("sizing", "Sizing", ":material/calculate:"),
    ("save", "Save", ":material/save:"),
]
STATE_BADGE = {
    "waiting": ":gray-badge[Waiting]",
    "running": ":orange-badge[:material/progress_activity: Running]",
    "done": ":green-badge[:material/check: Done]",
    "cached": ":blue-badge[:material/bolt: Cached]",
    "skipped": ":gray-badge[Skipped]",
    "failed": ":red-badge[:material/close: Failed]",
}
CONFIDENCE_BADGE = {
    "high": ("green", ":material/verified:"),
    "medium": ("orange", ":material/info:"),
    "low": ("red", ":material/warning:"),
}
LIMITED_BY = {"bill": "your bill", "roof": "roof space", "residential_cap": "the 10 kW residential cap"}
ROOF_SOURCE = {"image": "measured from the image", "user": "entered by you", "area_prior": "neighbourhood average"}


@st.cache_resource
def database():
    from app.database import SessionLocal, init_db

    init_db()
    return SessionLocal


@st.cache_resource
def warm_up() -> bool:
    """Import the heavy pipeline (OpenCV, NumPy) once, before the first click."""
    import app.services.pipeline  # noqa: F401

    database()
    return True


@st.cache_data
def sample_addresses() -> list[str]:
    with open(FIXTURE_GEOCODES, encoding="utf-8") as f:
        return list(json.load(f).keys())


PIN_RE = re.compile(r"(-?\d{1,2}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)")
PIN_HELP = ("In Google Maps, right-click your roof and click the numbers at the top of the menu to copy "
            "them, then paste them here. A Google Maps link with @lat,lng in it works too.")


def parse_pin(text: str | None) -> tuple[float, float] | None:
    """'19.88290, 75.34068' (or a Maps link containing it) -> (lat, lng). Empty -> None."""
    if not text or not text.strip():
        return None
    m = PIN_RE.search(text)
    if not m:
        raise ValueError("Couldn't read the exact roof location. Paste it as latitude, longitude, "
                         "for example 19.88290, 75.34068.")
    return float(m.group(1)), float(m.group(2))


def call_api(body: dict, on_step) -> tuple[int, dict]:
    """Run an estimate, calling on_step(step, detail) as each step starts."""
    if API_URL:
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
    if x is None:
        return "—"
    if x >= 100000:
        return f"₹{x / 100000:.2f} L"
    return f"₹{x:,.0f}"


def render_step(slot, title: str, icon: str, state: str, detail: str = "", ms: float | None = None) -> None:
    with slot.container(border=True, height="stretch"):
        st.markdown(f"{icon} **{title}**")
        st.markdown(STATE_BADGE[state])
        timing = f"{ms / 1000:.1f} s · " if ms is not None and state in ("done", "failed") else ""
        if detail or timing:
            st.caption(timing + detail)


def step_state(detail: str) -> str:
    low = detail.lower()
    if "cache" in low:
        return "cached"
    if "skipped" in low or "only an area" in low or "no satellite image" in low:
        return "skipped"
    return "running"


# Shortest time a step stays on "Running". Cache hits and fast failures finish in
# milliseconds, which is too quick for anyone watching the demo to see.
MIN_STEP_S = 0.4


class StepTracker:
    """Row of step cards that update live while the estimate runs."""

    def __init__(self):
        cols = st.columns(len(STEPS), gap="small")
        self.slots = {key: col.empty() for (key, _, _), col in zip(STEPS, cols)}
        self.record = {key: {"state": "waiting", "detail": "", "ms": None} for key, _, _ in STEPS}
        self.current: str | None = None
        self.started = 0.0
        self.draw_all()

    def draw(self, key: str) -> None:
        title, icon = next((t, i) for k, t, i in STEPS if k == key)
        r = self.record[key]
        render_step(self.slots[key], title, icon, r["state"], r["detail"], r["ms"])

    def draw_all(self) -> None:
        for key, _, _ in STEPS:
            self.draw(key)

    def finish_current(self, state: str = "done") -> None:
        if self.current and self.record[self.current]["state"] == "running":
            elapsed = time.perf_counter() - self.started
            if elapsed < MIN_STEP_S:
                time.sleep(MIN_STEP_S - elapsed)
            self.record[self.current].update(state=state, ms=(time.perf_counter() - self.started) * 1000)
            self.draw(self.current)
        self.current = None

    def __call__(self, step: str, detail: str) -> None:
        self.finish_current()
        if step == "done":
            return
        state = step_state(detail)
        self.record[step].update(state=state, detail=detail)
        if state == "running":
            self.current, self.started = step, time.perf_counter()
        self.draw(step)

    def fail(self) -> None:
        self.finish_current("failed")


def replay_steps(record: dict) -> None:
    cols = st.columns(len(STEPS), gap="small")
    for (key, title, icon), col in zip(STEPS, cols):
        r = record[key]
        render_step(col, title, icon, r["state"], r["detail"], r["ms"])


def payback_chart(res: dict) -> None:
    savings = res["annual_savings"]
    series = [{"name": "Without subsidy", "type": "line", "showSymbol": False, "smooth": False,
               "data": [round(-res["cost"] + savings * y) for y in range(YEARS + 1)],
               "markLine": {"silent": True, "symbol": "none", "data": [{"yAxis": 0}],
                            "label": {"formatter": "Break-even"}}}]
    sub = res.get("subsidy")
    if sub and sub["eligible"]:
        series.append({"name": "With subsidy", "type": "line", "showSymbol": False,
                       "data": [round(-sub["net_cost"] + savings * y) for y in range(YEARS + 1)]})
    st.echarts_chart(
        {
            "tooltip": {"trigger": "axis", "valueFormatter": "₹%,d"},
            "legend": {"top": 0},
            "grid": {"left": 70, "right": 20, "top": 40, "bottom": 40},
            "xAxis": {"type": "category", "data": [str(y) for y in range(YEARS + 1)], "name": "Years",
                      "nameLocation": "middle", "nameGap": 28},
            "yAxis": {"type": "value", "name": "Net position (₹)", "axisLabel": {"formatter": "compact"}},
            "series": series,
        },
        height=320,
        alt=(f"Cumulative savings minus system cost over {YEARS} years, crossing break-even after about "
             f"{res['payback']} years"),
    )
    st.caption("Simple view: today's tariff, no price rises or panel ageing. Panels typically last 25 years.")


# ---------------------------------------------------------------- page
st.set_page_config(page_title="Rooftop solar estimate", page_icon=":material/solar_power:", layout="wide")
st.session_state.setdefault("result", None)
st.session_state.setdefault("steps", None)
warm_up()

with st.container(horizontal=True, vertical_alignment="center"):
    st.title("Rooftop solar estimate", icon=":material/wb_sunny:")
    if PROVIDER == "fixture":
        st.badge("Test data", icon=":material/science:", color="gray")
    else:
        st.badge("Live: Google Maps", icon=":material/public:", color="green")
st.caption("Size, cost and payback for a rooftop system in Chhatrapati Sambhajinagar, "
           "from an address and an electricity bill.")

with st.sidebar:
    with st.form("inputs", border=False):
        st.header("Your home")
        if PROVIDER == "fixture" and os.path.exists(FIXTURE_GEOCODES):
            address = st.selectbox("Address (test addresses)", sample_addresses(), accept_new_options=True,
                                   key="address")
        else:
            address = st.text_input("Address", placeholder="House no., street, area", key="address")
        pin = st.text_input("Exact roof location (optional)", placeholder="e.g. 19.88290, 75.34068", key="pin",
                            help="Use this when the address only matches an area. " + PIN_HELP)
        monthly_bill = st.number_input("Monthly electricity bill (₹)", min_value=0.0, value=None, step=100.0,
                                       placeholder="e.g. 3000", key="monthly_bill",
                                       help="Leave empty if unknown: the roof sets the size.")
        property_type = st.segmented_control("Property type", ["independent", "apartment"], default="independent",
                                             required=True, format_func=str.capitalize, key="property_type")
        with st.expander("Use your own roof image", icon=":material/add_photo_alternate:"):
            roof_image = st.file_uploader(
                "Roof image", type=["png", "jpg", "jpeg", "webp"], key="roof_image",
                help="A top-down snip with your roof in the middle, for example from Google Maps satellite view "
                     "(Win+Shift+S). Drag it here or click to browse; Windows also saves snips in "
                     "Pictures > Screenshots. It is used instead of the satellite image.")
            snip_width = st.number_input(
                "Width the image covers (m)", min_value=4.0, max_value=1000.0, value=None, step=5.0,
                placeholder="Optional", key="roof_image_width_m",
                help="Sets the scale. In Google Maps, right-click > Measure distance, and measure across the "
                     "snip from its left edge to its right edge. Without it, tanks, trees and shade are still "
                     "measured but the roof area is not.")
        roof_area = st.number_input("Roof area (sq ft), if known", min_value=1.0, value=None, step=50.0,
                                    placeholder="Optional", key="roof_area_sqft",
                                    help="Measured from the satellite image if empty. For a flat, your share "
                                         "of the terrace.")
        include_subsidy = st.toggle("Include PM Surya Ghar subsidy", value=False, key="include_subsidy",
                                    help="Off by default: the scheme's rates can change or end.")
        submitted = st.form_submit_button("Estimate", type="primary", icon=":material/bolt:",
                                          width="stretch", key="estimate")
    st.caption("Estimates are a first screen, not a quote. A site visit confirms the final design.")

if submitted:
    body = {"address": address, "monthly_bill": monthly_bill, "property_type": property_type,
            "roof_area_sqft": roof_area, "include_subsidy": include_subsidy, "include_images": True}
    try:
        pinned = parse_pin(pin)
    except ValueError as e:
        pinned = e
    if not address:
        st.session_state.result, st.session_state.steps = (422, {"detail": "Enter an address."}), None
    elif isinstance(pinned, ValueError):
        st.session_state.result, st.session_state.steps = (422, {"detail": str(pinned)}), None
    else:
        if pinned:
            body["latitude"], body["longitude"] = pinned
        if roof_image is not None:
            body["roof_image_base64"] = base64.b64encode(roof_image.getvalue()).decode()
            body["roof_image_width_m"] = snip_width
        tracker = StepTracker()
        code, payload = call_api(body, tracker)
        if code != 200:
            tracker.fail()
        st.session_state.result, st.session_state.steps = (code, payload), tracker.record
elif st.session_state.steps:
    replay_steps(st.session_state.steps)

if st.session_state.result is None:
    st.space("small")
    cols = st.columns(3)
    for col, (icon, title, text) in zip(cols, [
        (":material/location_on:", "1. Locate", "We find the building from the address."),
        (":material/satellite_alt:", "2. Measure", "A satellite image gives the roof size, tanks and nearby trees."),
        (":material/savings:", "3. Size and save", "Your bill sets the system size; we work out cost and payback."),
    ]):
        with col.container(border=True, height="stretch"):
            st.markdown(f"### {icon} {title}")
            st.markdown(text)
    st.caption("Enter your details on the left and press **Estimate**.")
    st.stop()

status, res = st.session_state.result
if status != 200:
    st.error(res.get("detail"), title=f"Could not estimate (error {status})", icon=":material/error:")
    st.stop()

# ---------------------------------------------------------------- results
color, icon = CONFIDENCE_BADGE[res["confidence"]]
with st.container(border=True):
    with st.container(horizontal=True, vertical_alignment="center"):
        st.header(f"{res['recommended_kw']} kW rooftop system", icon=":material/solar_power:")
        st.badge(f"{res['confidence'].capitalize()} confidence", color=color, icon=icon)
    st.markdown(res["explanation"])
    if res.get("formatted_address"):
        st.caption(f":material/location_on: {res['formatted_address']}")
if res["location_precision"] == "approximate" and res.get("image_source") != "upload":
    st.info(f"Google placed this at {res.get('formatted_address') or 'an area'}, not at your house, so the roof "
            "was not measured. To measure it, paste your roof's location into **Exact roof location** and press "
            "Estimate again. " + PIN_HELP, title="Address matched only an area", icon=":material/location_off:")
if not res["feasible"]:
    st.warning("The usable roof looks too small for a 1 kW system.", icon=":material/roofing:")

row = st.columns(4)
row[0].metric("Size (kW)", f"{res['system_size_kw']['min']:.1f}–{res['system_size_kw']['max']:.1f}",
              icon=":material/solar_power:", border=True, height="stretch",
              help=f"Size limited by {LIMITED_BY[res['size_limited_by']]}")
row[1].metric("System cost", rupees(res["cost"]), icon=":material/payments:", border=True, height="stretch")
row[2].metric("Savings per year", rupees(res["annual_savings"]), icon=":material/savings:", border=True,
              height="stretch")
row[3].metric("Payback", "—" if res["payback"] is None else f"{res['payback']} yrs", icon=":material/schedule:",
              border=True, height="stretch", help="On the full cost, without subsidy")

sub = res.get("subsidy")
if sub:
    if sub["eligible"]:
        row = st.columns(4)
        row[0].metric("Subsidy", rupees(sub["amount"]), icon=":material/account_balance:", border=True,
                      height="stretch")
        row[1].metric("Net cost", rupees(sub["net_cost"]), icon=":material/sell:", border=True,
                      height="stretch")
        row[2].metric("With subsidy", f"{sub['payback']} yrs", icon=":material/schedule:", border=True,
                      height="stretch")
        row[3].metric("kWh / year", f"{res['annual_generation_kwh']:,.0f}", icon=":material/bolt:",
                      border=True, height="stretch")
    else:
        st.info("This property type doesn't qualify for the household subsidy.", icon=":material/info:")
    st.caption(f"{sub['scheme']} · rates as of {sub['as_of']} · check {sub['source']} for current rates")

tab_payback, tab_roof, tab_details, tab_raw = st.tabs(
    [":material/trending_up: Payback", ":material/roofing: Roof analysis", ":material/fact_check: How it was sized",
     ":material/data_object: API response"])

with tab_payback:
    payback_chart(res)

with tab_roof:
    imgs = res.get("images")
    if imgs:
        left, right = st.columns(2)
        left.image(base64.b64decode(imgs["satellite_png_base64"]),
                   caption="Your image" if res.get("image_source") == "upload" else "Satellite image (zoom 20)",
                   width="stretch",
                   alt=f"Top-down satellite view centred on {res.get('formatted_address') or 'the address'}")
        if imgs.get("overlay_png_base64"):
            right.image(base64.b64decode(imgs["overlay_png_base64"]), caption="What the analysis found",
                        width="stretch",
                        alt=(f"Same view with the detected roof of about {res['roof_area_m2']:.0f} m² outlined, "
                             "obstructions and nearby trees highlighted"))
        else:
            right.info("No roof could be isolated in this image, so it was not used for sizing.",
                       icon=":material/image_not_supported:")
        legend, numbers = st.columns(2)
        legend.markdown(
            "- :green-badge[Green outline] roof edge\n"
            "- :green-badge[Light green fill] usable roof\n"
            "- :red-badge[Red] tanks, headrooms and other obstructions\n"
            "- :orange-badge[Orange] trees over the roof\n"
            "- :yellow-badge[Yellow] trees within 6 m (shade)\n"
            "- :blue-badge[Blue outline] 6 m shade ring"
        )
        if res.get("image_analysis"):
            ia = res["image_analysis"]
            numbers.table({
                "Roof area": "—" if ia.get("roof_area_m2") is None else f"{ia['roof_area_m2']} m²",
                "Usable share": "—" if ia.get("usable_fraction") is None else f"{ia['usable_fraction']:.0%}",
                "Obstructions": "—" if ia.get("obstruction_fraction") is None
                else f"{ia['obstruction_fraction']:.0%} of roof",
                "Trees around roof": "—" if ia.get("nearby_tree_fraction") is None
                else f"{ia['nearby_tree_fraction']:.0%} of 6 m ring",
                "Sunlight kept (shading)": "—" if ia.get("shading_factor") is None
                else f"{ia['shading_factor']:.0%}",
                "Ground resolution": f"{ia['meters_per_pixel']} m / pixel",
            }, border="horizontal", alt="Measurements taken from the satellite image")
    elif res["location_precision"] == "approximate":
        st.info("Paste your roof's location into **Exact roof location**, or enter the roof area.",
                title="Address matched only an area", icon=":material/location_off:")
    else:
        st.info("No satellite image was available for this location.", icon=":material/image_not_supported:")

with tab_details:
    left, right = st.columns(2)
    with left:
        st.subheader("Location and roof")
        st.table({
            "Matched address": res.get("formatted_address") or "—",
            "Coordinates": f"{res['latitude']:.5f}, {res['longitude']:.5f}",
            "Location precision": res["location_precision"],
            "Roof area": f"{res['roof_area_m2']} m² ({ROOF_SOURCE[res['roof_area_source']]})",
            "Usable share": f"{res['usable_fraction']:.0%}",
            "Sunlight kept (shading)": f"{res['shading_factor']:.0%}",
            "Roof capacity": f"{res['roof_capacity_kw']} kW",
            "Size limited by": LIMITED_BY[res["size_limited_by"]],
            "Monthly units (from bill)": "—" if res.get("monthly_units") is None else f"{res['monthly_units']:.0f}",
            "Generation": f"{res['annual_generation_kwh']:,.0f} kWh / year",
        }, border="horizontal", alt="Location match and roof measurements behind the estimate")
    with right:
        st.subheader("Why this confidence")
        st.markdown("\n".join(f"- {r}" for r in res["confidence_reasons"]))
        st.caption(f"Paid API calls for this request: geocoding {res['api_calls']['geocode']}, "
                   f"satellite image {res['api_calls']['satellite_image']}")

with tab_raw:
    st.json({k: v for k, v in res.items() if k != "images"}, expanded=1)

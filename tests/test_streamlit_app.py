"""Drive the Streamlit page headlessly against the fixture provider."""
import os

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = os.path.join(os.path.dirname(os.path.dirname(__file__)), "streamlit_app.py")
CIDCO = "Plot 12, N-4 CIDCO, Chhatrapati Sambhajinagar, Maharashtra, India"


@pytest.fixture(autouse=True)
def ui_db(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'ui.db'}")


def run(address, bill=3000.0, subsidy=False, roof=None):
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at.selectbox(key="address").set_value(address)
    at.number_input(key="monthly_bill").set_value(bill)
    at.number_input(key="roof_area_sqft").set_value(roof)
    at.toggle(key="include_subsidy").set_value(subsidy)
    at.button(key="estimate").click().run()
    assert not at.exception, at.exception
    return at


def labels(at):
    return [m.label for m in at.metric]


def test_nothing_runs_before_submit():
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.metric and not at.exception


def test_precise_address_shows_results_and_both_images():
    at = run(CIDCO, subsidy=True)
    assert {"Size (kW)", "System cost", "Payback", "With subsidy"} <= set(labels(at))
    images = at.get("image")
    assert len(images) == 2
    assert all(i.proto.imgs[0].alt for i in images), "images need alt text"
    assert any("kW rooftop system" in h.value for h in at.header)


def test_subsidy_hidden_by_default():
    at = run(CIDCO)
    assert "With subsidy" not in labels(at)


def test_area_address_explains_missing_image():
    at = run("Garkheda Parisar, Chhatrapati Sambhajinagar, Maharashtra, India")
    assert any("matched only an area" in (getattr(i, "title", "") or "") + i.value for i in at.info)


def test_out_of_city_shows_error():
    at = run("Baker Street, Chhatrapati Sambhajinagar, Maharashtra, India")
    assert at.error and "outside" in at.error[0].value


def test_steps_are_reported():
    at = run(CIDCO)
    text = " ".join(m.value for m in at.markdown).lower() + " ".join(c.value for c in at.caption).lower()
    # first run fetches; later runs in the same process may be served from cache
    for phrase in ("locate", "satellite", "roof", "sizing", "done"):
        assert phrase in text, text


def test_pinned_location_measures_roof_for_area_address():
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at.selectbox(key="address").set_value("Garkheda Parisar, Chhatrapati Sambhajinagar, Maharashtra, India")
    at.number_input(key="monthly_bill").set_value(3000.0)
    at.text_input(key="pin").set_value("https://www.google.com/maps/@19.87412,75.36385,20z")
    at.button(key="estimate").click().run()
    assert not at.exception, at.exception
    assert len(at.get("image")) == 2
    assert not any("matched only an area" in (getattr(i, "title", "") or "") for i in at.info)


def test_unreadable_pin_shows_error():
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at.selectbox(key="address").set_value(CIDCO)
    at.text_input(key="pin").set_value("my house")
    at.button(key="estimate").click().run()
    assert at.error and "exact roof location" in at.error[0].value

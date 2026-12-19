"""Drive the Streamlit page headlessly against the fixture provider."""
import os

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = os.path.join(os.path.dirname(os.path.dirname(__file__)), "streamlit_app.py")


def run(address, **inputs):
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at.selectbox[0].set_value(address)
    for label, value in inputs.items():
        next(w for w in at.checkbox if w.label == label).set_value(value)
    at.button[0].click().run()
    assert not at.exception, at.exception
    return at


def test_precise_address_shows_results_and_both_images(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'ui.db'}")
    at = run("Plot 12, N-4 CIDCO, Chhatrapati Sambhajinagar, Maharashtra, India",
             **{"Show PM Surya Ghar subsidy": True})
    labels = [m.label for m in at.metric]
    assert {"System size", "Cost", "Payback (full cost)", "Payback with subsidy"} <= set(labels)
    assert len(at.get("image")) == 2
    assert "kW recommended" in at.subheader[0].value


def test_area_address_explains_missing_image(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'ui.db'}")
    at = run("Garkheda Parisar, Chhatrapati Sambhajinagar, Maharashtra, India")
    assert any("matched only an area" in i.value for i in at.info)
    assert "Payback with subsidy" not in [m.label for m in at.metric]


def test_out_of_city_shows_error(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'ui.db'}")
    at = run("Baker Street, Chhatrapati Sambhajinagar, Maharashtra, India")
    assert at.error and "outside" in at.error[0].value

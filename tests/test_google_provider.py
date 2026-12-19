"""GoogleProvider error handling, with the HTTP layer mocked (no real calls)."""
import pytest
import requests

from app.providers import ProviderError
from app.providers.google import RETRY, TIMEOUT, GoogleProvider


def test_timeout_becomes_clear_provider_error(monkeypatch):
    p = GoogleProvider("fake-key")

    def slow(*a, **k):
        raise requests.ReadTimeout("read timed out")

    monkeypatch.setattr(p.http, "get", slow)
    with pytest.raises(ProviderError, match="didn't respond"):
        p.geocode("anything")
    with pytest.raises(ProviderError, match="didn't respond"):
        p.satellite_image(19.87, 75.34, 20, 400)


def test_retries_and_timeouts_configured():
    assert RETRY.read == 2 and RETRY.connect == 2
    assert TIMEOUT[1] >= 10
    adapter = GoogleProvider("k").http.get_adapter("https://maps.googleapis.com")
    assert adapter.max_retries.total == 2


def test_real_http_is_blocked_in_tests():
    with pytest.raises(AssertionError, match="real external API"):
        GoogleProvider("k").geocode("x")

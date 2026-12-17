"""Weather module tests: HTTP is mocked, so no internet is needed."""
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import weather  # noqa: E402


class FakeResponse:
    def __init__(self, data, status=200):
        self._data, self.status = data, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status}")

    def json(self):
        return self._data


def fake_get(geo, forecast):
    def _get(url, params=None, timeout=None):
        return geo if "geocoding" in url else forecast
    return _get


GEO = FakeResponse({"results": [{"name": "Mumbai", "latitude": 19.07, "longitude": 72.87}]})
FORECAST = FakeResponse({"current": {"temperature_2m": 29.6, "weather_code": 3}})


def test_fetch_weather_success(monkeypatch):
    monkeypatch.setattr(weather.requests, "get", fake_get(GEO, FORECAST))
    report = weather.fetch_weather("mumbai")
    assert (report.city, report.temperature_c, report.code) == ("Mumbai", 29.6, 3)


def test_unknown_city(monkeypatch):
    monkeypatch.setattr(weather.requests, "get", fake_get(FakeResponse({}), FORECAST))
    with pytest.raises(weather.CityNotFound):
        weather.fetch_weather("nowhere")


def test_network_error_becomes_weathererror(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("no internet")
    monkeypatch.setattr(weather.requests, "get", boom)
    with pytest.raises(weather.WeatherError):
        weather.fetch_weather("Delhi")


def test_malformed_response(monkeypatch):
    monkeypatch.setattr(weather.requests, "get", fake_get(GEO, FakeResponse({"oops": 1})))
    with pytest.raises(weather.WeatherError):
        weather.fetch_weather("Delhi")


@pytest.mark.parametrize("code,en", [(0, "clear sky"), (2, "partly cloudy"), (63, "rain"),
                                     (95, "a thunderstorm"), (1234, "unsettled weather")])
def test_describe(code, en):
    assert weather.describe(code, "en") == en


def test_describe_hindi():
    assert weather.describe(0, "hi") == "साफ़ आसमान"
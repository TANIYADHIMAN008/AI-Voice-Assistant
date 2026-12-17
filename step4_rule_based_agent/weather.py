"""
Weather lookup for the voice agent (Open-Meteo: free, no API key).

Two HTTP calls:
  1. geocoding  : city name        -> latitude / longitude
  2. forecast   : latitude/longitude -> current temperature + weather code
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


class WeatherError(RuntimeError):
    """The weather service could not be reached or answered badly."""


class CityNotFound(WeatherError):
    """The geocoder does not know this city."""


@dataclass
class WeatherReport:
    city: str
    temperature_c: float
    code: int  # WMO weather code


# WMO weather-interpretation codes grouped into speakable (English, Hindi) text.
_CODE_GROUPS = [
    ({0}, ("clear sky", "साफ़ आसमान")),
    ({1, 2}, ("partly cloudy", "आंशिक रूप से बादल")),
    ({3}, ("overcast", "घने बादल")),
    ({45, 48}, ("foggy", "कोहरा")),
    ({51, 53, 55, 56, 57}, ("light drizzle", "हल्की बूंदाबांदी")),
    ({61, 63, 65, 66, 67}, ("rain", "बारिश")),
    ({71, 73, 75, 77, 85, 86}, ("snow", "बर्फ़बारी")),
    ({80, 81, 82}, ("rain showers", "बौछारें")),
    ({95, 96, 99}, ("a thunderstorm", "आंधी-तूफ़ान")),
]
_UNKNOWN = ("unsettled weather", "मिला-जुला मौसम")


def describe(code: int, lang: str = "en") -> str:
    """Human-readable description of a WMO weather code."""
    for codes, (en, hi) in _CODE_GROUPS:
        if code in codes:
            return hi if lang == "hi" else en
    return _UNKNOWN[1] if lang == "hi" else _UNKNOWN[0]


def fetch_weather(city: str, timeout: float = 5.0) -> WeatherReport:
    """Current weather for `city`. Raises WeatherError / CityNotFound."""
    try:
        geo = requests.get(GEOCODE_URL, params={"name": city, "count": 1}, timeout=timeout)
        geo.raise_for_status()
        results = geo.json().get("results")
        if not results:
            raise CityNotFound(f"Unknown city: {city}")
        place = results[0]

        forecast = requests.get(
            FORECAST_URL,
            params={"latitude": place["latitude"], "longitude": place["longitude"],
                    "current": "temperature_2m,weather_code"},
            timeout=timeout,
        )
        forecast.raise_for_status()
        current = forecast.json()["current"]
        return WeatherReport(place["name"], current["temperature_2m"], int(current["weather_code"]))
    except requests.RequestException as exc:
        raise WeatherError(f"Weather service unreachable: {exc}") from exc
    except (KeyError, ValueError, TypeError) as exc:
        raise WeatherError(f"Unexpected weather response: {exc}") from exc
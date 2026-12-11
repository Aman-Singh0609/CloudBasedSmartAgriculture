"""Stand-ins for Open-Meteo's two endpoints (geocoding and historical archive)."""

from __future__ import annotations

from datetime import date, timedelta

from tests.conftest import FakeResponse


def climate_daily_payload(years=(2023, 2024, 2025), *, temperature=24.0, humidity=60.0, rain=3.0) -> dict:
    """An archive response: constant values, warmer, more humid and wetter in June-September."""
    days, temperatures, humidities, rains = [], [], [], []
    day = date(years[0], 1, 1)
    while day.year <= years[-1]:
        monsoon = day.month in (6, 7, 8, 9)
        days.append(day.isoformat())
        temperatures.append(temperature + (4.0 if monsoon else 0.0))
        humidities.append(humidity + (20.0 if monsoon else 0.0))
        rains.append(rain * (3 if monsoon else 0.5))
        day += timedelta(days=1)
    return {
        "latitude": 18.52,
        "longitude": 73.86,
        "daily": {
            "time": days,
            "temperature_2m_mean": temperatures,
            "relative_humidity_2m_mean": humidities,
            "precipitation_sum": rains,
        },
    }


def geocode_payload(**overrides) -> dict:
    place = {"name": "Pune", "latitude": 18.51957, "longitude": 73.85535, "admin1": "Maharashtra", "country": "India"}
    place.update(overrides)
    return {"results": [place]}


class ClimateFakeSession:
    """Answers the geocoding call and the archive call separately, recording both."""

    def __init__(self, geocode=None, archive=None):
        self.geocode = geocode if geocode is not None else FakeResponse(200, geocode_payload())
        self.archive = archive if archive is not None else FakeResponse(200, climate_daily_payload())
        self.calls: list[dict] = []

    def get(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        result = self.geocode if "geocoding" in url else self.archive
        if isinstance(result, Exception):
            raise result
        return result

"""Climate averages from Open-Meteo: parsing, averaging, failure handling."""

from datetime import date

import pytest
import requests

from app.services.climate_service import (
    ClimateLocationNotFoundError,
    ClimateNotConfiguredError,
    ClimateProviderError,
    ClimateService,
    ClimateTimeoutError,
    ClimateUnavailableError,
    period_label,
    window_months,
)
from tests.climate_fakes import ClimateFakeSession, climate_daily_payload, geocode_payload
from tests.conftest import FakeResponse

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
TODAY = date(2026, 11, 16)


def make(session=None, **kwargs):
    session = session or ClimateFakeSession()
    service = ClimateService(enabled=True, geocode_url=GEOCODE_URL, archive_url=ARCHIVE_URL, session=session, **kwargs)
    return service, session


def test_window_months_wrap_around_the_year():
    assert window_months(None) == tuple(range(1, 13))
    assert window_months(6) == (6, 7, 8, 9)
    assert window_months(11) == (11, 12, 1, 2)
    assert period_label(11) == "November to February"
    assert period_label(None) == "Whole year"


def test_whole_year_averages():
    service, session = make()
    normals = service.get_normals("Pune", today=TODAY)
    assert normals.location == "Pune, Maharashtra, India"
    assert normals.years == "2023–2025"
    assert normals.period == "Whole year"
    # 122 monsoon days at 28 C, the rest at 24 C
    assert normals.temperature == pytest.approx(24 + 4 * 122 / 365.33, abs=0.1)
    assert normals.humidity == pytest.approx(60 + 20 * 122 / 365.33, abs=0.1)
    assert normals.provider == "open-meteo"
    assert len(session.calls) == 2


def test_rainfall_is_the_average_month_not_a_season_total():
    service, _ = make()
    normals = service.get_normals("Pune", start_month=6, today=TODAY)
    # 122 days x 9 mm + 243 days x 1.5 mm = about 1463 mm a year
    assert normals.annual_rainfall == pytest.approx(1463, abs=6)
    assert normals.rainfall == pytest.approx(normals.annual_rainfall / 12, abs=0.1)
    # ...and is the same whichever growing window is chosen
    assert service.get_normals("Pune", start_month=11, today=TODAY).rainfall == normals.rainfall


def test_growing_window_changes_temperature_and_humidity():
    service, _ = make()
    monsoon = service.get_normals("Pune", start_month=6, today=TODAY)
    winter = service.get_normals("Pune", start_month=11, today=TODAY)
    assert (monsoon.temperature, monsoon.humidity) == (28.0, 80.0)
    assert (winter.temperature, winter.humidity) == (24.0, 60.0)
    assert monsoon.period == "June to September"


def test_requests_complete_past_years_and_coarse_coordinates():
    service, session = make()
    service.get_normals("Pune", today=TODAY)
    geocode, archive = session.calls
    assert geocode["url"] == GEOCODE_URL and geocode["params"]["name"] == "Pune"
    assert archive["url"] == ARCHIVE_URL
    assert archive["params"]["start_date"] == "2023-01-01" and archive["params"]["end_date"] == "2025-12-31"
    assert archive["params"]["latitude"] == 18.52 and archive["params"]["longitude"] == 73.86
    for call in session.calls:
        assert call["allow_redirects"] is False
        assert call["timeout"] == (3.05, 12.0)


def test_results_are_cached_per_place_and_window():
    service, session = make()
    service.get_normals("Pune", today=TODAY)
    service.get_normals("pune", today=TODAY)
    assert len(session.calls) == 2
    service.get_normals("Pune", start_month=6, today=TODAY)
    assert len(session.calls) == 4


def test_cache_expires():
    service, session = make(cache_ttl_seconds=-1)
    service.get_normals("Pune", today=TODAY)
    service.get_normals("Pune", today=TODAY)
    assert len(session.calls) == 4


def test_disabled_service_makes_no_request():
    session = ClimateFakeSession()
    service = ClimateService(enabled=False, geocode_url=GEOCODE_URL, archive_url=ARCHIVE_URL, session=session)
    assert not service.is_configured
    with pytest.raises(ClimateNotConfiguredError):
        service.get_normals("Pune")
    assert session.calls == []


def test_unknown_place():
    service, session = make(ClimateFakeSession(geocode=FakeResponse(200, {"generationtime_ms": 0.1})))
    with pytest.raises(ClimateLocationNotFoundError):
        service.get_normals("Zzzzqq")
    assert len(session.calls) == 1  # the archive is never asked


@pytest.mark.parametrize(
    "result,expected",
    [
        (requests.Timeout("https://host/?name=Secretville"), ClimateTimeoutError),
        (requests.ConnectionError("https://host/?name=Secretville"), ClimateUnavailableError),
        (FakeResponse(429, {}), ClimateUnavailableError),
        (FakeResponse(500, {}), ClimateProviderError),
        (FakeResponse(302, {}), ClimateProviderError),
        (FakeResponse(200, text="<html>not json</html>"), ClimateProviderError),
        (FakeResponse(200, text="[1, 2]"), ClimateProviderError),
        (FakeResponse(200, text="[" * 5000 + "]" * 5000), ClimateProviderError),
        (FakeResponse(200, text='{"pad": "' + "x" * 600_000 + '"}'), ClimateProviderError),
    ],
)
def test_failures_at_either_step_map_to_safe_errors(result, expected, caplog):
    for step in ("geocode", "archive"):
        service, _ = make(ClimateFakeSession(**{step: result}))
        with pytest.raises(expected) as raised:
            service.get_normals("Secretville")
        assert "Secretville" not in raised.value.message
    assert "Secretville" not in caplog.text  # the typed place name never reaches the log


@pytest.mark.parametrize(
    "place",
    [
        {"name": "X"},  # no coordinates
        {"name": "X", "latitude": 95, "longitude": 10},
        {"name": "X", "latitude": "18.5", "longitude": 73.8},
        {"name": "X", "latitude": True, "longitude": 73.8},
    ],
)
def test_implausible_coordinates_are_rejected(place):
    service, session = make(ClimateFakeSession(geocode=FakeResponse(200, {"results": [place]})))
    with pytest.raises(ClimateProviderError):
        service.get_normals("X")
    assert len(session.calls) == 1


def test_hostile_place_names_from_the_provider_are_bounded():
    place = geocode_payload(name="P" * 500, admin1=None, country=12345)
    service, _ = make(ClimateFakeSession(geocode=FakeResponse(200, place)))
    assert len(service.get_normals("Pune", today=TODAY).location) <= 100


def _drop_rain(daily):
    daily.pop("precipitation_sum")


def _shorten_one(daily):
    daily["temperature_2m_mean"] = daily["temperature_2m_mean"][:-5]


def _no_temperatures(daily):
    daily["temperature_2m_mean"] = [None] * len(daily["time"])


def _absurd_humidity(daily):
    daily["relative_humidity_2m_mean"] = [250] * len(daily["time"])


def _text_rain(daily):
    daily["precipitation_sum"] = ["wet"] * len(daily["time"])


def _garbage_dates(daily):
    daily["time"] = ["garbage"] * len(daily["time"])


def _forty_days_only(daily):
    for key in list(daily):
        daily[key] = daily[key][:40]


@pytest.mark.parametrize(
    "mutate",
    [_drop_rain, _shorten_one, _no_temperatures, _absurd_humidity, _text_rain, _garbage_dates, _forty_days_only],
)
def test_malformed_or_sparse_series_are_rejected(mutate):
    payload = climate_daily_payload()
    mutate(payload["daily"])
    service, _ = make(ClimateFakeSession(archive=FakeResponse(200, payload)))
    with pytest.raises(ClimateProviderError):
        service.get_normals("Pune", today=TODAY)


def test_a_few_missing_days_are_tolerated():
    payload = climate_daily_payload()
    for key in ("temperature_2m_mean", "relative_humidity_2m_mean", "precipitation_sum"):
        payload["daily"][key][10:40] = [None] * 30
    service, _ = make(ClimateFakeSession(archive=FakeResponse(200, payload)))
    normals = service.get_normals("Pune", today=TODAY)
    assert normals.annual_rainfall == pytest.approx(1463, abs=45)  # gaps are not counted as dry days

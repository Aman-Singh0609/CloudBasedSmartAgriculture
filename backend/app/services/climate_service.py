"""Typical climate for a place, from Open-Meteo's free historical weather API.

Why this exists
---------------
The model wants *typical* conditions for where a crop will grow. The weather
at the moment someone opens the page (a cold night, a wet afternoon) is the
wrong input for a decision that plays out over months. This service turns a
town name into averages over several complete years:

* temperature and relative humidity, averaged over the whole year or over a
  four-month growing window the user picks;
* rainfall as the **average monthly rainfall** (annual total / 12), which is
  the scale the model's training data uses (see ``docs/MODEL_CARD.md``).

How it talks to the provider
----------------------------
``browser -> this backend -> Open-Meteo``. No API key is needed. Only the town
name the user typed is sent: no account, session or device detail. The two
hosts are fixed in configuration, redirects are refused and response size is
capped, so the lookup cannot be steered at another server.

Data: Open-Meteo.com (CC BY 4.0), free for non-commercial use.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime

import requests

from app.errors import ExternalServiceError, NotFoundError, ServiceUnavailableError

logger = logging.getLogger(__name__)

PROVIDER_NAME = "open-meteo"
YEARS_AVERAGED = 3
GROWING_WINDOW_MONTHS = 4
MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip

_MAX_CACHE_ENTRIES = 256
_MAX_RESPONSE_BYTES = 512 * 1024
_TEMPERATURE_BOUNDS = (-90.0, 60.0)
_HUMIDITY_BOUNDS = (0.0, 100.0)
_DAILY_RAIN_BOUNDS = (0.0, 2000.0)
_MIN_COVERAGE = 0.8  # share of expected days that must carry a usable value


class ClimateNotConfiguredError(ServiceUnavailableError):
    code = "CLIMATE_NOT_CONFIGURED"
    default_message = "Climate lookup is switched off on this server. Please enter the climate values yourself."


class ClimateUnavailableError(ServiceUnavailableError):
    code = "CLIMATE_UNAVAILABLE"
    default_message = "The climate service is not available right now. Please enter the climate values yourself."


class ClimateTimeoutError(ExternalServiceError):
    status_code = 504
    code = "CLIMATE_TIMEOUT"
    default_message = "The climate service took too long to respond. Try again, or enter the values yourself."


class ClimateProviderError(ExternalServiceError):
    status_code = 502
    code = "CLIMATE_PROVIDER_ERROR"
    default_message = "The climate service returned an unexpected response. Please enter the values yourself."


class ClimateLocationNotFoundError(NotFoundError):
    code = "CLIMATE_LOCATION_NOT_FOUND"
    default_message = "We could not find that place. Check the spelling or try a nearby larger town."


@dataclass(frozen=True)
class ClimateNormals:
    location: str
    latitude: float
    longitude: float
    temperature: float  # deg C, mean over the period
    humidity: float  # %, mean over the period
    rainfall: float  # mm, average month (annual total / 12)
    annual_rainfall: float  # mm per year
    period: str  # "June to September" or "Whole year"
    years: str  # "2023-2025"
    start_month: int | None
    provider: str = PROVIDER_NAME


def _number_in(value: object, bounds: tuple[float, float]) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if math.isnan(number) or not (bounds[0] <= number <= bounds[1]):
        return None
    return number


def window_months(start_month: int | None) -> tuple[int, ...]:
    """Calendar months (1-12) of the growing window; all twelve when no start is given."""
    if start_month is None:
        return tuple(range(1, 13))
    return tuple((start_month - 1 + offset) % 12 + 1 for offset in range(GROWING_WINDOW_MONTHS))


def period_label(start_month: int | None) -> str:
    if start_month is None:
        return "Whole year"
    months = window_months(start_month)
    return f"{MONTH_NAMES[months[0] - 1]} to {MONTH_NAMES[months[-1] - 1]}"


class ClimateService:
    def __init__(
        self,
        *,
        enabled: bool,
        geocode_url: str,
        archive_url: str,
        connect_timeout: float = 3.05,
        read_timeout: float = 12.0,
        cache_ttl_seconds: int = 24 * 60 * 60,
        session: requests.Session | None = None,
    ) -> None:
        self._enabled = enabled
        self._geocode_url = geocode_url
        self._archive_url = archive_url
        self._timeout = (connect_timeout, read_timeout)
        self._cache_ttl = cache_ttl_seconds
        self._session = session or requests.Session()
        self._cache: dict[tuple, tuple[float, ClimateNormals]] = {}
        self._cache_lock = threading.Lock()

    @property
    def is_configured(self) -> bool:
        return self._enabled

    def get_normals(self, city: str, start_month: int | None = None, *, today: date | None = None) -> ClimateNormals:
        """Typical climate for ``city`` (already validated by the caller)."""
        if not self._enabled:
            raise ClimateNotConfiguredError()

        cache_key = (city.casefold(), start_month)
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        location, latitude, longitude = self._geocode(city)
        last_year = (today or datetime.now(UTC).date()).year - 1
        first_year = last_year - YEARS_AVERAGED + 1
        daily = self._fetch_daily(latitude, longitude, first_year, last_year)
        normals = self._summarise(daily, location, latitude, longitude, start_month, first_year, last_year)
        self._cache_put(cache_key, normals)
        return normals

    # ----------------------------------------------------------------- HTTP
    def _get_json(self, url: str, params: dict, step: str) -> dict:
        try:
            # ``params`` is URL-encoded by requests, so a place name cannot
            # smuggle in extra query parameters.
            response = self._session.get(
                url,
                params=params,
                timeout=self._timeout,
                allow_redirects=False,
                headers={"Accept": "application/json"},
            )
        except requests.Timeout as exc:
            self._log_failure(f"{step}_timeout", exc)
            raise ClimateTimeoutError() from None
        except requests.RequestException as exc:
            self._log_failure(f"{step}_network_error", exc)
            raise ClimateUnavailableError() from None

        status = response.status_code
        if status == 429:
            self._log_failure(f"{step}_rate_limited", status=status)
            raise ClimateUnavailableError(
                "The climate service is busy right now. Try again in a minute, or enter the values yourself."
            )
        if status != 200:
            self._log_failure(f"{step}_http_error", status=status)
            raise ClimateProviderError()
        if len(response.content) > _MAX_RESPONSE_BYTES:
            self._log_failure(f"{step}_oversized_response", status=status)
            raise ClimateProviderError()
        try:
            payload = response.json()
        except (ValueError, RecursionError):
            self._log_failure(f"{step}_invalid_json", status=status)
            raise ClimateProviderError() from None
        if not isinstance(payload, dict):
            self._log_failure(f"{step}_unexpected_shape", status=status)
            raise ClimateProviderError()
        return payload

    def _geocode(self, city: str) -> tuple[str, float, float]:
        payload = self._get_json(
            self._geocode_url, {"name": city, "count": 1, "language": "en", "format": "json"}, "geocode"
        )
        results = payload.get("results")
        if not isinstance(results, list) or not results:
            raise ClimateLocationNotFoundError()
        place = results[0]
        if not isinstance(place, dict):
            self._log_failure("geocode_unexpected_shape")
            raise ClimateProviderError()
        latitude = _number_in(place.get("latitude"), (-90.0, 90.0))
        longitude = _number_in(place.get("longitude"), (-180.0, 180.0))
        if latitude is None or longitude is None:
            self._log_failure("geocode_missing_coordinates")
            raise ClimateProviderError()

        parts = []
        for key in ("name", "admin1", "country"):
            value = place.get(key)
            if isinstance(value, str) and value.strip() and value.strip() not in parts:
                parts.append(value.strip()[:60])
        location = ", ".join(parts) if parts else city
        return location[:100], latitude, longitude

    def _fetch_daily(self, latitude: float, longitude: float, first_year: int, last_year: int) -> dict:
        payload = self._get_json(
            self._archive_url,
            {
                # Two decimals is about a kilometre: plenty for climate, and it
                # avoids sending a more precise position than is needed.
                "latitude": round(latitude, 2),
                "longitude": round(longitude, 2),
                "start_date": f"{first_year}-01-01",
                "end_date": f"{last_year}-12-31",
                "daily": "temperature_2m_mean,relative_humidity_2m_mean,precipitation_sum",
                "timezone": "GMT",
            },
            "archive",
        )
        daily = payload.get("daily")
        if not isinstance(daily, dict):
            self._log_failure("archive_missing_daily_block")
            raise ClimateProviderError()
        return daily

    # ------------------------------------------------------------ summarise
    def _summarise(
        self,
        daily: dict,
        location: str,
        latitude: float,
        longitude: float,
        start_month: int | None,
        first_year: int,
        last_year: int,
    ) -> ClimateNormals:
        days = daily.get("time")
        temperatures = daily.get("temperature_2m_mean")
        humidities = daily.get("relative_humidity_2m_mean")
        rain = daily.get("precipitation_sum")
        series = (days, temperatures, humidities, rain)
        if not all(isinstance(item, list) for item in series) or len({len(item) for item in series}) != 1:
            self._log_failure("archive_malformed_series")
            raise ClimateProviderError()

        months = set(window_months(start_month))
        window_temperatures: list[float] = []
        window_humidities: list[float] = []
        rain_values: list[float] = []
        window_days = 0
        for day, temperature, humidity, rainfall in zip(days, temperatures, humidities, rain, strict=False):
            month = self._month_of(day)
            if month is None:
                continue
            value = _number_in(rainfall, _DAILY_RAIN_BOUNDS)
            if value is not None:
                rain_values.append(value)
            if month in months:
                window_days += 1
                value = _number_in(temperature, _TEMPERATURE_BOUNDS)
                if value is not None:
                    window_temperatures.append(value)
                value = _number_in(humidity, _HUMIDITY_BOUNDS)
                if value is not None:
                    window_humidities.append(value)

        years = last_year - first_year + 1
        enough_window = (
            window_days >= 28 * len(months)
            and min(len(window_temperatures), len(window_humidities)) >= _MIN_COVERAGE * window_days
        )
        enough_rain = len(rain_values) >= _MIN_COVERAGE * 365 * years
        if not enough_window or not enough_rain:
            self._log_failure("archive_too_few_values")
            raise ClimateProviderError(
                "The climate service has too little data for that place. Please enter the values yourself."
            )

        # Missing days are filled in at the average rate so a gap does not
        # make the place look drier than it is.
        annual_rainfall = sum(rain_values) / len(rain_values) * 365.25
        return ClimateNormals(
            location=location,
            latitude=round(latitude, 2),
            longitude=round(longitude, 2),
            temperature=round(sum(window_temperatures) / len(window_temperatures), 1),
            humidity=round(sum(window_humidities) / len(window_humidities), 1),
            rainfall=round(annual_rainfall / 12, 1),
            annual_rainfall=round(annual_rainfall),
            period=period_label(start_month),
            years=f"{first_year}–{last_year}",
            start_month=start_month,
        )

    @staticmethod
    def _month_of(day: object) -> int | None:
        if not isinstance(day, str) or len(day) != 10 or day[4] != "-" or day[7] != "-":
            return None
        month = day[5:7]
        return int(month) if month.isdigit() and 1 <= int(month) <= 12 else None

    # ---------------------------------------------------------------- cache
    def _cache_get(self, key: tuple) -> ClimateNormals | None:
        with self._cache_lock:
            entry = self._cache.get(key)
            if entry is None:
                return None
            stored_at, normals = entry
            if time.monotonic() - stored_at > self._cache_ttl:
                del self._cache[key]
                return None
            return normals

    def _cache_put(self, key: tuple, normals: ClimateNormals) -> None:
        with self._cache_lock:
            if len(self._cache) >= _MAX_CACHE_ENTRIES:
                oldest = min(self._cache, key=lambda k: self._cache[k][0])
                del self._cache[oldest]
            self._cache[key] = (time.monotonic(), normals)

    @staticmethod
    def _log_failure(reason: str, exc: Exception | None = None, *, status: int | None = None) -> None:
        # The exception text contains the request URL (and so the place name
        # the user typed); only its class name is logged.
        logger.warning(
            "climate provider failure: %s",
            reason,
            extra={
                "event": "climate_provider_failure",
                "reason": reason,
                "provider_status": status,
                "error_type": type(exc).__name__ if exc is not None else None,
            },
        )

"""Typical-climate lookup for the crop advisor (proxied; the browser never calls the provider)."""

from __future__ import annotations

from datetime import UTC, datetime

from flask import Blueprint, current_app, request, session

from app.errors import AppError, ValidationError
from app.extensions import limiter
from app.models.features import SOURCE_CLIMATE_API
from app.models.schemas import isoformat_utc
from app.utils.responses import success_response
from app.utils.security import SESSION_WEATHER, login_required, rate_limit_user_key
from app.utils.validators import validate_city

bp = Blueprint("climate", __name__)

RAINFALL_NOTE = (
    "Rainfall is the average for one month: the yearly total divided by twelve. That is the scale the "
    "model was trained on."
)


def _start_month(raw: str | None) -> int | None:
    """Optional first month (1-12) of a four-month growing window."""
    if raw is None or raw == "":
        return None
    if raw.isascii() and raw.isdigit() and len(raw) <= 2 and 1 <= int(raw) <= 12:
        return int(raw)
    message = "start_month must be a whole number from 1 (January) to 12 (December)."
    raise ValidationError(message, details={"start_month": message})


@bp.get("/api/climate")
@login_required
@limiter.limit("20 per minute;200 per day", key_func=rate_limit_user_key)
def climate_normals():
    """Multi-year averages of temperature, humidity and rainfall for a place.

    Query: ``city`` (required), ``start_month`` (optional, 1-12). Requires
    login so anonymous traffic cannot use this server as a free proxy to the
    provider.
    """
    city = validate_city(request.args.get("city"))
    start_month = _start_month(request.args.get("start_month"))
    services = current_app.extensions["services"]

    try:
        normals = services.climate.get_normals(city, start_month)
    except AppError as exc:
        if exc.status_code >= 500:
            services.audit.record("climate.provider_failure", outcome="failure", details={"error_code": exc.code})
        raise

    fetched_at = isoformat_utc(datetime.now(UTC))
    period = f"{normals.period}, {normals.years} average"
    # Kept in the signed session so the server itself can confirm later which
    # submitted readings came from this lookup (see RecommendationService).
    session[SESSION_WEATHER] = {
        "location": normals.location,
        "provider": normals.provider,
        "source": SOURCE_CLIMATE_API,
        "period": period,
        "temperature": normals.temperature,
        "humidity": normals.humidity,
        "rainfall": normals.rainfall,
        "observed_at": fetched_at,
        "fetched_at": fetched_at,
    }

    return success_response(
        {
            "location": normals.location,
            "temperature": normals.temperature,
            "humidity": normals.humidity,
            "rainfall": normals.rainfall,
            "annual_rainfall": normals.annual_rainfall,
            "period": normals.period,
            "years": normals.years,
            "start_month": normals.start_month,
            "provider": normals.provider,
            "source": SOURCE_CLIMATE_API,
            "rainfall_note": RAINFALL_NOTE,
            "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
        },
        "Climate averages fetched successfully",
    )

"""Independent agronomic check against FAO EcoCrop temperature and pH limits.

The machine-learning model learns patterns from a curated table; this check
uses published crop limits instead, so the two can disagree, and when they do
the user is told. Temperature and pH outside a crop's absolute limits make a
recommendation unreliable. Rainfall is compared too (as an annual figure), but
only as advice, because irrigation can make up for low rainfall.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "ecocrop_limits.json"

_CHECKS = (
    ("temperature", "temperature_absolute", "°C", "Temperature"),
    ("ph", "ph_absolute", "", "Soil pH"),
)


@lru_cache(maxsize=1)
def _limits() -> dict:
    with DATA_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)["crops"]


def check(crop_key: str, inputs: dict) -> list[dict]:
    """Return the readings that fall outside the crop's absolute limits (empty if none)."""
    limits = _limits().get(crop_key)
    if limits is None:
        return []
    violations = []
    for field, limit_key, unit, label in _CHECKS:
        value = inputs.get(field)
        low, high = limits[limit_key]
        if isinstance(value, (int, float)) and not isinstance(value, bool) and not low <= value <= high:
            violations.append(
                {
                    "field": field,
                    "label": label,
                    "value": float(value),
                    "limit_low": low,
                    "limit_high": high,
                    "unit": unit,
                    "direction": "below" if value < low else "above",
                }
            )
    return violations


def rainfall_advice(crop_key: str, inputs: dict) -> dict | None:
    """Compare rainfall with the crop's rain-fed limits; None when it is within them.

    The model's rainfall input is an average month, so it is multiplied by 12
    before being compared with EcoCrop's annual limits. Unlike temperature or
    pH, too little rain does not rule a crop out - irrigation can make up the
    difference - so this is advice, not a reliability warning.
    """
    limits = _limits().get(crop_key)
    monthly = inputs.get("rainfall")
    if limits is None or isinstance(monthly, bool) or not isinstance(monthly, (int, float)):
        return None
    low, high = limits["rainfall_annual_absolute"]
    annual = float(monthly) * 12
    if low <= annual <= high:
        return None
    return {
        "monthly": float(monthly),
        "annual": round(annual),
        "limit_low": low,
        "limit_high": high,
        "direction": "below" if annual < low else "above",
    }

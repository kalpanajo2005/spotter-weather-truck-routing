"""Geocoding and location autocomplete service (Photon primary + Nominatim fallback)."""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from typing import Any

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

_COORD_RE = re.compile(
    r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$"
)
_NOMINATIM_LOCK = threading.Lock()
_LAST_NOMINATIM_TS = 0.0

SESSION = requests.Session()


def _headers() -> dict[str, str]:
    return {"User-Agent": settings.HTTP_USER_AGENT, "Accept": "application/json"}


def _normalize_zero(val: float) -> float:
    return 0.0 if val == 0.0 else val


def parse_coordinates(query: str) -> tuple[float, float] | None:
    """Parse 'lat, lon' string if valid geographic coordinates."""
    match = _COORD_RE.match(query or "")
    if not match:
        return None
    lat = float(match.group(1))
    lon = float(match.group(2))
    if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
        return _normalize_zero(lat), _normalize_zero(lon)
    return None


def _format_photon_label(props: dict[str, Any]) -> str:
    parts: list[str] = []
    name = props.get("name")
    street = props.get("street")
    housenumber = props.get("housenumber")
    city = props.get("city") or props.get("town") or props.get("village") or props.get("county")
    state = props.get("state")
    country = props.get("country")

    if housenumber and street:
        parts.append(f"{housenumber} {street}")
    elif name:
        parts.append(name)
    elif street:
        parts.append(street)

    for field in (city, state, country):
        if field and field not in parts:
            parts.append(field)

    return ", ".join(parts) if parts else "Unknown Location"


def _search_photon(query: str, limit: int = 6) -> list[dict[str, Any]]:
    resp = SESSION.get(
        f"{settings.PHOTON_BASE_URL.rstrip('/')}/api/",
        params={
            "q": query,
            "limit": limit,
            "lang": "en",
            # Mild geographic bias toward continental US freight corridors
            "lat": 39.5,
            "lon": -98.35,
        },
        headers=_headers(),
        timeout=6,
    )
    resp.raise_for_status()
    payload = resp.json()
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for feat in payload.get("features", []):
        coords = feat.get("geometry", {}).get("coordinates") or []
        if len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        props = feat.get("properties", {})
        label = _format_photon_label(props)
        key = f"{label.lower()}:{round(lat, 2)}:{round(lon, 2)}"
        if key in seen:
            continue
        seen.add(key)
        results.append(
            {
                "label": label,
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "type": props.get("osm_value") or props.get("type") or "place",
            }
        )
    return results


def _search_nominatim(query: str, limit: int = 5) -> list[dict[str, Any]]:
    global _LAST_NOMINATIM_TS
    with _NOMINATIM_LOCK:
        elapsed = time.monotonic() - _LAST_NOMINATIM_TS
        if elapsed < 1.05:
            time.sleep(1.05 - elapsed)
        resp = SESSION.get(
            f"{settings.NOMINATIM_BASE_URL.rstrip('/')}/search",
            params={
                "q": query,
                "format": "jsonv2",
                "limit": limit,
                "addressdetails": 1,
            },
            headers=_headers(),
            timeout=8,
        )
        _LAST_NOMINATIM_TS = time.monotonic()
    resp.raise_for_status()
    items = resp.json()
    results: list[dict[str, Any]] = []
    for item in items:
        results.append(
            {
                "label": item.get("display_name", query),
                "lat": round(float(item["lat"]), 6),
                "lon": round(float(item["lon"]), 6),
                "type": item.get("type") or "place",
            }
        )
    return results


def _geocode_lookup(query: str, limit: int = 6) -> tuple[list[dict[str, Any]], bool]:
    """Return (results, any_provider_succeeded) so upstream outages can be distinguished from no-match."""
    cleaned = (query or "").strip()[:250]
    if len(cleaned) < 2:
        return [], True

    parsed = parse_coordinates(cleaned)
    if parsed is not None:
        lat, lon = parsed
        return [{"label": f"{lat:.4f}, {lon:.4f}", "lat": lat, "lon": lon, "type": "coordinates"}], True

    q_hash = hashlib.sha256(cleaned.lower().encode("utf-8")).hexdigest()[:16]
    cache_key = f"geocode:v1:{limit}:{q_hash}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached, True

    results: list[dict[str, Any]] = []
    any_ok = False
    try:
        results = _search_photon(cleaned, limit=limit)
        any_ok = True
    except Exception as exc:
        logger.warning("Photon geocode failed for %r: %s", cleaned, exc)

    if not results:
        try:
            results = _search_nominatim(cleaned, limit=min(limit, 5))
            any_ok = True
        except Exception as exc:
            logger.warning("Nominatim geocode failed for %r: %s", cleaned, exc)

    if results:
        cache.set(cache_key, results, timeout=3600)
    return results, any_ok


def geocode_search(query: str, limit: int = 6) -> list[dict[str, Any]]:
    """Search for matching places/addresses, returning normalized lat/lon suggestions."""
    results, _ = _geocode_lookup(query, limit=limit)
    return results


def resolve_location(location_input: dict[str, Any] | str) -> dict[str, Any]:
    """Resolve a structured {label, lat, lon} or raw place string to coordinates."""
    if isinstance(location_input, dict):
        lat = location_input.get("lat")
        lon = location_input.get("lon")
        label = (location_input.get("label") or "").strip()
        if lat is not None and lon is not None:
            lat_f = _normalize_zero(float(lat))
            lon_f = _normalize_zero(float(lon))
            return {
                "label": label or f"{lat_f:.4f}, {lon_f:.4f}",
                "lat": lat_f,
                "lon": lon_f,
            }
        if label:
            matches, any_ok = _geocode_lookup(label, limit=1)
            if matches:
                return matches[0]
            if not any_ok:
                raise requests.RequestException("Geocoding services are temporarily unavailable.")
            raise ValueError(f"Could not geocode location: '{label}'")
        raise ValueError("Location must provide coordinates or a non-empty label.")

    text = str(location_input or "").strip()
    if not text:
        raise ValueError("Location cannot be empty.")
    matches, any_ok = _geocode_lookup(text, limit=1)
    if not matches:
        if not any_ok:
            raise requests.RequestException("Geocoding services are temporarily unavailable.")
        raise ValueError(f"Could not find location matching '{text}'.")
    return matches[0]

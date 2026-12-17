"""Fail-open National Weather Service (api.weather.gov) active alert enrichment for US corridors."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)
SESSION = requests.Session()

NWS_ALERTS_URL = "https://api.weather.gov/alerts/active"


def _is_us_point(lat: float, lon: float) -> bool:
    """Quick bounding check for contiguous US, Alaska, Hawaii, and Puerto Rico (where NWS alerts apply)."""
    in_conus = 24.0 <= lat <= 50.0 and -125.0 <= lon <= -66.0
    in_alaska = 51.0 <= lat <= 72.0 and -170.0 <= lon <= -129.0
    in_hawaii = 18.5 <= lat <= 22.5 and -161.0 <= lon <= -154.5
    in_pr = 17.8 <= lat <= 18.6 and -67.5 <= lon <= -65.2
    return in_conus or in_alaska or in_hawaii or in_pr


def _fetch_point_alerts(lat: float, lon: float) -> list[dict[str, Any]]:
    if not _is_us_point(lat, lon):
        return []

    cache_key = f"nws:v1:{round(lat * 2) / 2:.1f}:{round(lon * 2) / 2:.1f}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        resp = SESSION.get(
            NWS_ALERTS_URL,
            params={"point": f"{lat:.4f},{lon:.4f}"},
            headers={
                "User-Agent": settings.HTTP_USER_AGENT,
                "Accept": "application/geo+json",
            },
            timeout=1.8,
        )
        resp.raise_for_status()
        payload = resp.json()
        parsed: list[dict[str, Any]] = []
        for feat in payload.get("features", []):
            props = feat.get("properties") or {}
            event = props.get("event")
            if not event:
                continue
            parsed.append(
                {
                    "id": str(feat.get("id") or props.get("id") or event),
                    "event": str(event),
                    "severity": str(props.get("severity") or "Unknown"),
                    "urgency": str(props.get("urgency") or "Unknown"),
                    "headline": str(props.get("headline") or event),
                    "area_desc": str(props.get("areaDesc") or ""),
                    "expires_utc": props.get("expires"),
                }
            )
        cache.set(cache_key, parsed, timeout=600)
        return parsed
    except Exception as exc:
        logger.debug("NWS alert fetch skipped/failed for (%.3f, %.3f): %s", lat, lon, exc)
        return []


def fetch_corridor_nws_alerts(
    coords: list[list[float]],
    max_samples: int = 4,
    extra_coords: list[list[list[float]]] | None = None,
) -> list[dict[str, Any]]:
    """Fetch active NWS alerts along representative points across candidate US routes (fail-open)."""
    if not coords:
        return []

    if len(coords) <= max_samples:
        sample_pts = [(pt[1], pt[0]) for pt in coords]
    else:
        indices = [
            int(round(i * (len(coords) - 1) / (max_samples - 1)))
            for i in range(max_samples)
        ]
        sample_pts = [(coords[idx][1], coords[idx][0]) for idx in indices]

    if extra_coords:
        for alt_coords in extra_coords[:2]:
            if alt_coords:
                mid = alt_coords[len(alt_coords) // 2]
                sample_pts.append((mid[1], mid[0]))

    us_pts = [(lat, lon) for lat, lon in sample_pts if _is_us_point(lat, lon)]
    if not us_pts:
        return []

    deduped: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(5, len(us_pts))) as pool:
        futures = [pool.submit(_fetch_point_alerts, lat, lon) for lat, lon in us_pts]
        for fut in as_completed(futures):
            for alert in fut.result():
                key = f"{alert['event']}::{alert['headline'][:80]}"
                if key not in deduped:
                    deduped[key] = alert

    severity_rank = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3, "Unknown": 4}
    alerts = list(deduped.values())
    alerts.sort(key=lambda a: severity_rank.get(a["severity"], 4))
    return alerts[:6]

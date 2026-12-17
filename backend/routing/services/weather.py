"""Batched, UTC-aligned Open-Meteo weather client with snowfall cm->in guard and ETA interpolation."""

from __future__ import annotations

import logging
import math
import time
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)
SESSION = requests.Session()

CM_TO_INCH = 1.0 / 2.54
HEATMAP_HOURS = 49  # T+0h through T+48h inclusive


def _parse_utc_hour(iso_str: str) -> datetime:
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fetch_open_meteo_chunk(
    coords: list[tuple[float, float]],
    past_days: int,
    forecast_days: int,
) -> list[dict[str, Any]]:
    lats = ",".join(f"{lat:.3f}" for lat, _ in coords)
    lons = ",".join(f"{lon:.3f}" for _, lon in coords)

    resp: requests.Response | None = None
    backoffs = (0.6, 1.4)
    for attempt in range(3):
        try:
            resp = SESSION.get(
                settings.OPEN_METEO_BASE_URL,
                params={
                    "latitude": lats,
                    "longitude": lons,
                    "hourly": "wind_speed_10m,wind_gusts_10m,rain,snowfall,precipitation,temperature_2m,weather_code",
                    "wind_speed_unit": "mph",
                    "precipitation_unit": "inch",
                    "temperature_unit": "fahrenheit",
                    "timezone": "UTC",
                    "past_days": past_days,
                    "forecast_days": forecast_days,
                },
                headers={"User-Agent": settings.HTTP_USER_AGENT},
                timeout=16,
            )
            if resp.status_code in (429, 502, 503) and attempt < 2:
                time.sleep(backoffs[attempt])
                continue
            resp.raise_for_status()
            break
        except (requests.Timeout, requests.ConnectionError):
            if attempt < 2:
                time.sleep(backoffs[attempt])
                continue
            raise
    assert resp is not None
    payload = resp.json()
    if isinstance(payload, dict):
        if payload.get("error"):
            raise ValueError(f"Open-Meteo error: {payload.get('reason', 'Unknown error')}")
        return [payload]
    if isinstance(payload, list):
        return payload
    raise ValueError("Unexpected Open-Meteo response shape.")


def _normalize_series(item: dict[str, Any]) -> dict[str, Any]:
    """Normalize hourly weather arrays, pad/truncate to `times` length, and convert snowfall cm -> in."""
    hourly = item.get("hourly") or {}
    units = item.get("hourly_units") or {}
    times = [_parse_utc_hour(t) for t in hourly.get("time", [])]
    n_times = len(times)

    snow_unit = (units.get("snowfall") or "cm").lower()
    snow_factor = CM_TO_INCH if snow_unit == "cm" else 1.0

    def clean_float(key: str, factor: float = 1.0, min_zero: bool = True, default: float = 0.0) -> list[float]:
        raw = hourly.get(key) or []
        out: list[float] = []
        for idx in range(n_times):
            v = raw[idx] if idx < len(raw) else None
            if v is None:
                out.append(default)
            else:
                val = round(float(v) * factor, 3)
                out.append(max(0.0, val) if min_zero else val)
        return out

    def clean_int(key: str) -> list[int]:
        raw = hourly.get(key) or []
        out: list[int] = []
        for idx in range(n_times):
            v = raw[idx] if idx < len(raw) else None
            out.append(int(v) if v is not None else 0)
        return out

    return {
        "times": times,
        "wind_mph": clean_float("wind_speed_10m"),
        "gust_mph": clean_float("wind_gusts_10m"),
        "rain_in_hr": clean_float("rain"),
        "snow_in_hr": clean_float("snowfall", snow_factor),
        "precip_in_hr": clean_float("precipitation"),
        "temp_f": clean_float("temperature_2m", min_zero=False, default=50.0),
        "weather_code": clean_int("weather_code"),
    }


def fetch_weather_for_points(
    points: list[tuple[float, float]],
    min_utc: datetime,
    max_utc: datetime,
) -> dict[tuple[float, float], dict[str, Any]]:
    """
    Fetch UTC hourly forecasts for arbitrary coordinates using caching and batched chunking.
    Coordinates are cached at 0.1-degree (~6.9 mi) spatial buckets for 15 minutes.
    """
    now_utc = datetime.now(timezone.utc)
    past_days = 1 if (min_utc <= now_utc + timedelta(minutes=15) or min_utc.date() < now_utc.date()) else 0
    days_ahead = max(3, min(16, int(((max_utc - now_utc).total_seconds() // 86400) + 2)))
    time_bucket = now_utc.strftime("%Y%m%d%H")

    results: dict[tuple[float, float], dict[str, Any]] = {}
    missing_buckets: dict[tuple[float, float], list[tuple[float, float]]] = {}

    for lat, lon in points:
        # 0.15 deg (~10.4 mi) matches regional NWP grid scale and prevents burst limits on 10 mi routes
        b_lat = round(round(lat / 0.15) * 0.15, 2)
        b_lon = round(round(lon / 0.15) * 0.15, 2)
        b_key = (0.0 if b_lat == 0.0 else b_lat, 0.0 if b_lon == 0.0 else b_lon)
        cache_key = f"om:v3:{time_bucket}:{past_days}:{days_ahead}:{b_key[0]}:{b_key[1]}"
        cached = cache.get(cache_key)
        if cached is not None:
            results[(lat, lon)] = cached
        else:
            missing_buckets.setdefault(b_key, []).append((lat, lon))

    unique_missing = list(missing_buckets.keys())
    if unique_missing:
        chunk_size = 80
        chunks = [
            unique_missing[i : i + chunk_size]
            for i in range(0, len(unique_missing), chunk_size)
        ]

        fetched_by_bucket: dict[tuple[float, float], dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=min(4, len(chunks))) as pool:
            future_map = {
                pool.submit(_fetch_open_meteo_chunk, chunk, past_days, days_ahead): chunk
                for chunk in chunks
            }
            for fut in as_completed(future_map):
                chunk = future_map[fut]
                items = fut.result()
                if len(items) != len(chunk):
                    raise ValueError(
                        f"Open-Meteo returned {len(items)} items for {len(chunk)} coordinates."
                    )
                for coord, item in zip(chunk, items):
                    norm = _normalize_series(item)
                    fetched_by_bucket[coord] = norm
                    cache_key = (
                        f"om:v3:{time_bucket}:{past_days}:{days_ahead}:{coord[0]}:{coord[1]}"
                    )
                    cache.set(cache_key, norm, timeout=900)

        for b_key, orig_points in missing_buckets.items():
            norm = fetched_by_bucket[b_key]
            for pt in orig_points:
                results[pt] = norm

    return results


def interpolate_weather_at_time(series: dict[str, Any], target_utc: datetime) -> dict[str, Any]:
    """Linearly interpolate hourly forecast variables at an exact UTC timestamp."""
    times: list[datetime] = series["times"]
    if not times:
        return {
            "wind_mph": 0.0,
            "gust_mph": 0.0,
            "rain_in_hr": 0.0,
            "snow_in_hr": 0.0,
            "temp_f": 50.0,
            "weather_code": 0,
        }

    if target_utc <= times[0]:
        idx0, idx1, frac = 0, 0, 0.0
    elif target_utc >= times[-1]:
        last = len(times) - 1
        idx0, idx1, frac = last, last, 0.0
    else:
        pos = bisect_right(times, target_utc)
        idx0 = max(0, min(len(times) - 2, pos - 1))
        idx1 = idx0 + 1
        span_sec = max(1.0, (times[idx1] - times[idx0]).total_seconds())
        frac = max(0.0, min(1.0, (target_utc - times[idx0]).total_seconds() / span_sec))

    def lerp(key: str, digits: int = 2) -> float:
        arr = series[key]
        v0 = float(arr[idx0])
        v1 = float(arr[idx1])
        return round(v0 + (v1 - v0) * frac, digits)

    code_idx = idx1 if frac >= 0.5 else idx0
    return {
        "wind_mph": lerp("wind_mph", 1),
        "gust_mph": lerp("gust_mph", 1),
        "rain_in_hr": lerp("rain_in_hr", 2),
        "snow_in_hr": lerp("snow_in_hr", 2),
        "temp_f": lerp("temp_f", 1),
        "weather_code": int(series["weather_code"][code_idx]),
    }


def build_corridor_hourly_matrix(
    corridor_points: list[tuple[float, float]],
    weather_map: dict[tuple[float, float], dict[str, Any]],
    departure_utc: datetime,
) -> dict[str, Any]:
    """
    Build a compact 49-hour (T+0h..T+48h) matrix anchored at departure_utc
    so the frontend can scrub the 0-48h slider at 60fps with zero API calls.
    """
    timestamps = [
        (departure_utc + timedelta(hours=h)).isoformat() for h in range(HEATMAP_HOURS)
    ]
    serialized_points: list[dict[str, Any]] = []

    for lat, lon in corridor_points:
        series = weather_map[(lat, lon)]
        wind: list[float] = []
        rain: list[float] = []
        snow: list[float] = []
        temp: list[float] = []

        for h in range(HEATMAP_HOURS):
            sample = interpolate_weather_at_time(series, departure_utc + timedelta(hours=h))
            wind.append(sample["wind_mph"])
            rain.append(sample["rain_in_hr"])
            snow.append(sample["snow_in_hr"])
            temp.append(sample["temp_f"])

        serialized_points.append(
            {
                "lat": lat,
                "lon": lon,
                "wind": wind,
                "rain": rain,
                "snow": snow,
                "temp": temp,
            }
        )

    return {
        "hours": HEATMAP_HOURS,
        "timestamps_utc": timestamps,
        "points": serialized_points,
    }


def build_demo_storm_weather_map(
    points: list[tuple[float, float]],
    departure_utc: datetime,
    max_utc: datetime,
    corridor_bbox: dict[str, float],
) -> dict[tuple[float, float], dict[str, Any]]:
    """
    Generate a deterministic moving Plains/Mountain storm front across the trip corridor
    so recruiters and demos can verify load-weight escalations, route tie-breakers,
    and departure-window storm avoidance even on calm weather days.
    """
    total_hours = max(
        HEATMAP_HOURS + 28,
        int(math.ceil((max_utc - departure_utc).total_seconds() / 3600.0)) + 4,
    )
    base_hour = departure_utc.replace(minute=0, second=0, microsecond=0)
    times = [base_hour + timedelta(hours=h) for h in range(total_hours)]

    min_lat = corridor_bbox["min_lat"]
    max_lat = corridor_bbox["max_lat"]
    min_lon = corridor_bbox["min_lon"]
    max_lon = corridor_bbox["max_lon"]
    lat_span = max(1.0, max_lat - min_lat)
    lon_span = max(1.5, max_lon - min_lon)

    # Storm starts near ~38% across the corridor (slightly south of midline) and sweeps east
    storm_lat_center = min_lat + lat_span * 0.44
    start_lon = min_lon + lon_span * 0.36
    lon_speed_per_hr = (lon_span * 0.65) / 14.0

    lat_radius = max(0.9, lat_span * 0.24)
    lon_radius = max(1.3, lon_span * 0.14)

    out: dict[tuple[float, float], dict[str, Any]] = {}
    for lat, lon in set(points):
        wind_arr: list[float] = []
        gust_arr: list[float] = []
        rain_arr: list[float] = []
        snow_arr: list[float] = []
        precip_arr: list[float] = []
        temp_arr: list[float] = []
        code_arr: list[int] = []

        for h in range(total_hours):
            storm_lon = start_lon + h * lon_speed_per_hr
            d_lon = (lon - storm_lon) / lon_radius
            d_lat = (lat - storm_lat_center) / lat_radius
            # Core intensity peaks around h=4..8 and decays gracefully after h=14
            time_envelope = math.exp(-((h - 5.5) ** 2) / 56.0)
            core = math.exp(-(d_lon * d_lon + d_lat * d_lat)) * (0.35 + 0.65 * time_envelope)

            wind = round(14.0 + 38.0 * core, 1)  # Peaks ~52 mph at storm eye
            gust = round(wind + 9.5 * core + 3.0, 1)
            is_cold = lat >= 37.0
            rain = round(0.02 + (0.68 * core if not is_cold else 0.08 * core), 2)
            snow = round((2.35 * core if is_cold and core > 0.30 else 0.0), 2)
            temp = round((28.0 - 8.0 * core) if is_cold else (46.0 - 6.0 * core), 1)
            code = 75 if snow >= 0.5 else (65 if rain >= 0.25 else (3 if wind >= 25 else 1))

            wind_arr.append(wind)
            gust_arr.append(gust)
            rain_arr.append(rain)
            snow_arr.append(snow)
            precip_arr.append(round(rain + snow * 0.1, 2))
            temp_arr.append(temp)
            code_arr.append(code)

        out[(lat, lon)] = {
            "times": times,
            "wind_mph": wind_arr,
            "gust_mph": gust_arr,
            "rain_in_hr": rain_arr,
            "snow_in_hr": snow_arr,
            "precip_in_hr": precip_arr,
            "temp_f": temp_arr,
            "weather_code": code_arr,
        }
    return out

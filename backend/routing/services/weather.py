"""Batched, UTC-aligned weather client (Open-Meteo primary + MET Norway fallback) with ETA interpolation."""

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
MM_TO_INCH = 1.0 / 25.4
MS_TO_MPH = 2.23693629
HEATMAP_HOURS = 49  # T+0h through T+48h inclusive


def _parse_utc_hour(iso_str: str) -> datetime:
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _retry_delay_seconds(resp: requests.Response | None, default_delay: float) -> float | None:
    """Return bounded retry delay, or None if Retry-After indicates an extended rate-limit window."""
    if resp is None:
        return default_delay
    raw = resp.headers.get("Retry-After")
    if raw is not None:
        try:
            wait_s = float(raw)
            if wait_s > 10.0:
                return None
            return max(0.5, min(4.0, wait_s))
        except ValueError:
            pass
    return default_delay


def _fetch_open_meteo_chunk(
    coords: list[tuple[float, float]],
    past_days: int,
    forecast_days: int,
) -> list[dict[str, Any]]:
    lats = ",".join(f"{lat:.3f}" for lat, _ in coords)
    lons = ",".join(f"{lon:.3f}" for _, lon in coords)

    resp: requests.Response | None = None
    backoffs = (0.8, 2.0)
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
                timeout=14,
            )
            if resp.status_code in (429, 502, 503) and attempt < 2:
                delay = _retry_delay_seconds(resp, backoffs[attempt])
                if delay is not None:
                    time.sleep(delay)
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


def _symbol_to_wmo_code(symbol: str) -> int:
    s = symbol.lower()
    if "thunder" in s:
        return 95
    if "heavysnow" in s:
        return 75
    if "snow" in s:
        return 73
    if "sleet" in s:
        return 68
    if "heavyrain" in s:
        return 65
    if "rain" in s:
        return 63
    if "fog" in s:
        return 45
    if "cloudy" in s:
        return 3
    if "partlycloudy" in s:
        return 2
    if "fair" in s:
        return 1
    return 0


def _normalize_metno_series(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize MET Norway Locationforecast 2.0 compact timeseries to standard weather series."""
    timeseries = (payload.get("properties") or {}).get("timeseries") or []
    times: list[datetime] = []
    wind_mph: list[float] = []
    gust_mph: list[float] = []
    rain_in_hr: list[float] = []
    snow_in_hr: list[float] = []
    precip_in_hr: list[float] = []
    temp_f: list[float] = []
    weather_code: list[int] = []

    for entry in timeseries:
        raw_time = entry.get("time")
        if not raw_time:
            continue
        times.append(_parse_utc_hour(raw_time))
        data = entry.get("data") or {}
        instant = (data.get("instant") or {}).get("details") or {}

        ws_ms = float(instant.get("wind_speed") or 0.0)
        ws_mph = max(0.0, round(ws_ms * MS_TO_MPH, 3))
        gust_raw = instant.get("wind_speed_of_gust")
        gs_mph = (
            max(ws_mph, round(float(gust_raw) * MS_TO_MPH, 3))
            if gust_raw is not None
            else round(ws_mph * 1.35, 3)
        )
        tc = instant.get("air_temperature")
        tf = round(float(tc) * 9.0 / 5.0 + 32.0, 3) if tc is not None else 50.0

        next_1 = data.get("next_1_hours") or {}
        next_6 = data.get("next_6_hours") or {}
        next_12 = data.get("next_12_hours") or {}

        if next_1:
            period_hours = 1.0
            period = next_1
        elif next_6:
            period_hours = 6.0
            period = next_6
        elif next_12:
            period_hours = 12.0
            period = next_12
        else:
            period_hours = 1.0
            period = {}

        details = period.get("details") or {}
        symbol = str((period.get("summary") or {}).get("symbol_code") or "")
        precip_mm_hr = max(0.0, float(details.get("precipitation_amount") or 0.0)) / period_hours
        p_in = round(precip_mm_hr * MM_TO_INCH, 3)

        sym_l = symbol.lower()
        if "snow" in sym_l:
            s_in = round(p_in * 10.0, 3)
            r_in = 0.0
        elif "sleet" in sym_l:
            s_in = round(p_in * 5.0, 3)
            r_in = round(p_in * 0.5, 3)
        else:
            r_in = p_in
            s_in = 0.0

        wind_mph.append(ws_mph)
        gust_mph.append(gs_mph)
        rain_in_hr.append(r_in)
        snow_in_hr.append(s_in)
        precip_in_hr.append(p_in)
        temp_f.append(tf)
        weather_code.append(_symbol_to_wmo_code(symbol))

    return {
        "times": times,
        "wind_mph": wind_mph,
        "gust_mph": gust_mph,
        "rain_in_hr": rain_in_hr,
        "snow_in_hr": snow_in_hr,
        "precip_in_hr": precip_in_hr,
        "temp_f": temp_f,
        "weather_code": weather_code,
    }


def _fetch_metno_point(lat: float, lon: float) -> dict[str, Any]:
    r_lat = round(lat, 2)
    r_lon = round(lon, 2)
    cache_key = f"metno:v1:{r_lat}:{r_lon}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    resp = SESSION.get(
        settings.MET_NO_BASE_URL,
        params={"lat": f"{r_lat:.4f}", "lon": f"{r_lon:.4f}"},
        headers={
            "User-Agent": settings.HTTP_USER_AGENT,
            "Accept": "application/json",
        },
        timeout=8,
    )
    resp.raise_for_status()
    norm = _normalize_metno_series(resp.json())
    if norm["times"]:
        cache.set(cache_key, norm, timeout=1800)
    return norm


def _select_anchor_coords(coords: list[tuple[float, float]], max_anchors: int = 24) -> list[tuple[float, float]]:
    if len(coords) <= max_anchors:
        return list(dict.fromkeys((round(lat, 2), round(lon, 2)) for lat, lon in coords))

    lats = [c[0] for c in coords]
    lons = [c[1] for c in coords]
    lat_span = max(0.5, max(lats) - min(lats))
    lon_span = max(0.5, max(lons) - min(lons))

    step = max(0.5, math.sqrt((lat_span * lon_span) / max_anchors))
    anchors: list[tuple[float, float]] = []
    for _ in range(6):
        snapped = list(
            dict.fromkeys(
                (round(round(lat / step) * step, 2), round(round(lon / step) * step, 2))
                for lat, lon in coords
            )
        )
        anchors = snapped
        if len(anchors) <= max_anchors:
            break
        step *= 1.35

    if len(anchors) > max_anchors:
        stride = len(anchors) / max_anchors
        anchors = [anchors[int(i * stride)] for i in range(max_anchors)]
    return anchors


def _fetch_weather_via_metno(coords: list[tuple[float, float]]) -> dict[tuple[float, float], dict[str, Any]]:
    anchors = _select_anchor_coords(coords, max_anchors=24)
    fetched: dict[tuple[float, float], dict[str, Any]] = {}
    last_exc: Exception | None = None

    with ThreadPoolExecutor(max_workers=min(6, max(1, len(anchors)))) as pool:
        fut_map = {pool.submit(_fetch_metno_point, a_lat, a_lon): (a_lat, a_lon) for a_lat, a_lon in anchors}
        for fut in as_completed(fut_map):
            anchor = fut_map[fut]
            try:
                series = fut.result()
                if series.get("times"):
                    fetched[anchor] = series
            except Exception as exc:
                last_exc = exc
                logger.warning("MET Norway fallback failed for %s: %s", anchor, exc)

    if not fetched:
        if isinstance(last_exc, requests.RequestException):
            raise last_exc
        raise requests.RequestException(f"Fallback weather provider failed: {last_exc}")

    fetched_items = list(fetched.items())
    out: dict[tuple[float, float], dict[str, Any]] = {}
    for lat, lon in coords:
        cos_lat = max(0.25, math.cos(math.radians(lat)))
        _, best_series = min(
            fetched_items,
            key=lambda item: (lat - item[0][0]) ** 2 + ((lon - item[0][1]) * cos_lat) ** 2,
        )
        out[(lat, lon)] = best_series
    return out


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
    Fetch UTC hourly forecasts for arbitrary coordinates using caching, batched Open-Meteo
    chunking, stale-cache backup, and automatic MET Norway fallback on upstream rate-limits.
    """
    now_utc = datetime.now(timezone.utc)
    past_days = 1 if (min_utc <= now_utc + timedelta(minutes=15) or min_utc.date() < now_utc.date()) else 0
    raw_days_ahead = max(3, min(16, int(((max_utc - now_utc).total_seconds() // 86400) + 2)))
    days_ahead = 5 if raw_days_ahead <= 5 else (9 if raw_days_ahead <= 9 else 16)
    time_bucket = f"{now_utc.strftime('%Y%m%d')}_{(now_utc.hour // 3) * 3:02d}"

    results: dict[tuple[float, float], dict[str, Any]] = {}
    missing_buckets: dict[tuple[float, float], list[tuple[float, float]]] = {}

    for lat, lon in points:
        # 0.25 deg (~17 mi) matches regional NWP model grid and cuts Open-Meteo burst volume
        b_lat = round(round(lat / 0.25) * 0.25, 2)
        b_lon = round(round(lon / 0.25) * 0.25, 2)
        b_key = (0.0 if b_lat == 0.0 else b_lat, 0.0 if b_lon == 0.0 else b_lon)
        cache_key = f"om:v4:{time_bucket}:{past_days}:{days_ahead}:{b_key[0]}:{b_key[1]}"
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
        open_meteo_failed = False

        with ThreadPoolExecutor(max_workers=min(2, len(chunks))) as pool:
            future_map = {
                pool.submit(_fetch_open_meteo_chunk, chunk, past_days, days_ahead): chunk
                for chunk in chunks
            }
            for fut in as_completed(future_map):
                chunk = future_map[fut]
                try:
                    items = fut.result()
                    if len(items) != len(chunk):
                        raise ValueError(
                            f"Open-Meteo returned {len(items)} items for {len(chunk)} coordinates."
                        )
                    for coord, item in zip(chunk, items):
                        norm = _normalize_series(item)
                        fetched_by_bucket[coord] = norm
                        cache_key = (
                            f"om:v4:{time_bucket}:{past_days}:{days_ahead}:{coord[0]}:{coord[1]}"
                        )
                        stale_key = f"om:stale:v4:{past_days}:{days_ahead}:{coord[0]}:{coord[1]}"
                        cache.set(cache_key, norm, timeout=1800)
                        cache.set(stale_key, norm, timeout=21600)
                except (requests.RequestException, ValueError) as exc:
                    open_meteo_failed = True
                    logger.warning("Open-Meteo chunk failed, will use fallback: %s", exc)

        if open_meteo_failed:
            still_missing: list[tuple[float, float]] = []
            for coord in unique_missing:
                if coord in fetched_by_bucket:
                    continue
                stale_key = f"om:stale:v4:{past_days}:{days_ahead}:{coord[0]}:{coord[1]}"
                stale = cache.get(stale_key)
                if stale is not None:
                    fetched_by_bucket[coord] = stale
                else:
                    still_missing.append(coord)

            if still_missing:
                fallback_map = _fetch_weather_via_metno(still_missing)
                for coord, norm in fallback_map.items():
                    fetched_by_bucket[coord] = norm
                    cache_key = (
                        f"om:v4:{time_bucket}:{past_days}:{days_ahead}:{coord[0]}:{coord[1]}"
                    )
                    cache.set(cache_key, norm, timeout=1800)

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

"""Haversine geometry helpers, checkpoint sampling every 10/25/50 miles, and optional FMCSA HOS rest breaks."""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

EARTH_RADIUS_MILES = 3958.7613
METERS_PER_MILE = 1609.344

HOS_BREAK_TRIGGER_SEC = 8.0 * 3600.0
HOS_BREAK_DURATION_SEC = 30.0 * 60.0
HOS_SHIFT_DRIVE_LIMIT_SEC = 11.0 * 3600.0
HOS_REST_DURATION_SEC = 10.0 * 3600.0


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in statute miles between two WGS84 points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_MILES * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _interpolate_point(
    lon1: float,
    lat1: float,
    lon2: float,
    lat2: float,
    fraction: float,
) -> tuple[float, float]:
    """Interpolate along short segment; linear in lat/lon is sub-meter accurate at highway vertex spacing."""
    f = min(1.0, max(0.0, fraction))
    return lon1 + (lon2 - lon1) * f, lat1 + (lat2 - lat1) * f


def simplify_polyline(
    coords: list[list[float]],
    max_points: int = 750,
    epsilon_deg: float = 0.0018,
) -> list[list[float]]:
    """Reduce dense OSRM geometries for smooth map rendering while preserving route shape."""
    if len(coords) <= max_points:
        return coords

    keep = [False] * len(coords)
    keep[0] = True
    keep[-1] = True
    stack: list[tuple[int, int]] = [(0, len(coords) - 1)]

    while stack:
        start, end = stack.pop()
        if end - start <= 1:
            continue
        x1, y1 = coords[start]
        x2, y2 = coords[end]
        dx = x2 - x1
        dy = y2 - y1
        seg_len_sq = dx * dx + dy * dy

        max_dist = -1.0
        max_idx = -1
        for i in range(start + 1, end):
            px, py = coords[i]
            if seg_len_sq == 0.0:
                dist = math.hypot(px - x1, py - y1)
            else:
                t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg_len_sq))
                proj_x = x1 + t * dx
                proj_y = y1 + t * dy
                dist = math.hypot(px - proj_x, py - proj_y)
            if dist > max_dist:
                max_dist = dist
                max_idx = i

        if max_dist > epsilon_deg and max_idx != -1:
            keep[max_idx] = True
            stack.append((start, max_idx))
            stack.append((max_idx, end))

    simplified = [pt for idx, pt in enumerate(coords) if keep[idx]]
    if len(simplified) > max_points:
        step = len(simplified) / max_points
        sampled = [simplified[int(i * step)] for i in range(max_points - 1)]
        sampled.append(simplified[-1])
        return sampled
    return simplified


def _compute_hos_events(total_drive_seconds: float) -> list[tuple[float, str, float]]:
    """
    Compute mandatory FMCSA HOS break/rest events (drive_trigger_sec, label, duration_sec):
      - 30-min break after 8h continuous driving within each 11h shift
      - 10h sleeper rest after every 11h of driving
    Skips events that would trigger within 60s of the destination.
    """
    if total_drive_seconds <= HOS_BREAK_TRIGGER_SEC + 60.0:
        return []

    events: list[tuple[float, str, float]] = []
    shift_start = 0.0
    while shift_start < total_drive_seconds - 60.0:
        break_at = shift_start + HOS_BREAK_TRIGGER_SEC
        if break_at < total_drive_seconds - 60.0:
            events.append((break_at, "30m FMCSA Break", HOS_BREAK_DURATION_SEC))
        rest_at = shift_start + HOS_SHIFT_DRIVE_LIMIT_SEC
        if rest_at < total_drive_seconds - 60.0:
            events.append((rest_at, "10h FMCSA Rest Stop", HOS_REST_DURATION_SEC))
        shift_start = rest_at
    return events


def _hos_rest_from_events(drive_seconds: float, events: list[tuple[float, str, float]]) -> float:
    """Sum cumulative HOS break/rest seconds already incurred at `drive_seconds`."""
    if not events or drive_seconds <= 0.0:
        return 0.0
    return sum(dur for trigger, _, dur in events if drive_seconds > trigger)


def _build_hos_stops(
    coords: list[list[float]],
    cum_miles: list[float],
    cum_drive_seconds: list[float],
    events: list[tuple[float, str, float]],
    departure_utc: datetime,
    mile_scale: float = 1.0,
) -> list[dict[str, Any]]:
    """Locate 30m break and 10h sleeper-berth coordinates along the route polyline."""
    if not events:
        return []

    stops: list[dict[str, Any]] = []
    n_segs = len(coords) - 1
    seg_idx = 0
    prior_rest_sec = 0.0

    for trigger_drive_sec, label, stop_dur_sec in events:
        while seg_idx < n_segs - 1 and cum_drive_seconds[seg_idx + 1] < trigger_drive_sec:
            seg_idx += 1
        d0 = cum_drive_seconds[seg_idx]
        d1 = cum_drive_seconds[seg_idx + 1]
        frac = ((trigger_drive_sec - d0) / (d1 - d0)) if (d1 - d0) > 1e-6 else 0.0
        frac = min(1.0, max(0.0, frac))

        lon, lat = _interpolate_point(
            coords[seg_idx][0],
            coords[seg_idx][1],
            coords[seg_idx + 1][0],
            coords[seg_idx + 1][1],
            frac,
        )
        mile = (cum_miles[seg_idx] + (cum_miles[seg_idx + 1] - cum_miles[seg_idx]) * frac) * mile_scale
        arr_utc = departure_utc + timedelta(seconds=trigger_drive_sec + prior_rest_sec)
        dep_utc = arr_utc + timedelta(seconds=stop_dur_sec)
        prior_rest_sec += stop_dur_sec

        stops.append(
            {
                "label": label,
                "mile": round(mile, 1),
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "duration_minutes": int(round(stop_dur_sec / 60.0)),
                "arrival_utc": arr_utc.isoformat(),
                "departure_utc": dep_utc.isoformat(),
            }
        )
    return stops


def sample_route_checkpoints(
    coords: list[list[float]],
    total_duration_seconds: float,
    departure_utc: datetime,
    interval_miles: int,
    segment_durations_s: list[float] | None = None,
    apply_hos: bool = False,
    reported_total_miles: float | None = None,
) -> tuple[list[dict[str, Any]], float, float, list[dict[str, Any]]]:
    """
    Sample route every `interval_miles` (10 / 25 / 50), computing realistic ETAs
    (optionally including FMCSA HOS rest breaks) and Voronoi segment_miles.

    Returns: (checkpoints, total_miles, total_clock_seconds, hos_stops)
    """
    if len(coords) < 2:
        raise ValueError("Route geometry must contain at least 2 coordinates.")

    safe_duration_seconds = max(1.0, float(total_duration_seconds))
    n_segs = len(coords) - 1
    seg_miles: list[float] = []
    cum_miles: list[float] = [0.0]

    for i in range(n_segs):
        lon1, lat1 = coords[i][0], coords[i][1]
        lon2, lat2 = coords[i + 1][0], coords[i + 1][1]
        d = haversine_miles(lat1, lon1, lat2, lon2)
        seg_miles.append(d)
        cum_miles.append(cum_miles[-1] + d)

    geom_total_miles = cum_miles[-1]
    if geom_total_miles <= 0.0:
        raise ValueError("Route has zero geometric distance.")

    mile_scale = (
        float(reported_total_miles) / geom_total_miles
        if reported_total_miles is not None and reported_total_miles > 0.0
        else 1.0
    )
    output_total_miles = geom_total_miles * mile_scale

    cum_drive_seconds: list[float] = [0.0]
    if segment_durations_s and len(segment_durations_s) == n_segs:
        ann_total = sum(max(0.0, float(s)) for s in segment_durations_s)
        scale = (safe_duration_seconds / ann_total) if ann_total > 0 else 1.0
        for s in segment_durations_s:
            cum_drive_seconds.append(cum_drive_seconds[-1] + max(0.0, float(s)) * scale)
    else:
        for d in seg_miles:
            cum_drive_seconds.append(cum_drive_seconds[-1] + (d / geom_total_miles) * safe_duration_seconds)

    hos_events = _compute_hos_events(safe_duration_seconds) if apply_hos else []

    targets: list[float] = [0.0]
    step = float(interval_miles)
    next_mile = step
    while next_mile < output_total_miles - 1e-6:
        targets.append(next_mile)
        next_mile += step

    if len(targets) > 1 and (output_total_miles - targets[-1]) < 0.5:
        targets[-1] = output_total_miles
    else:
        targets.append(output_total_miles)

    checkpoints: list[dict[str, Any]] = []
    seg_idx = 0
    for idx, target_mi in enumerate(targets):
        geom_target_mi = target_mi / mile_scale
        while seg_idx < n_segs - 1 and cum_miles[seg_idx + 1] < geom_target_mi:
            seg_idx += 1

        seg_start_mi = cum_miles[seg_idx]
        seg_end_mi = cum_miles[seg_idx + 1]
        seg_len = seg_end_mi - seg_start_mi
        frac = ((geom_target_mi - seg_start_mi) / seg_len) if seg_len > 1e-9 else 0.0
        frac = min(1.0, max(0.0, frac))

        lon, lat = _interpolate_point(
            coords[seg_idx][0],
            coords[seg_idx][1],
            coords[seg_idx + 1][0],
            coords[seg_idx + 1][1],
            frac,
        )
        drive_sec = cum_drive_seconds[seg_idx] + (
            cum_drive_seconds[seg_idx + 1] - cum_drive_seconds[seg_idx]
        ) * frac
        rest_sec = _hos_rest_from_events(drive_sec, hos_events)
        clock_sec = drive_sec + rest_sec
        eta_utc = departure_utc + timedelta(seconds=clock_sec)

        checkpoints.append(
            {
                "index": idx,
                "mile": round(target_mi, 2),
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "drive_elapsed_seconds": round(drive_sec, 1),
                "elapsed_seconds": round(clock_sec, 1),
                "eta_utc": eta_utc.isoformat(),
                "_raw_mile": target_mi,
            }
        )

    n_cp = len(checkpoints)
    raw_miles = [cp.pop("_raw_mile") for cp in checkpoints]
    for i, cp in enumerate(checkpoints):
        left = 0.0 if i == 0 else (raw_miles[i - 1] + raw_miles[i]) / 2.0
        right = (
            output_total_miles
            if i == n_cp - 1
            else (raw_miles[i] + raw_miles[i + 1]) / 2.0
        )
        cp["segment_miles"] = round(max(0.0, right - left), 3)

    hos_stops = _build_hos_stops(
        coords=coords,
        cum_miles=cum_miles,
        cum_drive_seconds=cum_drive_seconds,
        events=hos_events,
        departure_utc=departure_utc,
        mile_scale=mile_scale,
    )
    total_clock_seconds = safe_duration_seconds + sum(dur for _, _, dur in hos_events)

    return checkpoints, round(output_total_miles, 2), round(total_clock_seconds, 1), hos_stops

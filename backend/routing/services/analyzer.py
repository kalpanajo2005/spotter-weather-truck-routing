"""Top-level trip analysis orchestrator combining routing, weather, HOS, NWS alerts, and departure optimization."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

from .corridor import generate_corridor_grid
from .geocoding import resolve_location
from .nws_alerts import fetch_corridor_nws_alerts
from .risk_engine import (
    _ranking_key,
    evaluate_checkpoint_risk,
    rank_and_recommend_routes,
    summarize_route_risk,
)
from .routing import fetch_three_routes
from .sampling import METERS_PER_MILE, sample_route_checkpoints, simplify_polyline
from .weather import (
    HEATMAP_HOURS,
    build_corridor_hourly_matrix,
    build_demo_storm_weather_map,
    fetch_weather_for_points,
    interpolate_weather_at_time,
)

DEPARTURE_WINDOW_OFFSETS = (0, 3, 6, 9, 12, 18, 24)


def _evaluate_route_at_shift(
    route: dict[str, Any],
    weather_map: dict[tuple[float, float], dict[str, Any]],
    load_weight_lbs: float,
    shift_hours: int = 0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Evaluate checkpoints and risk summary for a route shifted by `shift_hours`."""
    enriched_checkpoints: list[dict[str, Any]] = []
    shift_delta = timedelta(hours=shift_hours)

    for cp in route["checkpoints"]:
        series = weather_map[(cp["lat"], cp["lon"])]
        cp_eta = datetime.fromisoformat(cp["eta_utc"]).astimezone(timezone.utc) + shift_delta
        wx = interpolate_weather_at_time(series, cp_eta)

        evaluation = evaluate_checkpoint_risk(
            wind_mph=wx["wind_mph"],
            rain_in_hr=wx["rain_in_hr"],
            snow_in_hr=wx["snow_in_hr"],
            load_weight_lbs=load_weight_lbs,
        )

        enriched_checkpoints.append(
            {
                **cp,
                "eta_utc": cp_eta.isoformat(),
                "wind_mph": wx["wind_mph"],
                "gust_mph": wx["gust_mph"],
                "rain_in_hr": wx["rain_in_hr"],
                "snow_in_hr": wx["snow_in_hr"],
                "temp_f": wx["temp_f"],
                "weather_code": wx["weather_code"],
                "base_wind_risk": int(evaluation.base_wind_risk),
                "adjusted_wind_risk": int(evaluation.adjusted_wind_risk),
                "rain_risk": int(evaluation.rain_risk),
                "snow_risk": int(evaluation.snow_risk),
                "risk_level": int(evaluation.overall_risk),
                "risk_label": evaluation.overall_risk.label,
                "risk_slug": evaluation.overall_risk.slug,
                "dominant_hazard": evaluation.dominant_hazard,
                "load_rule_applied": evaluation.load_rule_applied,
                "load_rule_reason": evaluation.load_rule_reason,
            }
        )

    summary = summarize_route_risk(
        enriched_checkpoints,
        total_miles=route["distance_miles"],
    )
    return enriched_checkpoints, summary


def evaluate_departure_windows(
    base_routes: list[dict[str, Any]],
    weather_map: dict[tuple[float, float], dict[str, Any]],
    departure_utc: datetime,
    load_weight_lbs: float,
    max_departure_utc: datetime | None = None,
) -> dict[str, Any]:
    """
    Evaluate candidate departure shifts (+0h..+24h) using already-fetched weather data
    (zero extra API calls) to identify whether delaying departure improves safety.
    """
    windows: list[dict[str, Any]] = []
    baseline_key: tuple[float, float, float, float, float] | None = None
    best_safer_offset: int | None = None
    best_safer_key: tuple[float, float, float, float, float] | None = None

    for offset_h in DEPARTURE_WINDOW_OFFSETS:
        shifted_dep = departure_utc + timedelta(hours=offset_h)
        if offset_h > 0 and max_departure_utc is not None and shifted_dep > max_departure_utc:
            continue

        candidates: list[dict[str, Any]] = []
        for route in base_routes:
            _, summary = _evaluate_route_at_shift(
                route=route,
                weather_map=weather_map,
                load_weight_lbs=load_weight_lbs,
                shift_hours=offset_h,
            )
            candidates.append(
                {
                    "name": route["name"],
                    "duration_seconds": route["duration_seconds"],
                    "risk_summary": summary,
                }
            )

        candidates.sort(key=_ranking_key)
        winner = candidates[0]
        win_key = _ranking_key(winner)
        ws = winner["risk_summary"]

        if offset_h == 0:
            baseline_key = win_key
            is_safer = False
        else:
            # Strictly safer on weather metrics (exclude pure duration tie-break)
            assert baseline_key is not None
            is_safer = win_key[:4] < baseline_key[:4]
            if is_safer and (best_safer_key is None or win_key < best_safer_key):
                best_safer_key = win_key
                best_safer_offset = offset_h

        windows.append(
            {
                "offset_hours": offset_h,
                "departure_utc": shifted_dep.isoformat(),
                "best_route_name": winner["name"],
                "no_travel_miles": ws["no_travel_miles"],
                "severe_miles": ws["severe_miles"],
                "high_miles": ws["high_miles"],
                "average_risk": ws["average_risk"],
                "max_risk_level": ws["max_risk_level"],
                "max_risk_label": ws["max_risk_label"],
                "is_safer": is_safer,
            }
        )

    return {
        "recommended_offset_hours": best_safer_offset,
        "windows": windows,
    }


def analyze_trip(
    origin_input: dict[str, Any] | str,
    destination_input: dict[str, Any] | str,
    departure_utc: datetime,
    load_weight_lbs: float,
    interval_miles: int,
    hos_enabled: bool = False,
    weather_mode: str = "live",
) -> dict[str, Any]:
    """Execute full route generation, ETA weather sampling, risk evaluation, and corridor matrix."""
    origin = resolve_location(origin_input)
    destination = resolve_location(destination_input)

    raw_routes = fetch_three_routes(
        origin_lat=origin["lat"],
        origin_lon=origin["lon"],
        dest_lat=destination["lat"],
        dest_lon=destination["lon"],
        load_weight_lbs=load_weight_lbs,
    )

    sampled_routes: list[dict[str, Any]] = []
    display_geometries: list[list[list[float]]] = []
    all_points: list[tuple[float, float]] = []
    max_arrival_utc = departure_utc

    for idx, raw in enumerate(raw_routes):
        route_miles = round(raw.distance_meters / METERS_PER_MILE, 1) if raw.distance_meters > 0 else None
        checkpoints, geom_miles, total_clock_seconds, hos_stops = sample_route_checkpoints(
            coords=raw.coordinates,
            total_duration_seconds=raw.duration_seconds,
            departure_utc=departure_utc,
            interval_miles=interval_miles,
            segment_durations_s=raw.segment_durations_s,
            apply_hos=hos_enabled,
            reported_total_miles=route_miles,
        )
        final_miles = route_miles if route_miles is not None else geom_miles
        arrival_utc = departure_utc + timedelta(seconds=total_clock_seconds)
        if arrival_utc > max_arrival_utc:
            max_arrival_utc = arrival_utc

        for cp in checkpoints:
            all_points.append((cp["lat"], cp["lon"]))

        simplified = simplify_polyline(raw.coordinates, max_points=750)
        display_geometries.append(simplified)

        sampled_routes.append(
            {
                "id": f"route-{idx + 1}",
                "name": raw.name,
                "provider": raw.provider,
                "distance_miles": round(final_miles, 1),
                "drive_duration_seconds": round(raw.duration_seconds, 1),
                "duration_seconds": round(total_clock_seconds, 1),
                "eta_arrival_utc": arrival_utc.isoformat(),
                "hos_stops": hos_stops,
                "geometry": {
                    "type": "LineString",
                    "coordinates": simplified,
                },
                "checkpoints": checkpoints,
            }
        )

    corridor = generate_corridor_grid(display_geometries, corridor_buffer_miles=50.0, max_points=75)
    corridor_points: list[tuple[float, float]] = corridor["points"]
    all_points.extend(corridor_points)

    # Extend fetch horizon by +24h so Departure Window Optimizer works with zero extra API calls
    max_needed_utc = max(
        max_arrival_utc + timedelta(hours=24),
        departure_utc + timedelta(hours=HEATMAP_HOURS),
    )

    if weather_mode == "demo_storm":
        weather_map = build_demo_storm_weather_map(
            points=all_points,
            departure_utc=departure_utc,
            max_utc=max_needed_utc,
            corridor_bbox=corridor["bbox"],
        )
        nws_alerts: list[dict[str, Any]] = []
    else:
        with ThreadPoolExecutor(max_workers=2) as io_pool:
            wx_fut = io_pool.submit(
                fetch_weather_for_points,
                all_points,
                departure_utc,
                max_needed_utc,
            )
            nws_fut = (
                io_pool.submit(
                    fetch_corridor_nws_alerts,
                    display_geometries[0],
                    4,
                    display_geometries[1:],
                )
                if display_geometries
                else None
            )
            weather_map = wx_fut.result()
            nws_alerts = nws_fut.result() if nws_fut is not None else []

    # Check if any trip ETA or heatmap window extends past available forecast timestamps
    max_forecast_utc: datetime | None = None
    for series in weather_map.values():
        times = series.get("times") or []
        if times:
            last_t = times[-1]
            if max_forecast_utc is None or last_t < max_forecast_utc:
                max_forecast_utc = last_t
    horizon_clamped = bool(
        max_forecast_utc is not None
        and max(max_arrival_utc, departure_utc + timedelta(hours=HEATMAP_HOURS - 1)) > max_forecast_utc
    )

    # Compute departure window comparison BEFORE mutating base checkpoint timestamps
    max_allowed_departure = datetime.now(timezone.utc) + timedelta(days=12)
    departure_windows = evaluate_departure_windows(
        base_routes=sampled_routes,
        weather_map=weather_map,
        departure_utc=departure_utc,
        load_weight_lbs=load_weight_lbs,
        max_departure_utc=max_allowed_departure,
    )

    for route in sampled_routes:
        enriched_checkpoints, summary = _evaluate_route_at_shift(
            route=route,
            weather_map=weather_map,
            load_weight_lbs=load_weight_lbs,
            shift_hours=0,
        )
        route["checkpoints"] = enriched_checkpoints
        route["risk_summary"] = summary

    ranked_routes = rank_and_recommend_routes(sampled_routes)
    all_no_travel = all(r["risk_summary"]["no_travel_miles"] > 0 for r in ranked_routes)

    heatmap_matrix = build_corridor_hourly_matrix(
        corridor_points=corridor_points,
        weather_map=weather_map,
        departure_utc=departure_utc,
    )

    return {
        "origin": origin,
        "destination": destination,
        "departure_utc": departure_utc.isoformat(),
        "load_weight_lbs": round(load_weight_lbs, 1),
        "interval_miles": interval_miles,
        "hos_enabled": hos_enabled,
        "weather_mode": weather_mode,
        "nws_alerts": nws_alerts,
        "departure_windows": departure_windows,
        "advisories": {
            "all_routes_no_travel": all_no_travel,
            "message": (
                "All 3 routes encounter No Travel conditions under current departure time and load weight. Consider delaying departure."
                if all_no_travel
                else None
            ),
            "forecast_horizon_clamped": horizon_clamped,
            "forecast_horizon_note": (
                "Later trip segments extend beyond the 16-day Open-Meteo horizon and hold the final forecast hour."
                if horizon_clamped
                else None
            ),
        },
        "routes": ranked_routes,
        "corridor_heatmap": {
            "bbox": corridor["bbox"],
            "buffer_miles": corridor["buffer_miles"],
            **heatmap_matrix,
        },
    }

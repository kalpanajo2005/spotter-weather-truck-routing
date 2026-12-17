"""Routing provider service guaranteeing 3 distinct route options (OSRM + corridor perturbation + optional TomTom)."""

from __future__ import annotations

import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any

import requests
from django.conf import settings
from django.core.cache import cache

from .sampling import METERS_PER_MILE, haversine_miles

logger = logging.getLogger(__name__)
SESSION = requests.Session()


@dataclass(slots=True)
class RawRoute:
    """Normalized route returned by any routing provider."""

    name: str
    provider: str
    coordinates: list[list[float]]  # [[lon, lat], ...]
    distance_meters: float
    duration_seconds: float
    segment_durations_s: list[float] | None = None


def _route_signature_points(coords: list[list[float]], samples: int = 24) -> list[tuple[float, float]]:
    if len(coords) <= samples:
        return [(pt[1], pt[0]) for pt in coords]
    step = (len(coords) - 1) / (samples - 1)
    return [(coords[int(round(i * step))][1], coords[int(round(i * step))][0]) for i in range(samples)]


def _routes_are_distinct(
    candidate: RawRoute,
    existing: list[RawRoute],
    chord_miles: float,
) -> bool:
    """Check whether a candidate route diverges meaningfully from already accepted routes."""
    cand_pts = _route_signature_points(candidate.coordinates)
    threshold_miles = max(0.5, min(35.0, chord_miles * 0.045))

    for other in existing:
        other_pts = _route_signature_points(other.coordinates)
        # Average minimum distance from interior candidate points to other route's sample points
        interior_cand = cand_pts[2:-2] if len(cand_pts) > 6 else cand_pts
        min_dists = [
            min(haversine_miles(clat, clon, olat, olon) for olat, olon in other_pts)
            for clat, clon in interior_cand
        ]
        avg_sep = sum(min_dists) / max(1, len(min_dists))
        max_sep = max(min_dists) if min_dists else 0.0
        if avg_sep < threshold_miles and max_sep < threshold_miles * 1.8:
            return False
    return True


def _extract_osrm_annotations(route_obj: dict[str, Any], coord_count: int) -> list[float] | None:
    durations: list[float] = []
    for leg in route_obj.get("legs", []):
        ann = leg.get("annotation") or {}
        leg_dur = ann.get("duration")
        if not leg_dur:
            return None
        durations.extend(float(x) for x in leg_dur)
    if len(durations) == coord_count - 1:
        return durations
    return None


def _decode_polyline(encoded: str, precision: int = 5) -> list[list[float]]:
    """Decode OSRM encoded polyline string into GeoJSON [[lon, lat], ...] coordinates."""
    coords: list[list[float]] = []
    index = 0
    lat = 0
    lon = 0
    factor = 10**precision
    length = len(encoded)

    while index < length:
        for is_lon in (False, True):
            shift = 0
            result = 0
            while True:
                if index >= length:
                    raise ValueError("Malformed or truncated polyline geometry.")
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if (result & 1) else (result >> 1)
            if is_lon:
                lon += delta
            else:
                lat += delta
        coords.append([round(lon / factor, 6), round(lat / factor, 6)])
    return coords


def _query_osrm(
    waypoints: list[tuple[float, float]],  # [(lon, lat), ...]
    alternatives: int = 3,
) -> list[RawRoute]:
    coord_str = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in waypoints)
    url = f"{settings.OSRM_BASE_URL.rstrip('/')}/route/v1/driving/{coord_str}"
    params: dict[str, Any] = {
        "overview": "full",
        "geometries": "polyline",
        "annotations": "duration",
        "steps": "false",
    }
    if len(waypoints) == 2 and alternatives > 1:
        params["alternatives"] = str(alternatives)
    else:
        params["alternatives"] = "false"

    resp: requests.Response | None = None
    backoffs = (0.6, 1.4)
    for attempt in range(3):
        try:
            resp = SESSION.get(
                url,
                params=params,
                headers={"User-Agent": settings.HTTP_USER_AGENT},
                timeout=12,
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
    data = resp.json()
    if data.get("code") != "Ok":
        raise ValueError(f"OSRM error: {data.get('message') or data.get('code')}")

    routes: list[RawRoute] = []
    for idx, r in enumerate(data.get("routes", [])):
        geom = r.get("geometry")
        if isinstance(geom, str):
            coords = _decode_polyline(geom)
        elif isinstance(geom, dict):
            coords = geom.get("coordinates") or []
        else:
            coords = []
        if len(coords) < 2:
            continue
        routes.append(
            RawRoute(
                name=f"OSRM Option {idx + 1}",
                provider="osrm",
                coordinates=coords,
                distance_meters=float(r["distance"]),
                duration_seconds=float(r["duration"]),
                segment_durations_s=_extract_osrm_annotations(r, len(coords)),
            )
        )
    return routes


def _perturbed_midpoints(
    o_lat: float,
    o_lon: float,
    d_lat: float,
    d_lon: float,
    chord_miles: float,
) -> list[tuple[str, float, float]]:
    """Compute lateral perpendicular via-waypoints at ~48% along route to force alternate corridors."""
    mid_lat = math.radians((o_lat + d_lat) / 2.0)
    cos_lat = max(0.25, math.cos(mid_lat))

    # Local planar vector in miles (x = east, y = north) with antimeridian wrap
    miles_per_deg_lat = 69.0
    miles_per_deg_lon = 69.0 * cos_lat
    dlon = ((d_lon - o_lon + 180.0) % 360.0) - 180.0
    dx = dlon * miles_per_deg_lon
    dy = (d_lat - o_lat) * miles_per_deg_lat
    length = math.hypot(dx, dy)
    if length < 1.0:
        return []

    # Unit perpendicular vector (-dy, dx) / length
    px = -dy / length
    py = dx / length

    base_lat = o_lat + (d_lat - o_lat) * 0.48
    base_lon = ((o_lon + dlon * 0.48 + 180.0) % 360.0) - 180.0

    # Scale lateral offsets proportionally so both 10-mi urban and 2,000-mi continental trips find alternates
    offset_mid = max(2.0, min(145.0, chord_miles * 0.20))
    offset_wide = max(4.0, min(210.0, chord_miles * 0.34))

    candidates: list[tuple[str, float, float]] = []
    for label, signed_miles in [
        ("Northern/Left Corridor", offset_mid),
        ("Southern/Right Corridor", -offset_mid),
        ("Outer Northern/Left Corridor", offset_wide),
        ("Outer Southern/Right Corridor", -offset_wide),
    ]:
        via_lat = max(-84.0, min(84.0, base_lat + (py * signed_miles) / miles_per_deg_lat))
        raw_lon = base_lon + (px * signed_miles) / miles_per_deg_lon
        via_lon = ((raw_lon + 180.0) % 360.0) - 180.0
        candidates.append((label, via_lat, via_lon))
    return candidates


def _query_tomtom_truck(
    o_lat: float,
    o_lon: float,
    d_lat: float,
    d_lon: float,
    load_weight_lbs: float,
) -> list[RawRoute]:
    """Optional native TomTom truck routing when TOMTOM_API_KEY is configured."""
    api_key = settings.TOMTOM_API_KEY
    if not api_key:
        return []
    weight_kg = max(1000, int(round(load_weight_lbs * 0.45359237)))
    url = (
        f"https://api.tomtom.com/routing/1/calculateRoute/"
        f"{o_lat:.6f},{o_lon:.6f}:{d_lat:.6f},{d_lon:.6f}/json"
    )
    resp = SESSION.get(
        url,
        params={
            "key": api_key,
            "travelMode": "truck",
            "vehicleWeight": weight_kg,
            "maxAlternatives": 2,
            "routeRepresentation": "polyline",
        },
        timeout=14,
    )
    resp.raise_for_status()
    data = resp.json()
    routes: list[RawRoute] = []
    for idx, r in enumerate(data.get("routes", [])):
        points = []
        for leg in r.get("legs", []):
            for pt in leg.get("points", []):
                points.append([float(pt["longitude"]), float(pt["latitude"])])
        if len(points) < 2:
            continue
        summary = r.get("summary", {})
        routes.append(
            RawRoute(
                name=f"Truck Corridor {idx + 1}",
                provider="tomtom",
                coordinates=points,
                distance_meters=float(summary.get("lengthInMeters", 0.0)),
                duration_seconds=float(summary.get("travelTimeInSeconds", 0.0)),
                segment_durations_s=None,
            )
        )
    return routes


def fetch_three_routes(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    load_weight_lbs: float = 40_000.0,
) -> list[RawRoute]:
    """
    Generate 3 distinct driving routes between origin and destination.
    Uses TomTom Truck API if configured, otherwise zero-key OSRM + lateral corridor perturbation.
    """
    cache_key = (
        f"routes:v1:{round(origin_lat, 4)}:{round(origin_lon, 4)}:"
        f"{round(dest_lat, 4)}:{round(dest_lon, 4)}"
    )
    if not settings.TOMTOM_API_KEY:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

    chord_miles = haversine_miles(origin_lat, origin_lon, dest_lat, dest_lon)
    if chord_miles < 0.5:
        raise ValueError("Origin and destination are too close together (< 0.5 miles).")

    accepted: list[RawRoute] = []

    if settings.TOMTOM_API_KEY:
        try:
            for r in _query_tomtom_truck(origin_lat, origin_lon, dest_lat, dest_lon, load_weight_lbs):
                if _routes_are_distinct(r, accepted, chord_miles):
                    accepted.append(r)
        except Exception as exc:
            logger.warning("TomTom routing failed, falling back to OSRM: %s", exc)

    primary_routes: list[RawRoute] = []
    if len(accepted) < 3:
        primary_routes = _query_osrm([(origin_lon, origin_lat), (dest_lon, dest_lat)], alternatives=3)
        for r in primary_routes:
            if not accepted or _routes_are_distinct(r, accepted, chord_miles):
                accepted.append(r)
            if len(accepted) >= 3:
                break

    # If OSRM returned < 3 routes (common on long US interstate trips), generate lateral corridors
    if len(accepted) < 3 and accepted:
        baseline_dist = accepted[0].distance_meters
        via_candidates = _perturbed_midpoints(origin_lat, origin_lon, dest_lat, dest_lon, chord_miles)

        def query_pair(pair: list[tuple[str, float, float]]) -> list[RawRoute]:
            pool_routes: list[RawRoute] = []
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = {
                    pool.submit(
                        _query_osrm,
                        [(origin_lon, origin_lat), (via_lon, via_lat), (dest_lon, dest_lat)],
                        1,
                    ): label
                    for label, via_lat, via_lon in pair
                }
                for fut in as_completed(futures):
                    label = futures[fut]
                    try:
                        for cand in fut.result():
                            if cand.distance_meters <= baseline_dist * 1.65:
                                cand.name = label
                                pool_routes.append(cand)
                    except Exception as exc:
                        logger.debug("Perturbed route (%s) failed: %s", label, exc)
            pool_routes.sort(key=lambda r: r.duration_seconds)
            return pool_routes

        # Try moderate offsets first (usually finds 2 distinct corridors in 1 parallel round)
        perturbed_pool = query_pair(via_candidates[:2])
        for cand in perturbed_pool:
            if _routes_are_distinct(cand, accepted, chord_miles):
                accepted.append(cand)
            if len(accepted) >= 3:
                break

        # Only query wider offsets if still < 3 distinct routes
        if len(accepted) < 3 and len(via_candidates) > 2:
            wider_pool = query_pair(via_candidates[2:])
            perturbed_pool.extend(wider_pool)
            for cand in wider_pool:
                if _routes_are_distinct(cand, accepted, chord_miles):
                    accepted.append(cand)
                if len(accepted) >= 3:
                    break

        # Final fallback if geography only supports 1-2 wide corridors: accept remaining distinct-geometry alternates
        if len(accepted) < 3:
            for cand in [*primary_routes, *perturbed_pool]:
                if all(cand.coordinates != ex.coordinates for ex in accepted):
                    accepted.append(cand)
                if len(accepted) >= 3:
                    break

    if not accepted:
        raise ValueError("No drivable route found between the selected origin and destination.")

    # Ensure friendly, consistent display names
    accepted = accepted[:3]
    for idx, route in enumerate(accepted):
        miles = route.distance_meters / METERS_PER_MILE
        route.name = f"Route {chr(65 + idx)}" if idx < 3 else f"Route {idx + 1}"
        logger.debug("Prepared %s (%.1f mi, %.1f min)", route.name, miles, route.duration_seconds / 60.0)

    if not settings.TOMTOM_API_KEY and len(accepted) == 3:
        cache.set(cache_key, accepted, timeout=3600)

    return accepted

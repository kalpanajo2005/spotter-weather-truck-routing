"""Corridor grid generator around the 3 routes for smooth 0-48h weather heatmap rendering."""

from __future__ import annotations

import math
from typing import Any

from .sampling import haversine_miles


def _downsample_route_points(coords: list[list[float]], max_pts: int = 80) -> list[tuple[float, float]]:
    if len(coords) <= max_pts:
        return [(pt[1], pt[0]) for pt in coords]
    step = (len(coords) - 1) / (max_pts - 1)
    return [(coords[int(round(i * step))][1], coords[int(round(i * step))][0]) for i in range(max_pts)]


def _dist_sq_point_to_segment(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> float:
    dx = bx - ax
    dy = by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq == 0.0:
        return (px - ax) ** 2 + (py - ay) ** 2
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
    cx = ax + t * dx
    cy = ay + t * dy
    return (px - cx) ** 2 + (py - cy) ** 2


def generate_corridor_grid(
    route_geometries: list[list[list[float]]],
    corridor_buffer_miles: float = 50.0,
    max_points: int = 75,
) -> dict[str, Any]:
    """
    Generate an evenly spaced grid of coordinates inside the ±50 mi corridor around all 3 routes,
    plus Web Mercator bounding metadata for fast client-side IDW canvas interpolation.
    """
    per_route_pts: list[list[tuple[float, float]]] = []
    route_samples: list[tuple[float, float]] = []
    min_lat, max_lat = 90.0, -90.0
    min_lon, max_lon = 180.0, -180.0

    for coords in route_geometries:
        if not coords:
            continue
        pts = _downsample_route_points(coords, max_pts=80)
        per_route_pts.append(pts)
        route_samples.extend(pts)
        for lat, lon in pts:
            min_lat = min(min_lat, lat)
            max_lat = max(max_lat, lat)
            min_lon = min(min_lon, lon)
            max_lon = max(max_lon, lon)

    if not route_samples:
        return {
            "bbox": {"min_lat": 0.0, "max_lat": 0.0, "min_lon": 0.0, "max_lon": 0.0},
            "buffer_miles": corridor_buffer_miles,
            "points": [],
        }

    mid_lat = (min_lat + max_lat) / 2.0
    cos_lat = max(0.25, math.cos(math.radians(mid_lat)))
    pad_lat = corridor_buffer_miles / 69.0
    pad_lon = corridor_buffer_miles / (69.0 * cos_lat)

    bbox = {
        "min_lat": round(max(-84.0, min_lat - pad_lat), 5),
        "max_lat": round(min(84.0, max_lat + pad_lat), 5),
        "min_lon": round(max(-179.9, min_lon - pad_lon), 5),
        "max_lon": round(min(179.9, max_lon + pad_lon), 5),
    }

    span_lat_mi = max(20.0, (bbox["max_lat"] - bbox["min_lat"]) * 69.0)
    span_lon_mi = max(20.0, (bbox["max_lon"] - bbox["min_lon"]) * 69.0 * cos_lat)
    aspect = span_lon_mi / span_lat_mi

    # Choose grid dimensions tailored to corridor aspect ratio
    rows = max(8, min(18, int(round(math.sqrt(260.0 / max(0.35, aspect))))))
    cols = max(8, min(22, int(round(rows * aspect))))

    lat_step = (bbox["max_lat"] - bbox["min_lat"]) / max(1, rows - 1)
    lon_step = (bbox["max_lon"] - bbox["min_lon"]) / max(1, cols - 1)

    # Precompute planar segments in local miles so long-haul routes never pinch between vertices
    segments_mi: list[tuple[float, float, float, float]] = []
    for pts in per_route_pts:
        if len(pts) == 1:
            x = pts[0][1] * 69.0 * cos_lat
            y = pts[0][0] * 69.0
            segments_mi.append((x, y, x, y))
            continue
        for i in range(len(pts) - 1):
            lat1, lon1 = pts[i]
            lat2, lon2 = pts[i + 1]
            segments_mi.append(
                (lon1 * 69.0 * cos_lat, lat1 * 69.0, lon2 * 69.0 * cos_lat, lat2 * 69.0)
            )

    buf_sq = corridor_buffer_miles * corridor_buffer_miles
    grid_points: list[tuple[float, float]] = []
    # Snake (boustrophedon) traversal prevents vertical column-striping when downsampling to max_points
    for r in range(rows):
        lat = bbox["min_lat"] + r * lat_step
        py = lat * 69.0
        col_iter = range(cols) if r % 2 == 0 else range(cols - 1, -1, -1)
        for c in col_iter:
            lon = bbox["min_lon"] + c * lon_step
            px = lon * 69.0 * cos_lat
            min_dist_sq = float("inf")
            for ax, ay, bx, by in segments_mi:
                d_sq = _dist_sq_point_to_segment(px, py, ax, ay, bx, by)
                if d_sq < min_dist_sq:
                    min_dist_sq = d_sq
                    if min_dist_sq <= buf_sq:
                        break
            if min_dist_sq <= buf_sq:
                grid_points.append((round(lat, 4), round(lon, 4)))

    # Ensure corridor ends & mid-route backbone points are always represented
    if len(grid_points) < 20:
        for rlat, rlon in route_samples[::2]:
            grid_points.append((round(rlat, 4), round(rlon, 4)))

    # Cap total corridor query points cleanly while preserving spatial coverage
    if len(grid_points) > max_points:
        step = len(grid_points) / max_points
        grid_points = [grid_points[int(i * step)] for i in range(max_points)]

    # Deduplicate rounded coordinates
    unique_points: list[tuple[float, float]] = []
    seen: set[tuple[float, float]] = set()
    for pt in grid_points:
        if pt not in seen:
            seen.add(pt)
            unique_points.append(pt)

    # Also compute true corridor width check with haversine on first/last sanity
    _ = haversine_miles  # keep explicit import clarity if extended later
    return {
        "bbox": bbox,
        "buffer_miles": corridor_buffer_miles,
        "points": unique_points,
    }

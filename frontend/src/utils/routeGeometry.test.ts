import { describe, expect, it } from 'vitest';
import type { Checkpoint, RouteOption } from '../types/routing';
import { interpolatePointOnRoute, sliceRouteRiskSegments } from './routeGeometry';

function makeCheckpoint(index: number, mile: number, lat: number, lon: number, elapsedSec: number, risk: 1 | 2 | 3 | 4 | 5): Checkpoint {
  return {
    index,
    mile,
    segment_miles: 50,
    lat,
    lon,
    elapsed_seconds: elapsedSec,
    eta_utc: '2026-12-16T12:00:00Z',
    wind_mph: 10,
    gust_mph: 15,
    rain_in_hr: 0,
    snow_in_hr: 0,
    temp_f: 45,
    weather_code: 0,
    base_wind_risk: risk,
    adjusted_wind_risk: risk,
    rain_risk: 1,
    snow_risk: 1,
    risk_level: risk,
    risk_label: 'Low',
    risk_slug: 'low',
    dominant_hazard: 'clear',
    load_rule_applied: false,
    load_rule_reason: null,
  };
}

describe('routeGeometry helpers', () => {
  const curvedRoute: RouteOption = {
    id: 'route-1',
    name: 'Route A',
    provider: 'osrm',
    rank: 1,
    is_recommended: true,
    recommendation_reason: 'Test',
    distance_miles: 138,
    duration_seconds: 7200,
    eta_arrival_utc: '2026-12-16T14:00:00Z',
    geometry: {
      type: 'LineString',
      // Pronounced northward curve at midpoint (-89, 41.0)
      coordinates: [
        [-90.0, 40.0],
        [-89.0, 41.0],
        [-88.0, 40.0],
      ],
    },
    checkpoints: [
      makeCheckpoint(0, 0, 40.0, -90.0, 0, 1),
      makeCheckpoint(1, 138, 40.0, -88.0, 7200, 3),
    ],
    risk_summary: {
      low_miles: 69,
      moderate_miles: 0,
      high_miles: 69,
      severe_miles: 0,
      no_travel_miles: 0,
      average_risk: 2,
      max_risk_level: 3,
      max_risk_label: 'High',
      load_escalations: 0,
      peak_wind_mph: 38,
      peak_rain_in_hr: 0,
      peak_snow_in_hr: 0,
    },
  };

  it('preserves intermediate highway vertices inside sliced risk segments', () => {
    const segs = sliceRouteRiskSegments(curvedRoute);
    expect(segs).toHaveLength(1);
    expect(segs[0].geometry.coordinates.length).toBeGreaterThanOrEqual(3);
    // Midpoint bend vertex [-89, 41] must be preserved on the sliced risk segment
    expect(segs[0].geometry.coordinates).toContainEqual([-89.0, 41.0]);
  });

  it('interpolates truck position along the curved polyline rather than a straight chord', () => {
    const pos = interpolatePointOnRoute(curvedRoute, 1); // halfway at 1h of 2h
    expect(pos).not.toBeNull();
    expect(pos!.coords[0]).toBeCloseTo(-89.0, 1);
    expect(pos!.coords[1]).toBeCloseTo(41.0, 1);
    expect(pos!.arrived).toBe(false);
  });
});

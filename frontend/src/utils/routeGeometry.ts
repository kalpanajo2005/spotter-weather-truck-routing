import type { Checkpoint, RiskLevelNum, RouteOption } from '../types/routing';
import { RISK_META } from './riskColors';

const EARTH_RADIUS_MILES = 3958.7613;

function haversineMiles(
  lat1: number,
  lon1: number,
  lat2: number,
  lon2: number
): number {
  const toRad = Math.PI / 180;
  const phi1 = lat1 * toRad;
  const phi2 = lat2 * toRad;
  const dphi = (lat2 - lat1) * toRad;
  const dlam = (lon2 - lon1) * toRad;
  const a =
    Math.sin(dphi / 2) ** 2 +
    Math.cos(phi1) * Math.cos(phi2) * Math.sin(dlam / 2) ** 2;
  return 2 * EARTH_RADIUS_MILES * Math.atan2(Math.sqrt(a), Math.sqrt(Math.max(0, 1 - a)));
}

function buildCumulativeMiles(coords: [number, number][]): number[] {
  const cum: number[] = [0];
  for (let i = 0; i < coords.length - 1; i++) {
    const [lon1, lat1] = coords[i];
    const [lon2, lat2] = coords[i + 1];
    cum.push(cum[i] + haversineMiles(lat1, lon1, lat2, lon2));
  }
  return cum;
}

function interpolateAlongPolyline(
  coords: [number, number][],
  cumMiles: number[],
  targetMile: number
): [number, number] {
  if (coords.length === 0) return [0, 0];
  if (coords.length === 1 || targetMile <= 0) return coords[0];
  const total = cumMiles[cumMiles.length - 1];
  if (targetMile >= total || total <= 0) return coords[coords.length - 1];

  let lo = 0;
  let hi = cumMiles.length - 2;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (cumMiles[mid] <= targetMile) lo = mid;
    else hi = mid - 1;
  }

  const startMi = cumMiles[lo];
  const endMi = cumMiles[lo + 1];
  const span = endMi - startMi;
  const frac = span > 1e-9 ? Math.min(1, Math.max(0, (targetMile - startMi) / span)) : 0;
  const [x1, y1] = coords[lo];
  const [x2, y2] = coords[lo + 1];
  return [x1 + (x2 - x1) * frac, y1 + (y2 - y1) * frac];
}

export function sliceRouteRiskSegments(
  route: RouteOption
): GeoJSON.Feature<GeoJSON.LineString>[] {
  const coords = route.geometry.coordinates;
  const cps = route.checkpoints;
  if (coords.length < 2 || cps.length < 2) return [];

  const rawCum = buildCumulativeMiles(coords);
  const rawTotal = rawCum[rawCum.length - 1];
  const cpTotal = cps[cps.length - 1].mile;
  const scale = rawTotal > 0 && cpTotal > 0 ? rawTotal / cpTotal : 1;

  const features: GeoJSON.Feature<GeoJSON.LineString>[] = [];

  for (let i = 0; i < cps.length - 1; i++) {
    const a: Checkpoint = cps[i];
    const b: Checkpoint = cps[i + 1];
    const startMi = a.mile * scale;
    const endMi = b.mile * scale;

    const segCoords: [number, number][] = [
      interpolateAlongPolyline(coords, rawCum, startMi),
    ];

    for (let v = 0; v < coords.length; v++) {
      if (rawCum[v] > startMi + 1e-6 && rawCum[v] < endMi - 1e-6) {
        segCoords.push(coords[v]);
      }
    }

    segCoords.push(interpolateAlongPolyline(coords, rawCum, endMi));

    const segRisk = Math.max(a.risk_level, b.risk_level) as RiskLevelNum;
    features.push({
      type: 'Feature',
      properties: {
        color: RISK_META[segRisk].color,
      },
      geometry: {
        type: 'LineString',
        coordinates: segCoords,
      },
    });
  }

  return features;
}

export interface TruckProgressSnapshot {
  coords: [number, number];
  mile: number;
  arrived: boolean;
}

export function interpolatePointOnRoute(
  route: RouteOption,
  hourOffset: number
): TruckProgressSnapshot | null {
  const coords = route.geometry.coordinates;
  const cps = route.checkpoints;
  if (coords.length === 0 || cps.length === 0) return null;

  const targetSec = Math.max(0, hourOffset * 3600);
  const lastCp = cps[cps.length - 1];

  if (targetSec <= 0) {
    return { coords: coords[0], mile: 0, arrived: false };
  }
  if (targetSec >= lastCp.elapsed_seconds) {
    return {
      coords: coords[coords.length - 1],
      mile: lastCp.mile,
      arrived: true,
    };
  }

  let targetMile = lastCp.mile;
  for (let i = 0; i < cps.length - 1; i++) {
    const a = cps[i];
    const b = cps[i + 1];
    if (targetSec >= a.elapsed_seconds && targetSec <= b.elapsed_seconds) {
      const span = Math.max(1, b.elapsed_seconds - a.elapsed_seconds);
      const frac = (targetSec - a.elapsed_seconds) / span;
      targetMile = a.mile + (b.mile - a.mile) * frac;
      break;
    }
  }

  const rawCum = buildCumulativeMiles(coords);
  const rawTotal = rawCum[rawCum.length - 1];
  const scale = rawTotal > 0 && lastCp.mile > 0 ? rawTotal / lastCp.mile : 1;

  return {
    coords: interpolateAlongPolyline(coords, rawCum, targetMile * scale),
    mile: Math.round(targetMile * 10) / 10,
    arrived: false,
  };
}

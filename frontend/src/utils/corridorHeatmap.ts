import type {
  CorridorHeatmapData,
  HeatmapMetric,
  RouteOption,
} from '../types/routing';
import { computeContinuousRiskScore } from './riskColors';

const GRID_W = 240;
const GRID_H = 160;
const DISPLAY_W = 480;
const DISPLAY_H = 320;
const K_NEIGHBORS = 6;

type RgbaStop = [number, [number, number, number, number]];

const METRIC_RAMPS: Record<HeatmapMetric, RgbaStop[]> = {
  risk: [
    [0.0, [22, 163, 74, 42]],    // calm clear green
    [0.24, [22, 163, 74, 96]],   // low
    [0.36, [217, 119, 6, 155]],  // moderate amber
    [0.58, [234, 88, 12, 185]],  // high orange
    [0.80, [220, 38, 38, 210]],  // severe red
    [0.95, [127, 29, 29, 232]],  // no travel deep crimson
    [1.0, [127, 29, 29, 240]],
  ],
  wind: [
    [0.0, [14, 116, 144, 32]],
    [0.35, [2, 132, 199, 120]],
    [0.58, [217, 119, 6, 175]],
    [0.78, [220, 38, 38, 210]],
    [1.0, [127, 29, 29, 235]],
  ],
  rain: [
    [0.0, [14, 165, 233, 0]],
    [0.06, [56, 189, 248, 115]],
    [0.23, [37, 99, 235, 170]],
    [0.50, [234, 88, 12, 200]],
    [0.90, [127, 29, 29, 232]],
    [1.0, [127, 29, 29, 240]],
  ],
  snow: [
    [0.0, [226, 232, 240, 0]],
    [0.06, [56, 189, 248, 115]],
    [0.28, [37, 99, 235, 168]],
    [0.62, [109, 40, 217, 205]],
    [0.94, [127, 29, 29, 235]],
    [1.0, [127, 29, 29, 240]],
  ],
};

function buildLut(stops: RgbaStop[]): Uint8ClampedArray {
  const lut = new Uint8ClampedArray(256 * 4);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let s0 = stops[0];
    let s1 = stops[stops.length - 1];
    for (let j = 0; j < stops.length - 1; j++) {
      if (t >= stops[j][0] && t <= stops[j + 1][0]) {
        s0 = stops[j];
        s1 = stops[j + 1];
        break;
      }
    }
    const span = Math.max(1e-6, s1[0] - s0[0]);
    const frac = Math.min(1, Math.max(0, (t - s0[0]) / span));
    const idx = i * 4;
    lut[idx] = Math.round(s0[1][0] + (s1[1][0] - s0[1][0]) * frac);
    lut[idx + 1] = Math.round(s0[1][1] + (s1[1][1] - s0[1][1]) * frac);
    lut[idx + 2] = Math.round(s0[1][2] + (s1[1][2] - s0[1][2]) * frac);
    lut[idx + 3] = Math.round(s0[1][3] + (s1[1][3] - s0[1][3]) * frac);
  }
  return lut;
}

const LUT_CACHE: Record<HeatmapMetric, Uint8ClampedArray> = {
  risk: buildLut(METRIC_RAMPS.risk),
  wind: buildLut(METRIC_RAMPS.wind),
  rain: buildLut(METRIC_RAMPS.rain),
  snow: buildLut(METRIC_RAMPS.snow),
};

function latToMercatorY(latDeg: number): number {
  const clamped = Math.max(-85, Math.min(85, latDeg));
  const sin = Math.sin((clamped * Math.PI) / 180);
  return 0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI);
}

function mercatorYToLat(y: number): number {
  const n = Math.PI - 2 * Math.PI * y;
  return (180 / Math.PI) * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)));
}

function distSqPointToSegment(
  px: number,
  py: number,
  ax: number,
  ay: number,
  bx: number,
  by: number
): number {
  const dx = bx - ax;
  const dy = by - ay;
  const lenSq = dx * dx + dy * dy;
  if (lenSq === 0) return (px - ax) ** 2 + (py - ay) ** 2;
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq));
  const cx = ax + t * dx;
  const cy = ay + t * dy;
  return (px - cx) ** 2 + (py - cy) ** 2;
}

export interface CorridorHeatmapEngine {
  canvas: HTMLCanvasElement;
  coordinates: [[number, number], [number, number], [number, number], [number, number]];
  renderFrame: (
    hourIdx: number,
    metric: HeatmapMetric,
    loadWeightLbs: number
  ) => HTMLCanvasElement;
}

export function buildCorridorHeatmapEngine(
  routes: RouteOption[],
  heatmap: CorridorHeatmapData
): CorridorHeatmapEngine {
  const { min_lat, max_lat, min_lon, max_lon } = heatmap.bbox;
  const mercTop = latToMercatorY(max_lat);
  const mercBottom = latToMercatorY(min_lat);
  const mercHeight = Math.max(1e-6, mercBottom - mercTop);
  const lonWidth = Math.max(1e-6, max_lon - min_lon);

  const midLat = (min_lat + max_lat) / 2;
  const milesPerDegLon = 69.0 * Math.max(0.25, Math.cos((midLat * Math.PI) / 180));
  const milesPerDegLat = 69.0;

  // Build simplified route segments in planar miles for fast corridor mask testing
  const segments: Array<[number, number, number, number]> = [];
  for (const r of routes) {
    const coords = r.geometry.coordinates;
    if (coords.length === 0) continue;
    const step = Math.max(1, Math.floor(coords.length / 70));
    let prev = coords[0];
    for (let i = step; i < coords.length; i += step) {
      const curr = coords[i];
      segments.push([
        prev[0] * milesPerDegLon,
        prev[1] * milesPerDegLat,
        curr[0] * milesPerDegLon,
        curr[1] * milesPerDegLat,
      ]);
      prev = curr;
    }
    const last = coords[coords.length - 1];
    if (prev !== last) {
      segments.push([
        prev[0] * milesPerDegLon,
        prev[1] * milesPerDegLat,
        last[0] * milesPerDegLon,
        last[1] * milesPerDegLat,
      ]);
    }
  }

  const pts = heatmap.points;
  const nPts = pts.length;
  const ptX = new Float32Array(nPts);
  const ptY = new Float32Array(nPts);
  for (let i = 0; i < nPts; i++) {
    ptX[i] = pts[i].lon * milesPerDegLon;
    ptY[i] = pts[i].lat * milesPerDegLat;
  }

  const maxCorridorMi = heatmap.buffer_miles || 50;
  const featherStartMi = maxCorridorMi * 0.62;
  const maxCorridorSq = maxCorridorMi * maxCorridorMi;

  const activePixels: number[] = [];
  const activeAlpha: number[] = [];
  const k = Math.min(K_NEIGHBORS, Math.max(1, nPts));

  // Pre-allocate temporary arrays for K-nearest search
  const topDists = new Float32Array(k);
  const topIdxs = new Int16Array(k);

  const packedIdxs: number[] = [];
  const packedWeights: number[] = [];

  for (let py = 0; py < GRID_H; py++) {
    const mercY = mercTop + ((py + 0.5) / GRID_H) * mercHeight;
    const lat = mercatorYToLat(mercY);
    const yMi = lat * milesPerDegLat;

    for (let px = 0; px < GRID_W; px++) {
      const lon = min_lon + ((px + 0.5) / GRID_W) * lonWidth;
      const xMi = lon * milesPerDegLon;

      let minSegSq = Infinity;
      for (let s = 0; s < segments.length; s++) {
        const seg = segments[s];
        const dSq = distSqPointToSegment(xMi, yMi, seg[0], seg[1], seg[2], seg[3]);
        if (dSq < minSegSq) {
          minSegSq = dSq;
          if (minSegSq <= featherStartMi * featherStartMi) break;
        }
      }

      if (minSegSq > maxCorridorSq || nPts === 0) continue;

      const distMi = Math.sqrt(minSegSq);
      const feather =
        distMi <= featherStartMi
          ? 1.0
          : Math.max(0.0, 1.0 - (distMi - featherStartMi) / (maxCorridorMi - featherStartMi));

      // Find K nearest weather corridor grid points
      topDists.fill(Infinity);
      topIdxs.fill(0);
      for (let j = 0; j < nPts; j++) {
        const dSq = (xMi - ptX[j]) ** 2 + (yMi - ptY[j]) ** 2;
        if (dSq < topDists[k - 1]) {
          let insertAt = k - 1;
          while (insertAt > 0 && dSq < topDists[insertAt - 1]) {
            topDists[insertAt] = topDists[insertAt - 1];
            topIdxs[insertAt] = topIdxs[insertAt - 1];
            insertAt--;
          }
          topDists[insertAt] = dSq;
          topIdxs[insertAt] = j;
        }
      }

      let wSum = 0;
      const baseOffset = packedIdxs.length;
      for (let m = 0; m < k; m++) {
        const w = 1.0 / (topDists[m] + 18.0); // soft IDW smoothing radius ~4.2 mi
        packedIdxs.push(topIdxs[m]);
        packedWeights.push(w);
        wSum += w;
      }
      for (let m = 0; m < k; m++) {
        packedWeights[baseOffset + m] /= wSum;
      }

      activePixels.push(py * GRID_W + px);
      activeAlpha.push(feather);
    }
  }

  const pixelIndices = new Int32Array(activePixels);
  const pixelAlphas = new Float32Array(activeAlpha);
  const neighborIdxs = new Int16Array(packedIdxs);
  const neighborWeights = new Float32Array(packedWeights);
  const pointScalars = new Float32Array(nPts);

  const offscreen = document.createElement('canvas');
  offscreen.width = GRID_W;
  offscreen.height = GRID_H;
  const offCtx = offscreen.getContext('2d')!;
  const imgData = offCtx.createImageData(GRID_W, GRID_H);
  const rgba = imgData.data;

  const displayCanvas = document.createElement('canvas');
  displayCanvas.width = DISPLAY_W;
  displayCanvas.height = DISPLAY_H;
  const displayCtx = displayCanvas.getContext('2d')!;
  displayCtx.imageSmoothingEnabled = true;
  displayCtx.imageSmoothingQuality = 'high';

  const renderFrame = (
    hourIdx: number,
    metric: HeatmapMetric,
    loadWeightLbs: number
  ): HTMLCanvasElement => {
    const clampedHour = Math.max(0, Math.min(heatmap.hours - 1, Math.round(hourIdx)));
    const lut = LUT_CACHE[metric];

    for (let j = 0; j < nPts; j++) {
      const p = pts[j];
      const w = p.wind[clampedHour] ?? 0;
      const r = p.rain[clampedHour] ?? 0;
      const s = p.snow[clampedHour] ?? 0;

      if (metric === 'risk') {
        pointScalars[j] = computeContinuousRiskScore(w, r, s, loadWeightLbs);
      } else if (metric === 'wind') {
        pointScalars[j] = Math.min(1, Math.max(0, w / 58));
      } else if (metric === 'rain') {
        pointScalars[j] = Math.min(1, Math.max(0, r / 1.05));
      } else {
        pointScalars[j] = Math.min(1, Math.max(0, s / 3.1));
      }
    }

    rgba.fill(0);
    const activeCount = pixelIndices.length;
    for (let a = 0; a < activeCount; a++) {
      const nOffset = a * k;
      let val = 0;
      for (let m = 0; m < k; m++) {
        val += neighborWeights[nOffset + m] * pointScalars[neighborIdxs[nOffset + m]];
      }
      const lutIdx = Math.min(255, Math.max(0, Math.round(val * 255))) * 4;
      const pOffset = pixelIndices[a] * 4;
      rgba[pOffset] = lut[lutIdx];
      rgba[pOffset + 1] = lut[lutIdx + 1];
      rgba[pOffset + 2] = lut[lutIdx + 2];
      rgba[pOffset + 3] = Math.round(lut[lutIdx + 3] * pixelAlphas[a]);
    }

    offCtx.putImageData(imgData, 0, 0);
    displayCtx.clearRect(0, 0, DISPLAY_W, DISPLAY_H);
    displayCtx.drawImage(offscreen, 0, 0, DISPLAY_W, DISPLAY_H);
    return displayCanvas;
  };

  return {
    canvas: displayCanvas,
    coordinates: [
      [min_lon, max_lat],
      [max_lon, max_lat],
      [max_lon, min_lat],
      [min_lon, min_lat],
    ],
    renderFrame,
  };
}

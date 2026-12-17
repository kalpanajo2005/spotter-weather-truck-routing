import type { RiskLevelNum, RiskSlug } from '../types/routing';

export interface RiskMeta {
  level: RiskLevelNum;
  slug: RiskSlug;
  label: string;
  color: string;
  bgClass: string;
  textClass: string;
  borderClass: string;
}

export const RISK_META: Record<RiskLevelNum, RiskMeta> = {
  1: {
    level: 1,
    slug: 'low',
    label: 'Low',
    color: '#16a34a', // green-600
    bgClass: 'bg-emerald-50',
    textClass: 'text-emerald-800',
    borderClass: 'border-emerald-200',
  },
  2: {
    level: 2,
    slug: 'moderate',
    label: 'Moderate',
    color: '#d97706', // amber-600
    bgClass: 'bg-amber-50',
    textClass: 'text-amber-800',
    borderClass: 'border-amber-200',
  },
  3: {
    level: 3,
    slug: 'high',
    label: 'High',
    color: '#ea580c', // orange-600
    bgClass: 'bg-orange-50',
    textClass: 'text-orange-800',
    borderClass: 'border-orange-200',
  },
  4: {
    level: 4,
    slug: 'severe',
    label: 'Severe',
    color: '#dc2626', // red-600
    bgClass: 'bg-red-50',
    textClass: 'text-red-800',
    borderClass: 'border-red-200',
  },
  5: {
    level: 5,
    slug: 'no_travel',
    label: 'No Travel',
    color: '#7f1d1d', // red-900 (authoritative DOT halt crimson)
    bgClass: 'bg-rose-100',
    textClass: 'text-rose-950',
    borderClass: 'border-rose-300',
  },
};

export const ROUTE_SERIES_COLORS = ['#0a3642', '#2563eb', '#64748b'] as const;

/**
 * Compute continuous [0, 1] risk intensity matching the exact PDF weather & load rules
 * for smooth heatmap gradient rendering.
 */
export function computeContinuousRiskScore(
  windMph: number,
  rainInHr: number,
  snowInHr: number,
  loadWeightLbs: number
): number {
  let windScore: number;
  if (windMph >= 55) {
    windScore = 1.0;
  } else if (windMph >= 45) {
    windScore = loadWeightLbs > 30_000 ? 0.96 : 0.78 + ((windMph - 45) / 10) * 0.14;
  } else if (windMph >= 35) {
    windScore =
      loadWeightLbs > 40_000
        ? 0.78 + ((windMph - 35) / 10) * 0.12
        : 0.54 + ((windMph - 35) / 10) * 0.18;
  } else if (windMph >= 25) {
    windScore = 0.30 + ((windMph - 25) / 10) * 0.20;
  } else {
    windScore = (Math.max(0, windMph) / 25) * 0.22;
  }

  let rainScore: number;
  if (rainInHr > 1.0) {
    rainScore = 1.0;
  } else if (rainInHr >= 0.5) {
    rainScore = 0.78 + ((rainInHr - 0.5) / 0.5) * 0.14;
  } else if (rainInHr >= 0.25) {
    rainScore = 0.54 + ((rainInHr - 0.25) / 0.25) * 0.18;
  } else if (rainInHr >= 0.1) {
    rainScore = 0.30 + ((rainInHr - 0.1) / 0.15) * 0.20;
  } else {
    rainScore = (Math.max(0, rainInHr) / 0.1) * 0.22;
  }

  let snowScore: number;
  if (snowInHr > 3.0) {
    snowScore = 1.0;
  } else if (snowInHr >= 2.0) {
    snowScore = 0.78 + (snowInHr - 2.0) * 0.14;
  } else if (snowInHr >= 1.0) {
    snowScore = 0.54 + (snowInHr - 1.0) * 0.18;
  } else if (snowInHr >= 0.5) {
    snowScore = 0.30 + ((snowInHr - 0.5) / 0.5) * 0.20;
  } else {
    snowScore = (Math.max(0, snowInHr) / 0.5) * 0.22;
  }

  return Math.min(1.0, Math.max(windScore, rainScore, snowScore));
}

import { describe, expect, it } from 'vitest';
import { computeContinuousRiskScore } from './riskColors';

describe('computeContinuousRiskScore', () => {
  it('maps low conditions below 0.25', () => {
    expect(computeContinuousRiskScore(10, 0, 0, 20_000)).toBeLessThan(0.25);
  });

  it('escalates 48 mph wind with >30,000 lb load to No Travel score (>= 0.95)', () => {
    const light = computeContinuousRiskScore(48, 0, 0, 25_000);
    const heavy = computeContinuousRiskScore(48, 0, 0, 35_000);
    expect(light).toBeGreaterThanOrEqual(0.75);
    expect(light).toBeLessThan(0.95);
    expect(heavy).toBeGreaterThanOrEqual(0.95);
  });

  it('escalates 40 mph wind with >40,000 lb load to Severe score (>= 0.75)', () => {
    const mid = computeContinuousRiskScore(40, 0, 0, 35_000);
    const maxLoad = computeContinuousRiskScore(40, 0, 0, 45_000);
    expect(mid).toBeLessThan(0.75);
    expect(maxLoad).toBeGreaterThanOrEqual(0.75);
  });

  it('reflects extreme rain and snow thresholds', () => {
    expect(computeContinuousRiskScore(5, 1.2, 0, 10_000)).toBe(1.0);
    expect(computeContinuousRiskScore(5, 0, 3.5, 10_000)).toBe(1.0);
  });
});

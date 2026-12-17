import React, { useState } from 'react';
import type { Checkpoint, RouteOption } from '../../types/routing';
import { formatTimeOnly } from '../../utils/formatters';
import { RISK_META } from '../../utils/riskColors';

type ProfileMetric = 'wind' | 'rain' | 'snow';

interface RouteWeatherProfileProps {
  route: RouteOption;
  loadWeightLbs: number;
  onSelectCheckpoint: (routeId: string, checkpoint: Checkpoint) => void;
}

export const RouteWeatherProfile: React.FC<RouteWeatherProfileProps> = ({
  route,
  loadWeightLbs,
  onSelectCheckpoint,
}) => {
  const [metric, setMetric] = useState<ProfileMetric>('wind');
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const cps = route.checkpoints;
  if (cps.length < 2) return null;

  const width = 340;
  const height = 108;
  const padL = 28;
  const padR = 10;
  const padT = 10;
  const padB = 22;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const totalMiles = Math.max(1, cps[cps.length - 1].mile);

  const getValue = (cp: Checkpoint) => {
    if (metric === 'wind') return cp.wind_mph;
    if (metric === 'rain') return cp.rain_in_hr;
    return cp.snow_in_hr;
  };

  const maxObserved = Math.max(...cps.map(getValue));
  const yMax =
    metric === 'wind'
      ? Math.max(60, Math.ceil(maxObserved / 10) * 10)
      : metric === 'rain'
        ? Math.max(0.6, Math.ceil(maxObserved * 4) / 4)
        : Math.max(1.5, Math.ceil(maxObserved));

  const xOf = (mile: number) => padL + (mile / totalMiles) * plotW;
  const yOf = (val: number) => padT + plotH - Math.min(1, Math.max(0, val / yMax)) * plotH;

  const linePoints = cps.map((cp) => `${xOf(cp.mile).toFixed(1)},${yOf(getValue(cp)).toFixed(1)}`).join(' ');
  const areaPoints = `${xOf(cps[0].mile).toFixed(1)},${(padT + plotH).toFixed(1)} ${linePoints} ${xOf(cps[cps.length - 1].mile).toFixed(1)},${(padT + plotH).toFixed(1)}`;

  const thresholdGuides =
    metric === 'wind'
      ? [
          {
            val: loadWeightLbs > 30_000 ? 45 : 55,
            label: loadWeightLbs > 30_000 ? '45 mph No Travel (>30k)' : '55 mph No Travel',
            color: '#991b1b',
          },
          ...(loadWeightLbs > 40_000
            ? [{ val: 35, label: '35 mph Severe (>40k)', color: '#dc2626' }]
            : []),
        ]
      : metric === 'rain'
        ? [{ val: 0.5, label: '0.50 in/hr Severe', color: '#dc2626' }]
        : [{ val: 1.0, label: '1.0 in/hr High', color: '#ea580c' }];

  const hoveredCp = hoveredIdx !== null ? cps[hoveredIdx] ?? null : null;

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold text-slate-900">
            Milepost Hazard Profile · {route.name}
          </h3>
          <p className="text-[11px] text-slate-500">
            {hoveredCp
              ? `Mile ${hoveredCp.mile.toFixed(0)} (${formatTimeOnly(hoveredCp.eta_utc)}) · ${hoveredCp.wind_mph} mph · ${hoveredCp.rain_in_hr.toFixed(2)} in rain · ${hoveredCp.snow_in_hr.toFixed(2)} in snow`
              : 'Click any point to inspect checkpoint on map'}
          </p>
        </div>

        <div className="flex rounded-md border border-slate-200 bg-slate-100 p-0.5 text-[11px]">
          {(['wind', 'rain', 'snow'] as ProfileMetric[]).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => setMetric(m)}
              className={`rounded px-2 py-0.5 font-medium capitalize transition ${
                metric === m
                  ? 'bg-white text-[#0a3642] shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {m}
            </button>
          ))}
        </div>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full overflow-visible select-none"
        role="img"
        aria-label="Route checkpoint hazard profile chart"
      >
        {/* Horizontal Grid & Threshold Guides */}
        <line
          x1={padL}
          y1={padT + plotH}
          x2={padL + plotW}
          y2={padT + plotH}
          stroke="#cbd5e1"
          strokeWidth={1}
        />
        <text x={padL - 4} y={padT + 8} textAnchor="end" fontSize="9" fill="#64748b">
          {metric === 'wind' ? `${yMax}` : yMax.toFixed(1)}
        </text>
        <text x={padL - 4} y={padT + plotH} textAnchor="end" fontSize="9" fill="#64748b">
          0
        </text>

        {thresholdGuides.map((g) => {
          const gy = yOf(g.val);
          return (
            <g key={g.label}>
              <line
                x1={padL}
                y1={gy}
                x2={padL + plotW}
                y2={gy}
                stroke={g.color}
                strokeWidth={1}
                strokeDasharray="3 3"
                opacity={0.65}
              />
              <text
                x={padL + plotW}
                y={Math.max(padT + 8, gy - 2)}
                textAnchor="end"
                fontSize="8.5"
                fill={g.color}
              >
                {g.label}
              </text>
            </g>
          );
        })}

        {/* Area & Curve */}
        <polygon points={areaPoints} fill="#0a3642" fillOpacity={0.08} />
        <polyline
          fill="none"
          stroke="#0a3642"
          strokeWidth={1.8}
          strokeLinejoin="round"
          points={linePoints}
        />

        {/* Interactive Checkpoint Dots */}
        {cps.map((cp, idx) => {
          const cx = xOf(cp.mile);
          const cy = yOf(getValue(cp));
          const color = RISK_META[cp.risk_level].color;
          const isHovered = hoveredIdx === idx;
          return (
            <g key={cp.index}>
              <circle
                cx={cx}
                cy={cy}
                r={isHovered ? 5 : cps.length > 45 ? 2.5 : 3.4}
                fill={color}
                stroke="#ffffff"
                strokeWidth={1}
                pointerEvents="none"
              />
              <circle
                cx={cx}
                cy={cy}
                r={7}
                fill="transparent"
                className="cursor-pointer"
                onMouseEnter={() => setHoveredIdx(idx)}
                onMouseLeave={() => setHoveredIdx(null)}
                onClick={() => onSelectCheckpoint(route.id, cp)}
              />
            </g>
          );
        })}

        {/* X-Axis Mile Labels */}
        <text x={padL} y={height - 4} textAnchor="start" fontSize="9" fill="#64748b">
          Mi 0
        </text>
        <text
          x={padL + plotW / 2}
          y={height - 4}
          textAnchor="middle"
          fontSize="9"
          fill="#64748b"
        >
          Mi {Math.round(totalMiles / 2)}
        </text>
        <text x={padL + plotW} y={height - 4} textAnchor="end" fontSize="9" fill="#64748b">
          Mi {Math.round(totalMiles)}
        </text>
      </svg>
    </div>
  );
};

import React from 'react';
import {
  CloudRain,
  CloudSnow,
  Eye,
  EyeOff,
  Gauge,
  Pause,
  Play,
  Wind,
} from 'lucide-react';
import type { HeatmapMetric } from '../../types/routing';
import { formatEtaShort } from '../../utils/formatters';

interface ForecastSliderBarProps {
  sliderHour: number;
  maxHours: number;
  timestampsUtc: string[];
  tripDurationHours: number;
  truckMile: number | null;
  truckArrived: boolean;
  metric: HeatmapMetric;
  heatmapVisible: boolean;
  opacity: number;
  isPlaying: boolean;
  onHourChange: (hour: number) => void;
  onMetricChange: (metric: HeatmapMetric) => void;
  onToggleVisible: () => void;
  onOpacityChange: (opacity: number) => void;
  onTogglePlay: () => void;
}

const METRIC_OPTIONS: Array<{
  id: HeatmapMetric;
  label: string;
  icon: React.ReactNode;
}> = [
  { id: 'risk', label: 'Overall Risk', icon: <Gauge className="h-3.5 w-3.5" /> },
  { id: 'wind', label: 'Wind', icon: <Wind className="h-3.5 w-3.5" /> },
  { id: 'rain', label: 'Rain', icon: <CloudRain className="h-3.5 w-3.5" /> },
  { id: 'snow', label: 'Snow', icon: <CloudSnow className="h-3.5 w-3.5" /> },
];

const METRIC_LEGENDS: Record<
  HeatmapMetric,
  { gradient: string; ticks: string[] }
> = {
  risk: {
    gradient:
      'linear-gradient(90deg, #16a34a 0%, #d97706 32%, #ea580c 58%, #dc2626 80%, #7f1d1d 100%)',
    ticks: ['Low', 'Moderate', 'High', 'Severe', 'No Travel'],
  },
  wind: {
    gradient:
      'linear-gradient(90deg, #0e7490 0%, #0284c7 38%, #d97706 58%, #dc2626 78%, #7f1d1d 100%)',
    ticks: ['<25', '25–34', '35–44', '45–54', '≥55 mph'],
  },
  rain: {
    gradient:
      'linear-gradient(90deg, #38bdf8 0%, #2563eb 30%, #ea580c 62%, #7f1d1d 100%)',
    ticks: ['<0.10', '0.10–0.25', '0.25–0.50', '0.50–1.00', '>1.00 in/hr'],
  },
  snow: {
    gradient:
      'linear-gradient(90deg, #38bdf8 0%, #2563eb 35%, #6d28d9 68%, #7f1d1d 100%)',
    ticks: ['<0.5', '0.5–1.0', '1.0–2.0', '2.0–3.0', '>3.0 in/hr'],
  },
};

export const ForecastSliderBar: React.FC<ForecastSliderBarProps> = ({
  sliderHour,
  maxHours,
  timestampsUtc,
  tripDurationHours,
  truckMile,
  truckArrived,
  metric,
  heatmapVisible,
  opacity,
  isPlaying,
  onHourChange,
  onMetricChange,
  onToggleVisible,
  onOpacityChange,
  onTogglePlay,
}) => {
  const maxIdx = Math.max(1, maxHours - 1);
  const currentTs = timestampsUtc[sliderHour] || '';
  const tripWindowPct = Math.min(100, Math.max(0, (tripDurationHours / maxIdx) * 100));
  const thumbPct = Math.min(100, Math.max(0, (sliderHour / maxIdx) * 100));
  const legend = METRIC_LEGENDS[metric];

  return (
    <div className="pointer-events-auto mx-auto w-full max-w-3xl rounded-xl border border-slate-200 bg-white/95 px-4 py-3 text-slate-900 shadow-lg">
      {/* Top Row: Metric Selector & Layer Visibility */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-0.5 rounded-lg border border-slate-200 bg-slate-100 p-0.5">
          {METRIC_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => onMetricChange(opt.id)}
              className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                metric === opt.id
                  ? 'bg-[#0a3642] text-white shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {opt.icon}
              {opt.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-3">
          <div className="hidden items-center gap-2 sm:flex">
            <span className="text-[11px] text-slate-500">Opacity</span>
            <input
              type="range"
              min={0.2}
              max={0.95}
              step={0.05}
              value={opacity}
              onChange={(e) => onOpacityChange(Number(e.target.value))}
              aria-label="Heatmap opacity"
              className="h-1.5 w-16 accent-[#0a3642]"
            />
          </div>

          <button
            type="button"
            onClick={onToggleVisible}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
              heatmapVisible
                ? 'border-[#0a3642]/30 bg-teal-50 text-[#0a3642]'
                : 'border-slate-300 bg-white text-slate-500 hover:text-slate-800'
            }`}
          >
            {heatmapVisible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
            Heatmap
          </button>
        </div>
      </div>

      {/* Middle Row: Play/Pause + 0-48h Scrubber */}
      <div className="mt-2.5 flex items-center gap-3">
        <button
          type="button"
          onClick={onTogglePlay}
          title={isPlaying ? 'Pause forecast playback' : 'Play 48-hour forecast'}
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#0a3642] text-white transition hover:bg-[#0d4656]"
        >
          {isPlaying ? <Pause className="h-4 w-4" /> : <Play className="ml-0.5 h-4 w-4" />}
        </button>

        <div className="relative flex-1">
          <div className="relative flex h-6 items-center">
            <div className="pointer-events-none absolute inset-x-0 h-1.5 overflow-hidden rounded-full bg-slate-200">
              <div
                title="Estimated trip duration window"
                className="h-full bg-emerald-500/35"
                style={{ width: `${tripWindowPct}%` }}
              />
              <div
                className="absolute inset-y-0 left-0 bg-[#0a3642]/75"
                style={{ width: `${thumbPct}%` }}
              />
            </div>
            <input
              type="range"
              min={0}
              max={maxIdx}
              step={1}
              value={sliderHour}
              onChange={(e) => onHourChange(Number(e.target.value))}
              aria-label="0 to 48 hour forecast slider"
              className="forecast-slider relative z-10 w-full"
            />
          </div>

          <div className="mt-0.5 flex items-center justify-between text-[11px]">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono-tabular rounded bg-slate-100 px-1.5 py-0.5 font-semibold text-[#0a3642]">
                +{sliderHour} hrs
              </span>
              <span className="font-medium text-slate-700">{formatEtaShort(currentTs)}</span>
              {truckMile !== null && (
                <span className="font-mono-tabular rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 ring-1 ring-amber-200">
                  {truckArrived ? `Arrived (${truckMile.toFixed(0)} mi)` : `Est. Truck: Mile ${truckMile.toFixed(0)}`}
                </span>
              )}
            </div>
            <div className="flex items-center gap-3 text-slate-500">
              <span className="hidden items-center gap-1.5 sm:inline-flex">
                <span className="h-2 w-3 rounded-xs bg-emerald-500/45" />
                Trip window ({Math.round(tripDurationHours)}h)
              </span>
              <span className="font-mono-tabular">0–48h</span>
            </div>
          </div>
        </div>
      </div>

      {/* Bottom Row: Dynamic Threshold Scale */}
      <div className="mt-2.5 flex flex-col gap-1 border-t border-slate-100 pt-2">
        <div
          className="h-1.5 w-full rounded-full"
          style={{ background: legend.gradient }}
        />
        <div className="font-mono-tabular flex justify-between text-[10px] text-slate-500">
          {legend.ticks.map((tick) => (
            <span key={tick}>{tick}</span>
          ))}
        </div>
      </div>
    </div>
  );
};

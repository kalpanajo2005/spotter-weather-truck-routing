import React, { useEffect, useState } from 'react';
import { ArrowUpDown, Navigation } from 'lucide-react';
import type { GeoLocation, SamplingInterval, WeatherMode } from '../../types/routing';
import { toLocalDateTimeInputValue } from '../../utils/formatters';
import { LocationAutocomplete } from './LocationAutocomplete';

export interface CorridorPreset {
  label: string;
  origin: GeoLocation;
  destination: GeoLocation;
}

export const CORRIDOR_PRESETS: CorridorPreset[] = [
  {
    label: 'Chicago → Denver',
    origin: { label: 'Chicago, Illinois, United States', lat: 41.8781, lon: -87.6298 },
    destination: { label: 'Denver, Colorado, United States', lat: 39.7392, lon: -104.9903 },
  },
  {
    label: 'Seattle → Salt Lake',
    origin: { label: 'Seattle, Washington, United States', lat: 47.6062, lon: -122.3321 },
    destination: { label: 'Salt Lake City, Utah, United States', lat: 40.7608, lon: -111.891 },
  },
  {
    label: 'Dallas → Atlanta',
    origin: { label: 'Dallas, Texas, United States', lat: 32.7767, lon: -96.797 },
    destination: { label: 'Atlanta, Georgia, United States', lat: 33.749, lon: -84.388 },
  },
];

interface DispatchFormProps {
  originText: string;
  originLoc: GeoLocation | null;
  destText: string;
  destLoc: GeoLocation | null;
  departureLocal: string;
  loadWeightLbs: number;
  intervalMiles: SamplingInterval;
  hosEnabled: boolean;
  weatherMode: WeatherMode;
  loading: boolean;
  hasPendingEdits: boolean;
  onOriginTextChange: (t: string) => void;
  onOriginSelect: (loc: GeoLocation | null) => void;
  onDestTextChange: (t: string) => void;
  onDestSelect: (loc: GeoLocation | null) => void;
  onSwap: () => void;
  onDepartureChange: (val: string) => void;
  onLoadWeightChange: (lbs: number) => void;
  onApplyLoadPreset: (lbs: number) => void;
  onIntervalChange: (interval: SamplingInterval) => void;
  onHosToggle: (enabled: boolean) => void;
  onWeatherModeChange: (mode: WeatherMode) => void;
  onApplyPreset: (preset: CorridorPreset) => void;
  onSubmit: (e: React.FormEvent) => void;
}

export const DispatchForm: React.FC<DispatchFormProps> = ({
  originText,
  originLoc,
  destText,
  destLoc,
  departureLocal,
  loadWeightLbs,
  intervalMiles,
  hosEnabled,
  weatherMode,
  loading,
  hasPendingEdits,
  onOriginTextChange,
  onOriginSelect,
  onDestTextChange,
  onDestSelect,
  onSwap,
  onDepartureChange,
  onLoadWeightChange,
  onApplyLoadPreset,
  onIntervalChange,
  onHosToggle,
  onWeatherModeChange,
  onApplyPreset,
  onSubmit,
}) => {
  const [weightDraft, setWeightDraft] = useState(() => String(loadWeightLbs));

  useEffect(() => {
    setWeightDraft(String(loadWeightLbs));
  }, [loadWeightLbs]);

  const over40k = loadWeightLbs > 40_000;
  const over30k = loadWeightLbs > 30_000;

  return (
    <form onSubmit={onSubmit} className="space-y-4 border-b border-slate-200 bg-white p-4">
      {/* Origin & Destination with Swap */}
      <div className="relative space-y-2.5">
        <LocationAutocomplete
          label="Origin"
          placeholder="City, address, or coordinates"
          value={originLoc}
          text={originText}
          accentColor="#0a3642"
          onTextChange={onOriginTextChange}
          onSelect={onOriginSelect}
        />

        <button
          type="button"
          onClick={onSwap}
          title="Swap origin and destination"
          className="absolute top-[49px] right-2.5 z-10 flex h-7 w-7 items-center justify-center rounded-full border border-slate-300 bg-white text-slate-600 shadow-xs transition hover:border-[#0a3642] hover:text-[#0a3642]"
        >
          <ArrowUpDown className="h-3.5 w-3.5" />
        </button>

        <LocationAutocomplete
          label="Destination"
          placeholder="City, address, or coordinates"
          value={destLoc}
          text={destText}
          accentColor="#dc2626"
          onTextChange={onDestTextChange}
          onSelect={onDestSelect}
        />

        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 pt-0.5 text-[11px] text-slate-500">
          <span>Quick routes:</span>
          {CORRIDOR_PRESETS.map((preset) => (
            <button
              key={preset.label}
              type="button"
              onClick={() => onApplyPreset(preset)}
              className="font-medium text-[#0a3642] underline decoration-slate-300 underline-offset-2 transition hover:decoration-[#0a3642]"
            >
              {preset.label}
            </button>
          ))}
        </div>
      </div>

      {/* Departure Date/Time & Sampling Interval */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
        <div>
          <div className="mb-1 flex items-center justify-between">
            <label className="text-xs font-medium text-slate-700">Departure</label>
            <button
              type="button"
              onClick={() => onDepartureChange(toLocalDateTimeInputValue(new Date()))}
              className="text-[11px] font-medium text-[#0a3642] hover:underline"
            >
              Set to now
            </button>
          </div>
          <input
            type="datetime-local"
            value={departureLocal}
            onChange={(e) => onDepartureChange(e.target.value)}
            required
            className="font-mono-tabular w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 [color-scheme:light] focus:border-[#0a3642] focus:ring-2 focus:ring-[#0a3642]/15 focus:outline-none"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-700">
            Weather Interval
          </label>
          <div className="grid grid-cols-3 rounded-lg border border-slate-300 bg-slate-100 p-0.5">
            {([10, 25, 50] as SamplingInterval[]).map((mi) => (
              <button
                key={mi}
                type="button"
                onClick={() => onIntervalChange(mi)}
                className={`font-mono-tabular rounded-md py-1.5 text-xs font-semibold transition ${
                  intervalMiles === mi
                    ? 'bg-white text-[#0a3642] shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {mi} mi
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Load Weight & Active Crosswind Rule Note */}
      <div>
        <div className="mb-1 flex items-center justify-between">
          <label className="text-xs font-medium text-slate-700">Trailer Load Weight (lb)</label>
          <div className="flex gap-1">
            {[
              { label: '20k', val: 20_000 },
              { label: '35k', val: 35_000 },
              { label: '45k', val: 45_000 },
            ].map((p) => (
              <button
                key={p.val}
                type="button"
                onClick={() => onApplyLoadPreset(p.val)}
                className={`font-mono-tabular rounded border px-1.5 py-0.5 text-[11px] font-medium transition ${
                  loadWeightLbs === p.val
                    ? 'border-[#0a3642] bg-[#0a3642] text-white'
                    : 'border-slate-300 bg-slate-50 text-slate-600 hover:bg-slate-100'
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>
        <input
          type="number"
          min={0}
          max={200000}
          step={500}
          value={weightDraft}
          onChange={(e) => {
            const raw = e.target.value;
            setWeightDraft(raw);
            if (raw.trim() !== '') {
              const num = Number(raw);
              if (!Number.isNaN(num)) {
                onLoadWeightChange(Math.max(0, Math.min(200_000, num)));
              }
            }
          }}
          onBlur={() => {
            if (weightDraft.trim() === '') {
              setWeightDraft(String(loadWeightLbs));
            }
          }}
          required
          className="font-mono-tabular w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 focus:border-[#0a3642] focus:ring-2 focus:ring-[#0a3642]/15 focus:outline-none"
        />

        <p className="mt-1.5 text-[11px] text-slate-600">
          {over40k
            ? 'Active load rules: 35–44 mph winds escalate to Severe; 45+ mph winds halt travel.'
            : over30k
              ? 'Active load rule: 45–54 mph winds escalate to No Travel (>30,000 lb).'
              : 'Standard wind thresholds active (load ≤30,000 lb).'}
        </p>
      </div>

      {/* Driver Compliance (HOS) & Forecast Mode */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
        <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-700">
          <input
            type="checkbox"
            checked={hosEnabled}
            onChange={(e) => onHosToggle(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-slate-300 accent-[#0a3642]"
          />
          <span className="font-medium">HOS Rests (11h/10h)</span>
        </label>

        <div className="flex items-center gap-1 rounded-md border border-slate-200 bg-white p-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => onWeatherModeChange('live')}
            className={`rounded px-2 py-0.5 font-medium transition ${
              weatherMode === 'live'
                ? 'bg-[#0a3642] text-white'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Live
          </button>
          <button
            type="button"
            onClick={() => onWeatherModeChange('demo_storm')}
            title="Simulate a moving Plains/Mountain storm to test load rules and departure shifts"
            className={`rounded px-2 py-0.5 font-medium transition ${
              weatherMode === 'demo_storm'
                ? 'bg-amber-600 text-white'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            Storm Demo
          </button>
        </div>
      </div>

      {hasPendingEdits && !loading && (
        <div className="rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-xs font-medium text-amber-900">
          Trip inputs changed — select Find Safest Route to refresh forecast.
        </div>
      )}

      <button
        type="submit"
        disabled={loading || !originText.trim() || !destText.trim()}
        className={`flex w-full items-center justify-center gap-2 rounded-lg bg-[#0a3642] px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-[#0d4656] disabled:cursor-not-allowed disabled:opacity-50 ${
          hasPendingEdits && !loading ? 'ring-2 ring-amber-400 ring-offset-1' : ''
        }`}
      >
        {loading ? (
          <>
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
            Checking Routes & Weather...
          </>
        ) : (
          <>
            <Navigation className="h-4 w-4" />
            Find Safest Route
          </>
        )}
      </button>
    </form>
  );
};

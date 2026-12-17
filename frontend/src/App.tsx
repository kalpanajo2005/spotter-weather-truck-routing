import React, { useEffect, useMemo, useRef, useState } from 'react';
import { AlertOctagon, Menu, X } from 'lucide-react';
import { analyzeRoutes } from './api/routingApi';
import {
  CORRIDOR_PRESETS,
  DispatchForm,
  type CorridorPreset,
} from './components/ControlPanel/DispatchForm';
import { ForecastSliderBar } from './components/HeatmapBar/ForecastSliderBar';
import { RouteMap } from './components/Map/RouteMap';
import { RouteCardList } from './components/RouteCards/RouteCardList';
import type {
  AnalyzeRoutesResponse,
  Checkpoint,
  GeoLocation,
  HeatmapMetric,
  SamplingInterval,
  WeatherMode,
} from './types/routing';
import { toLocalDateTimeInputValue } from './utils/formatters';
import { interpolatePointOnRoute } from './utils/routeGeometry';

const SpotterBrandMark: React.FC = () => (
  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#0a3642] px-1.5">
    <div className="flex items-center gap-1">
      <span className="h-2 w-2 rounded-full bg-rose-500" />
      <span className="h-1.5 w-1.5 rounded-full bg-slate-200" />
      <span className="h-1.5 w-1.5 rounded-full bg-sky-300" />
    </div>
  </div>
);

export function App() {
  const defaultPreset = CORRIDOR_PRESETS[0];

  const [originText, setOriginText] = useState(defaultPreset.origin.label);
  const [originLoc, setOriginLoc] = useState<GeoLocation | null>(defaultPreset.origin);
  const [destText, setDestText] = useState(defaultPreset.destination.label);
  const [destLoc, setDestLoc] = useState<GeoLocation | null>(defaultPreset.destination);
  const [departureLocal, setDepartureLocal] = useState(() =>
    toLocalDateTimeInputValue(new Date())
  );
  const [loadWeightLbs, setLoadWeightLbs] = useState(35_000);
  const [intervalMiles, setIntervalMiles] = useState<SamplingInterval>(25);
  const [hosEnabled, setHosEnabled] = useState(false);
  const [weatherMode, setWeatherMode] = useState<WeatherMode>('live');

  const [analysis, setAnalysis] = useState<AnalyzeRoutesResponse | null>(null);
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null);
  const [focusedCheckpoint, setFocusedCheckpoint] = useState<{
    routeId: string;
    checkpoint: Checkpoint;
    nonce: number;
  } | null>(null);

  const [loading, setLoading] = useState(false);
  const [hasPendingEdits, setHasPendingEdits] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // 0-48h Weather Heatmap Slider State
  const [sliderHour, setSliderHour] = useState(0);
  const [heatmapMetric, setHeatmapMetric] = useState<HeatmapMetric>('risk');
  const [heatmapVisible, setHeatmapVisible] = useState(true);
  const [heatmapOpacity, setHeatmapOpacity] = useState(0.75);
  const [isPlaying, setIsPlaying] = useState(false);

  // Mobile sidebar drawer toggle
  const [mobileRailOpen, setMobileRailOpen] = useState(true);
  const abortRef = useRef<AbortController | null>(null);

  const runAnalysis = async (
    orig: GeoLocation | string,
    dest: GeoLocation | string,
    depLocal: string,
    weight: number,
    interval: SamplingInterval,
    hos: boolean,
    mode: WeatherMode
  ) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setErrorMsg(null);
    setIsPlaying(false);
    setHasPendingEdits(false);
    setFocusedCheckpoint(null);

    try {
      const parsedDep = depLocal ? new Date(depLocal) : new Date();
      const depIso = Number.isNaN(parsedDep.getTime())
        ? new Date().toISOString()
        : parsedDep.toISOString();

      const res = await analyzeRoutes(
        {
          origin: orig,
          destination: dest,
          departure_time: depIso,
          load_weight_lbs: weight,
          interval_miles: interval,
          hos_enabled: hos,
          weather_mode: mode,
        },
        controller.signal
      );

      if (abortRef.current !== controller) return;

      setAnalysis(res);
      setOriginLoc(res.origin);
      setOriginText(res.origin.label);
      setDestLoc(res.destination);
      setDestText(res.destination.label);
      setSelectedRouteId(res.routes[0]?.id ?? null);
      setSliderHour(0);
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setErrorMsg((err as Error).message || 'Unable to analyze routes.');
        if (window.innerWidth < 1024) {
          setMobileRailOpen(true);
        }
      }
    } finally {
      if (abortRef.current === controller) {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    void runAnalysis(
      defaultPreset.origin,
      defaultPreset.destination,
      departureLocal,
      loadWeightLbs,
      intervalMiles,
      hosEnabled,
      weatherMode
    );
    return () => abortRef.current?.abort();
  }, []);

  useEffect(() => {
    if (!isPlaying || !analysis) return;
    const maxIdx = Math.max(0, analysis.corridor_heatmap.hours - 1);
    const id = window.setInterval(() => {
      setSliderHour((prev) => (prev >= maxIdx ? 0 : prev + 1));
    }, 240);
    return () => window.clearInterval(id);
  }, [isPlaying, analysis]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const origPayload = originLoc ?? originText.trim();
    const destPayload = destLoc ?? destText.trim();
    if (!origPayload || !destPayload) return;
    void runAnalysis(
      origPayload,
      destPayload,
      departureLocal,
      loadWeightLbs,
      intervalMiles,
      hosEnabled,
      weatherMode
    );
    if (window.innerWidth < 1024) {
      setMobileRailOpen(false);
    }
  };

  const handleApplyPreset = (preset: CorridorPreset) => {
    setOriginLoc(preset.origin);
    setOriginText(preset.origin.label);
    setDestLoc(preset.destination);
    setDestText(preset.destination.label);
    void runAnalysis(
      preset.origin,
      preset.destination,
      departureLocal,
      loadWeightLbs,
      intervalMiles,
      hosEnabled,
      weatherMode
    );
  };

  const handleApplyDepartureOffset = (offsetHours: number) => {
    const rawBase = analysis?.departure_utc ?? departureLocal;
    const parsed = rawBase ? new Date(rawBase) : new Date();
    const base = Number.isNaN(parsed.getTime()) ? new Date() : parsed;
    const shifted = new Date(base.getTime() + offsetHours * 3600 * 1000);
    const nextLocal = toLocalDateTimeInputValue(shifted);
    setDepartureLocal(nextLocal);
    void runAnalysis(
      originLoc ?? originText.trim(),
      destLoc ?? destText.trim(),
      nextLocal,
      loadWeightLbs,
      intervalMiles,
      hosEnabled,
      weatherMode
    );
  };

  const handleSwap = () => {
    setOriginText(destText);
    setOriginLoc(destLoc);
    setDestText(originText);
    setDestLoc(originLoc);
    setHasPendingEdits(true);
  };

  const selectedRoute =
    analysis?.routes.find((r) => r.id === selectedRouteId) ?? analysis?.routes[0] ?? null;
  const tripDurationHours = selectedRoute ? selectedRoute.duration_seconds / 3600 : 0;

  const truckProgress = useMemo(() => {
    if (!selectedRoute) return null;
    return interpolatePointOnRoute(selectedRoute, sliderHour);
  }, [selectedRoute, sliderHour]);

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-slate-50 text-slate-900 lg:flex-row">
      {/* Mobile Header Bar */}
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2.5 lg:hidden">
        <div className="flex items-center gap-2.5">
          <SpotterBrandMark />
          <div>
            <div className="text-sm font-bold tracking-tight text-slate-900">Spotter Dispatch</div>
            <div className="text-[11px] text-slate-500">Weather-Aware Truck Routing</div>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setMobileRailOpen((o) => !o)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700"
        >
          {mobileRailOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          {mobileRailOpen ? 'Map' : 'Routes'}
        </button>
      </header>

      {/* Left Driver & Dispatch Panel */}
      <aside
        className={`${
          mobileRailOpen ? 'flex' : 'hidden'
        } z-30 h-[calc(100vh-53px)] w-full shrink-0 flex-col border-r border-slate-200 bg-slate-50 lg:flex lg:h-screen lg:w-[425px]`}
      >
        {/* Desktop Brand Header */}
        <div className="hidden items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:flex">
          <div className="flex items-center gap-2.5">
            <SpotterBrandMark />
            <div>
              <h1 className="text-sm font-bold tracking-tight text-slate-900">
                Spotter Driver Routing
              </h1>
              <p className="text-[11px] text-slate-500">
                Weather, Load &amp; Travel Time Planner
              </p>
            </div>
          </div>
          {selectedRoute && (
            <span className="text-[11px] font-medium text-slate-500">
              {analysis?.weather_mode === 'demo_storm'
                ? 'Storm Demo'
                : selectedRoute.provider === 'tomtom'
                  ? 'TomTom Truck'
                  : 'Live Forecast'}
            </span>
          )}
        </div>

        {/* Scrollable Form + Route Cards */}
        <div className="dispatch-scroll flex-1 overflow-y-auto">
          <DispatchForm
            originText={originText}
            originLoc={originLoc}
            destText={destText}
            destLoc={destLoc}
            departureLocal={departureLocal}
            loadWeightLbs={loadWeightLbs}
            intervalMiles={intervalMiles}
            hosEnabled={hosEnabled}
            weatherMode={weatherMode}
            loading={loading}
            hasPendingEdits={hasPendingEdits}
            onOriginTextChange={(t) => {
              setOriginText(t);
              if (analysis) setHasPendingEdits(true);
            }}
            onOriginSelect={(loc) => {
              setOriginLoc(loc);
              if (loc && analysis) setHasPendingEdits(true);
            }}
            onDestTextChange={(t) => {
              setDestText(t);
              if (analysis) setHasPendingEdits(true);
            }}
            onDestSelect={(loc) => {
              setDestLoc(loc);
              if (loc && analysis) setHasPendingEdits(true);
            }}
            onSwap={handleSwap}
            onDepartureChange={(val) => {
              setDepartureLocal(val);
              if (analysis) setHasPendingEdits(true);
            }}
            onLoadWeightChange={(lbs) => {
              setLoadWeightLbs(lbs);
              if (analysis) setHasPendingEdits(true);
            }}
            onApplyLoadPreset={(lbs) => {
              setLoadWeightLbs(lbs);
              if (analysis && originText.trim() && destText.trim()) {
                void runAnalysis(
                  originLoc ?? originText.trim(),
                  destLoc ?? destText.trim(),
                  departureLocal,
                  lbs,
                  intervalMiles,
                  hosEnabled,
                  weatherMode
                );
              }
            }}
            onIntervalChange={(newInterval) => {
              setIntervalMiles(newInterval);
              if (analysis && originText.trim() && destText.trim()) {
                void runAnalysis(
                  originLoc ?? originText.trim(),
                  destLoc ?? destText.trim(),
                  departureLocal,
                  loadWeightLbs,
                  newInterval,
                  hosEnabled,
                  weatherMode
                );
              }
            }}
            onHosToggle={(enabled) => {
              setHosEnabled(enabled);
              if (analysis && originText.trim() && destText.trim()) {
                void runAnalysis(
                  originLoc ?? originText.trim(),
                  destLoc ?? destText.trim(),
                  departureLocal,
                  loadWeightLbs,
                  intervalMiles,
                  enabled,
                  weatherMode
                );
              }
            }}
            onWeatherModeChange={(mode) => {
              setWeatherMode(mode);
              if (analysis && originText.trim() && destText.trim()) {
                void runAnalysis(
                  originLoc ?? originText.trim(),
                  destLoc ?? destText.trim(),
                  departureLocal,
                  loadWeightLbs,
                  intervalMiles,
                  hosEnabled,
                  mode
                );
              }
            }}
            onApplyPreset={handleApplyPreset}
            onSubmit={handleSubmit}
          />

          {errorMsg && (
            <div className="mx-4 mt-3 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-800">
              <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
              <span>{errorMsg}</span>
            </div>
          )}

          {analysis?.advisories.all_routes_no_travel && analysis.advisories.message && (
            <div className="mx-4 mt-3 flex items-start gap-2 rounded-lg border border-rose-300 bg-rose-50 px-3 py-2.5 text-xs text-rose-900">
              <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" />
              <div>
                <div className="font-semibold">NO TRAVEL ADVISORY</div>
                <div>{analysis.advisories.message}</div>
              </div>
            </div>
          )}

          {analysis?.advisories.forecast_horizon_clamped &&
            analysis.advisories.forecast_horizon_note && (
              <div className="mx-4 mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
                {analysis.advisories.forecast_horizon_note}
              </div>
            )}

          {analysis && (
            <RouteCardList
              analysis={analysis}
              selectedRouteId={selectedRouteId}
              onSelectRoute={setSelectedRouteId}
              onSelectCheckpoint={(routeId, cp) => {
                setSelectedRouteId(routeId);
                setFocusedCheckpoint({ routeId, checkpoint: cp, nonce: Date.now() });
                if (window.innerWidth < 1024) {
                  setMobileRailOpen(false);
                }
              }}
              onApplyDepartureOffset={handleApplyDepartureOffset}
            />
          )}
        </div>
      </aside>

      {/* Main Interactive Map & Forecast Timeline */}
      <main className="relative flex-1 overflow-hidden">
        <RouteMap
          analysis={analysis}
          selectedRouteId={selectedRouteId}
          focusedCheckpoint={focusedCheckpoint}
          sliderHour={sliderHour}
          heatmapMetric={heatmapMetric}
          heatmapVisible={heatmapVisible}
          heatmapOpacity={heatmapOpacity}
          onSelectRoute={setSelectedRouteId}
        />

        {analysis && (
          <div className="pointer-events-none absolute inset-x-0 bottom-3 z-20 px-3 sm:px-5">
            <ForecastSliderBar
              sliderHour={sliderHour}
              maxHours={analysis.corridor_heatmap.hours}
              timestampsUtc={analysis.corridor_heatmap.timestamps_utc}
              tripDurationHours={tripDurationHours}
              truckMile={truckProgress?.mile ?? null}
              truckArrived={truckProgress?.arrived ?? false}
              metric={heatmapMetric}
              heatmapVisible={heatmapVisible}
              opacity={heatmapOpacity}
              isPlaying={isPlaying}
              onHourChange={(h) => {
                setIsPlaying(false);
                setSliderHour(h);
              }}
              onMetricChange={setHeatmapMetric}
              onToggleVisible={() => setHeatmapVisible((v) => !v)}
              onOpacityChange={setHeatmapOpacity}
              onTogglePlay={() => setIsPlaying((p) => !p)}
            />
          </div>
        )}
      </main>
    </div>
  );
}

export default App;

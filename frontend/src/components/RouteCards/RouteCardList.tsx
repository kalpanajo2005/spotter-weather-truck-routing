import React, { useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Copy,
  Radio,
  ShieldAlert,
} from 'lucide-react';
import type {
  AnalyzeRoutesResponse,
  Checkpoint,
} from '../../types/routing';
import {
  formatDuration,
  formatEtaShort,
  formatTimeOnly,
  formatWeight,
} from '../../utils/formatters';
import { RISK_META, ROUTE_SERIES_COLORS } from '../../utils/riskColors';
import { DepartureWindowStrip } from './DepartureWindowStrip';
import { RouteWeatherProfile } from './RouteWeatherProfile';

interface RouteCardListProps {
  analysis: AnalyzeRoutesResponse;
  selectedRouteId: string | null;
  onSelectRoute: (routeId: string) => void;
  onSelectCheckpoint: (routeId: string, checkpoint: Checkpoint) => void;
  onApplyDepartureOffset: (offsetHours: number) => void;
}

export const RouteCardList: React.FC<RouteCardListProps> = ({
  analysis,
  selectedRouteId,
  onSelectRoute,
  onSelectCheckpoint,
  onApplyDepartureOffset,
}) => {
  const [expandedCheckpointsId, setExpandedCheckpointsId] = useState<string | null>(null);
  const [copiedBrief, setCopiedBrief] = useState(false);

  const { routes } = analysis;
  if (routes.length === 0) return null;

  const recommended = routes[0];
  const selectedRoute =
    routes.find((r) => r.id === selectedRouteId) ?? recommended;
  const recMaxLevel = recommended.risk_summary.max_risk_level;
  const nwsAlerts = analysis.nws_alerts ?? [];

  const verdict =
    recMaxLevel <= 2
      ? {
          title: 'Clear to Dispatch',
          tone: 'border-emerald-200 bg-emerald-50 text-emerald-950',
          icon: <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" />,
        }
      : recMaxLevel <= 4
        ? {
            title: 'Weather Caution Advised',
            tone: 'border-amber-200 bg-amber-50 text-amber-950',
            icon: <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />,
          }
        : {
            title: 'Hold / Delay Recommended',
            tone: 'border-rose-300 bg-rose-50 text-rose-950',
            icon: <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" />,
          };

  const formatSegMiles = (mi: number) => (mi > 0 && mi < 10 ? mi.toFixed(1) : mi.toFixed(0));

  const handleCopyBrief = async () => {
    const r = selectedRoute;
    const rs = r.risk_summary;
    const lines = [
      `SPOTTER DISPATCH BRIEF (${analysis.weather_mode === 'demo_storm' ? 'SIMULATED STORM DEMO' : 'LIVE FORECAST'})`,
      `Corridor: ${analysis.origin.label} -> ${analysis.destination.label}`,
      `Recommended / Selected: ${r.name} (Rank #${r.rank})`,
      `Departure: ${formatEtaShort(analysis.departure_utc)} | ETA: ${formatEtaShort(r.eta_arrival_utc)}`,
      `Distance: ${r.distance_miles.toLocaleString()} mi | Total Time: ${formatDuration(r.duration_seconds)}${
        analysis.hos_enabled && r.drive_duration_seconds
          ? ` (Drive ${formatDuration(r.drive_duration_seconds)} + HOS Rests)`
          : ''
      }`,
      `Load Weight: ${formatWeight(analysis.load_weight_lbs)} | Sample Interval: ${analysis.interval_miles} mi`,
      `Risk Summary: Peak ${rs.max_risk_label} | Avg ${rs.average_risk.toFixed(2)}/5 | Severe ${formatSegMiles(rs.severe_miles)} mi | High ${formatSegMiles(rs.high_miles)} mi | No Travel ${formatSegMiles(rs.no_travel_miles)} mi`,
      `Peak Weather: ${rs.peak_wind_mph} mph wind, ${rs.peak_rain_in_hr.toFixed(2)} in/hr rain, ${rs.peak_snow_in_hr.toFixed(2)} in/hr snow`,
      `Decision Note: ${r.recommendation_reason}`,
    ];
    if (nwsAlerts.length > 0) {
      lines.push(`Active NWS Alerts: ${nwsAlerts.map((a) => a.event).join(', ')}`);
    }
    try {
      await navigator.clipboard.writeText(lines.join('\n'));
      setCopiedBrief(true);
      window.setTimeout(() => setCopiedBrief(false), 1800);
    } catch {
      // Ignore clipboard permission errors in restricted contexts
    }
  };

  return (
    <div className="space-y-3 bg-slate-50 p-4">
      {/* Simulated Storm Scenario Notice */}
      {analysis.weather_mode === 'demo_storm' && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
          <span className="font-semibold">Simulated Storm Scenario (Demo Mode):</span> Synthetic
          moving storm front active along corridor. Switch back to <strong>Live</strong> for real
          forecast data.
        </div>
      )}

      {/* Active NWS Alerts (US corridors) */}
      {nwsAlerts.length > 0 && (
        <div className="rounded-lg border border-rose-200 bg-white p-3">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-rose-900">
            <Radio className="h-3.5 w-3.5 text-rose-600" />
            Active NWS Advisories ({nwsAlerts.length})
          </div>
          <ul className="mt-1.5 space-y-1">
            {nwsAlerts.slice(0, 3).map((alert) => (
              <li key={alert.id} className="text-[11px] text-slate-700">
                <span className="font-semibold text-rose-800">{alert.event}:</span>{' '}
                {alert.headline}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Driver Dispatch Verdict Brief + Copy Action */}
      <div className={`rounded-lg border px-3 py-2.5 ${verdict.tone}`}>
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-start gap-2">
            {verdict.icon}
            <div className="min-w-0 text-xs">
              <div className="font-semibold">
                {verdict.title}: {recommended.name}
              </div>
              <div className="mt-0.5 opacity-90">
                {formatDuration(recommended.duration_seconds)} (
                {recommended.distance_miles.toLocaleString()} mi) ·{' '}
                {recommended.recommendation_reason}
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={handleCopyBrief}
            title="Copy formatted driver dispatch brief"
            className="inline-flex shrink-0 items-center gap-1 rounded border border-current/20 bg-white/75 px-2 py-1 text-[11px] font-medium text-slate-800 transition hover:bg-white"
          >
            {copiedBrief ? (
              <>
                <Check className="h-3 w-3 text-emerald-700" />
                Copied
              </>
            ) : (
              <>
                <Copy className="h-3 w-3" />
                Brief
              </>
            )}
          </button>
        </div>
      </div>

      {/* Departure Window Optimizer */}
      {analysis.departure_windows && (
        <DepartureWindowStrip
          summary={analysis.departure_windows}
          onApplyOffset={onApplyDepartureOffset}
        />
      )}

      {/* Milepost Hazard Profile Chart for Selected Route */}
      <RouteWeatherProfile
        route={selectedRoute}
        loadWeightLbs={analysis.load_weight_lbs}
        onSelectCheckpoint={onSelectCheckpoint}
      />

      <div className="flex items-center justify-between pt-1">
        <h2 className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
          Route Comparison ({routes.length})
        </h2>
        <span className="text-[11px] text-slate-500">Safest &rarr; Fastest</span>
      </div>

      {routes.map((route, idx) => {
        const isSelected = route.id === selectedRouteId;
        const routeColor = ROUTE_SERIES_COLORS[idx % ROUTE_SERIES_COLORS.length];
        const rs = route.risk_summary;
        const maxMeta = RISK_META[rs.max_risk_level];
        const isExpanded = expandedCheckpointsId === route.id;
        const hosStops = route.hos_stops ?? [];

        const segments = [
          { label: 'Low', miles: rs.low_miles, color: RISK_META[1].color },
          { label: 'Mod', miles: rs.moderate_miles, color: RISK_META[2].color },
          { label: 'High', miles: rs.high_miles, color: RISK_META[3].color },
          { label: 'Severe', miles: rs.severe_miles, color: RISK_META[4].color },
          { label: 'No Travel', miles: rs.no_travel_miles, color: RISK_META[5].color },
        ].filter((s) => s.miles > 0);
        const segTotal = Math.max(
          0.01,
          segments.reduce((acc, s) => acc + s.miles, 0)
        );

        return (
          <div
            key={route.id}
            onClick={() => onSelectRoute(route.id)}
            className={`cursor-pointer rounded-xl border p-3.5 transition ${
              isSelected
                ? 'border-[#0a3642] bg-white shadow-sm ring-1 ring-[#0a3642]/20'
                : 'border-slate-200 bg-white/80 hover:border-slate-300 hover:bg-white'
            }`}
          >
            {/* Header Row */}
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span
                  className="inline-block h-3 w-3 shrink-0 rounded-full"
                  style={{ backgroundColor: routeColor }}
                />
                <span className="text-sm font-bold text-slate-900">{route.name}</span>
                {route.is_recommended ? (
                  <span className="rounded bg-[#0a3642] px-2 py-0.5 text-[10px] font-semibold text-white">
                    Recommended
                  </span>
                ) : (
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-600">
                    Option {route.rank}
                  </span>
                )}
              </div>

              <span
                className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${maxMeta.bgClass} ${maxMeta.textClass} ${maxMeta.borderClass}`}
              >
                {rs.max_risk_label}
              </span>
            </div>

            {/* Key Driver Metrics */}
            <div className="mt-3 grid grid-cols-3 gap-2 border-y border-slate-100 py-2">
              <div>
                <div className="text-[11px] text-slate-500">
                  {analysis.hos_enabled ? 'Trip Clock' : 'Drive Time'}
                </div>
                <div className="font-mono-tabular text-sm font-semibold text-slate-900">
                  {formatDuration(route.duration_seconds)}
                </div>
                {analysis.hos_enabled &&
                  route.drive_duration_seconds &&
                  route.duration_seconds > route.drive_duration_seconds && (
                    <div className="text-[10px] text-slate-500">
                      Drive {formatDuration(route.drive_duration_seconds)} + {hosStops.length} HOS
                    </div>
                  )}
              </div>
              <div>
                <div className="text-[11px] text-slate-500">Distance</div>
                <div className="font-mono-tabular text-sm font-semibold text-slate-900">
                  {route.distance_miles.toLocaleString()} mi
                </div>
              </div>
              <div>
                <div className="text-[11px] text-slate-500">Arrival ETA</div>
                <div className="text-xs font-semibold text-slate-900">
                  {formatEtaShort(route.eta_arrival_utc)}
                </div>
              </div>
            </div>

            {/* Hazard Exposure Bar */}
            <div className="mt-2.5">
              <div className="flex h-2 w-full overflow-hidden rounded-full bg-slate-100">
                {segments.map((seg) => (
                  <div
                    key={seg.label}
                    title={`${seg.label}: ${seg.miles.toFixed(1)} mi`}
                    style={{
                      width: `${(seg.miles / segTotal) * 100}%`,
                      backgroundColor: seg.color,
                    }}
                  />
                ))}
              </div>
              <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1 text-[11px] text-slate-600">
                <div className="flex flex-wrap gap-x-2.5 gap-y-0.5">
                  {segments.map((seg) => (
                    <span key={seg.label} className="inline-flex items-center gap-1">
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: seg.color }}
                      />
                      <span className="font-mono-tabular">
                        {seg.label} {formatSegMiles(seg.miles)} mi
                      </span>
                    </span>
                  ))}
                </div>
                <span className="font-mono-tabular text-slate-500">
                  Risk {rs.average_risk.toFixed(2)}/5
                </span>
              </div>
            </div>

            {/* Peak Weather Summary Line */}
            <div className="mt-2 text-[11px] text-slate-600">
              Peak weather:{' '}
              <span className="font-medium text-slate-800">{rs.peak_wind_mph} mph wind</span> ·{' '}
              {rs.peak_rain_in_hr.toFixed(2)} in/hr rain · {rs.peak_snow_in_hr.toFixed(2)} in/hr snow
              {rs.load_escalations > 0 && (
                <span className="ml-1.5 font-semibold text-rose-700">
                  ({rs.load_escalations} load escalation{rs.load_escalations > 1 ? 's' : ''})
                </span>
              )}
            </div>

            {!route.is_recommended && (
              <div className="mt-1 text-[11px] text-slate-500">{route.recommendation_reason}</div>
            )}

            {/* Expandable Driver Checkpoint Log */}
            <div className="mt-2.5 border-t border-slate-100 pt-2">
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onSelectRoute(route.id);
                  setExpandedCheckpointsId(isExpanded ? null : route.id);
                }}
                className="flex w-full items-center justify-between text-xs font-medium text-[#0a3642] hover:underline"
              >
                <span className="inline-flex items-center gap-1.5">
                  <Clock className="h-3.5 w-3.5" />
                  Driver Checkpoint Log ({route.checkpoints.length})
                </span>
                {isExpanded ? (
                  <ChevronUp className="h-4 w-4" />
                ) : (
                  <ChevronDown className="h-4 w-4" />
                )}
              </button>

              {isExpanded && (
                <div
                  className="dispatch-scroll mt-2 max-h-56 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50/70"
                  onClick={(e) => e.stopPropagation()}
                >
                  {route.checkpoints.map((cp) => {
                    const cpMeta = RISK_META[cp.risk_level];
                    return (
                      <button
                        key={cp.index}
                        type="button"
                        onClick={() => onSelectCheckpoint(route.id, cp)}
                        className="flex w-full items-center justify-between px-2.5 py-2 text-left text-[11px] transition hover:bg-white"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span
                              className="h-2 w-2 rounded-full"
                              style={{ backgroundColor: cpMeta.color }}
                            />
                            <span className="font-mono-tabular font-semibold text-slate-900">
                              Mile {cp.mile.toFixed(0)}
                            </span>
                            <span className="text-slate-500">{formatTimeOnly(cp.eta_utc)}</span>
                            {cp.load_rule_applied && (
                              <span className="rounded bg-rose-100 px-1 text-[10px] font-semibold text-rose-800">
                                Load Rule
                              </span>
                            )}
                          </div>
                          <div className="font-mono-tabular text-[10px] text-slate-600">
                            {cp.temp_f.toFixed(0)}°F · {cp.wind_mph} mph wind ·{' '}
                            {cp.rain_in_hr.toFixed(2)} in rain · {cp.snow_in_hr.toFixed(2)} in snow
                          </div>
                        </div>
                        <span
                          className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold ${cpMeta.bgClass} ${cpMeta.textClass} ${cpMeta.borderClass}`}
                        >
                          {cp.risk_label}
                        </span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
};

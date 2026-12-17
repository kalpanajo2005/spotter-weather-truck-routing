import React from 'react';
import { Clock, CheckCircle2 } from 'lucide-react';
import type { DepartureWindowsSummary } from '../../types/routing';
import { RISK_META } from '../../utils/riskColors';

interface DepartureWindowStripProps {
  summary: DepartureWindowsSummary;
  onApplyOffset: (offsetHours: number) => void;
}

export const DepartureWindowStrip: React.FC<DepartureWindowStripProps> = ({
  summary,
  onApplyOffset,
}) => {
  const { recommended_offset_hours, windows } = summary;
  if (!windows || windows.length === 0) return null;

  const currentWin = windows.find((w) => w.offset_hours === 0) ?? windows[0];
  const recWin =
    recommended_offset_hours !== null
      ? windows.find((w) => w.offset_hours === recommended_offset_hours) ?? null
      : null;

  const describeImprovement = () => {
    if (!recWin) return null;
    if (recWin.max_risk_level < currentWin.max_risk_level) {
      return (
        <>
          Leaving <span className="font-semibold text-slate-900">+{recWin.offset_hours}h later</span>{' '}
          lowers peak hazard to{' '}
          <span className="font-semibold">{recWin.max_risk_label}</span> (avg risk{' '}
          {recWin.average_risk.toFixed(2)}).
        </>
      );
    }
    if (recWin.no_travel_miles < currentWin.no_travel_miles) {
      return (
        <>
          Leaving <span className="font-semibold text-slate-900">+{recWin.offset_hours}h later</span>{' '}
          cuts No Travel exposure to{' '}
          <span className="font-semibold">{recWin.no_travel_miles.toFixed(1)} mi</span> (avg risk{' '}
          {recWin.average_risk.toFixed(2)}).
        </>
      );
    }
    if (recWin.severe_miles < currentWin.severe_miles) {
      return (
        <>
          Leaving <span className="font-semibold text-slate-900">+{recWin.offset_hours}h later</span>{' '}
          cuts Severe miles to{' '}
          <span className="font-semibold">{recWin.severe_miles.toFixed(1)} mi</span> (avg risk{' '}
          {recWin.average_risk.toFixed(2)}).
        </>
      );
    }
    if (recWin.high_miles < currentWin.high_miles) {
      return (
        <>
          Leaving <span className="font-semibold text-slate-900">+{recWin.offset_hours}h later</span>{' '}
          cuts High-risk miles to{' '}
          <span className="font-semibold">{recWin.high_miles.toFixed(1)} mi</span> (avg risk{' '}
          {recWin.average_risk.toFixed(2)}).
        </>
      );
    }
    return (
      <>
        Leaving <span className="font-semibold text-slate-900">+{recWin.offset_hours}h later</span>{' '}
        lowers avg route risk from {currentWin.average_risk.toFixed(2)} to{' '}
        <span className="font-semibold">{recWin.average_risk.toFixed(2)}</span>.
      </>
    );
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3">
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-start gap-2">
          <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#0a3642]" />
          <div>
            <h3 className="text-xs font-semibold text-slate-900">Departure Window Check</h3>
            {recWin ? (
              <p className="mt-0.5 text-[11px] text-slate-600">{describeImprovement()}</p>
            ) : (
              <p className="mt-0.5 flex items-center gap-1 text-[11px] text-emerald-800">
                <CheckCircle2 className="h-3 w-3 shrink-0" />
                Current departure time is already optimal over the next 24h.
              </p>
            )}
          </div>
        </div>

        {recWin && (
          <button
            type="button"
            onClick={() => onApplyOffset(recWin.offset_hours)}
            className="shrink-0 rounded-md bg-[#0a3642] px-2.5 py-1 text-[11px] font-semibold text-white transition hover:bg-[#0d4656]"
          >
            Use +{recWin.offset_hours}h
          </button>
        )}
      </div>

      <div className="mt-2.5 grid grid-cols-4 gap-1.5 sm:grid-cols-7">
        {windows.map((w) => {
          const meta = RISK_META[w.max_risk_level];
          const isRec = w.offset_hours === recommended_offset_hours;
          const isCurrent = w.offset_hours === 0;
          return (
            <button
              key={w.offset_hours}
              type="button"
              disabled={isCurrent}
              onClick={() => {
                if (w.offset_hours > 0) onApplyOffset(w.offset_hours);
              }}
              title={`${w.best_route_name} · ${w.max_risk_label} · Avg ${w.average_risk.toFixed(2)}`}
              className={`rounded-lg border px-1.5 py-1.5 text-center transition ${
                isCurrent
                  ? 'cursor-default border-[#0a3642] bg-slate-50 ring-1 ring-[#0a3642]/20'
                  : isRec
                    ? 'border-emerald-400 bg-emerald-50 hover:bg-emerald-100/70'
                    : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50'
              }`}
            >
              <div className="font-mono-tabular text-[11px] font-semibold text-slate-900">
                {isCurrent ? 'Now' : `+${w.offset_hours}h`}
              </div>
              <div
                className="mx-auto mt-1 h-1.5 w-6 rounded-full"
                style={{ backgroundColor: meta.color }}
              />
              <div className="mt-0.5 truncate text-[10px] text-slate-600">{meta.label}</div>
            </button>
          );
        })}
      </div>
    </div>
  );
};

import React, { useEffect, useRef, useState } from 'react';
import { Loader2, MapPin, X } from 'lucide-react';
import { searchGeocode } from '../../api/routingApi';
import type { GeoLocation } from '../../types/routing';

interface LocationAutocompleteProps {
  label: string;
  placeholder: string;
  value: GeoLocation | null;
  text: string;
  accentColor: string;
  onTextChange: (text: string) => void;
  onSelect: (loc: GeoLocation | null) => void;
}

export const LocationAutocomplete: React.FC<LocationAutocompleteProps> = ({
  label,
  placeholder,
  value,
  text,
  accentColor,
  onTextChange,
  onSelect,
}) => {
  const [suggestions, setSuggestions] = useState<GeoLocation[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [activeIdx, setActiveIdx] = useState(-1);
  const containerRef = useRef<HTMLDivElement>(null);
  const suppressSearchRef = useRef(false);

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, []);

  useEffect(() => {
    if (suppressSearchRef.current) {
      suppressSearchRef.current = false;
      return;
    }
    const q = text.trim();
    if (q.length < 2 || (value && value.label === text)) {
      setSuggestions([]);
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const res = await searchGeocode(q, controller.signal);
        setSuggestions(res);
        setActiveIdx(res.length > 0 ? 0 : -1);
        setOpen(true);
      } catch (err) {
        if ((err as Error).name !== 'AbortError') {
          setSuggestions([]);
        }
      } finally {
        setLoading(false);
      }
    }, 260);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [text, value]);

  const handlePick = (loc: GeoLocation) => {
    suppressSearchRef.current = true;
    onSelect(loc);
    onTextChange(loc.label);
    setOpen(false);
    setSuggestions([]);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (!open || suggestions.length === 0) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIdx((prev) => (prev + 1) % suggestions.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIdx((prev) => (prev - 1 + suggestions.length) % suggestions.length);
    } else if (e.key === 'Enter' && activeIdx >= 0) {
      e.preventDefault();
      handlePick(suggestions[activeIdx]);
    } else if (e.key === 'Escape') {
      setOpen(false);
    }
  };

  return (
    <div ref={containerRef} className="relative">
      <label className="mb-1 block text-xs font-medium text-slate-700">
        {label}
      </label>
      <div className="relative flex items-center">
        <span
          className="pointer-events-none absolute left-3 h-2.5 w-2.5 rounded-full ring-2 ring-white"
          style={{ backgroundColor: accentColor }}
        />
        <input
          type="text"
          value={text}
          placeholder={placeholder}
          required
          onChange={(e) => {
            onTextChange(e.target.value);
            if (value) onSelect(null);
          }}
          onFocus={() => {
            if (suggestions.length > 0) setOpen(true);
          }}
          onKeyDown={handleKeyDown}
          className="w-full rounded-lg border border-slate-300 bg-white py-2 pr-8 pl-8 text-sm text-slate-900 placeholder-slate-400 transition focus:border-[#0a3642] focus:ring-2 focus:ring-[#0a3642]/15 focus:outline-none"
        />
        {loading ? (
          <Loader2 className="absolute right-2.5 h-4 w-4 animate-spin text-[#0a3642]" />
        ) : text ? (
          <button
            type="button"
            aria-label={`Clear ${label}`}
            onClick={() => {
              onTextChange('');
              onSelect(null);
              setSuggestions([]);
              setOpen(false);
            }}
            className="absolute right-2 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>

      {open && suggestions.length > 0 && (
        <ul className="absolute z-50 mt-1 max-h-56 w-full overflow-y-auto rounded-lg border border-slate-200 bg-white p-1 shadow-xl">
          {suggestions.map((loc, idx) => (
            <li key={`${loc.label}-${loc.lat}-${loc.lon}`}>
              <button
                type="button"
                onClick={() => handlePick(loc)}
                className={`flex w-full items-start gap-2 rounded-md px-2.5 py-2 text-left text-xs transition ${
                  idx === activeIdx
                    ? 'bg-teal-50 text-slate-900'
                    : 'text-slate-700 hover:bg-slate-50'
                }`}
              >
                <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#0a3642]" />
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium">{loc.label}</div>
                  <div className="font-mono-tabular text-[11px] text-slate-500">
                    {loc.lat.toFixed(3)}, {loc.lon.toFixed(3)}
                    {loc.type ? ` · ${loc.type}` : ''}
                  </div>
                </div>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};

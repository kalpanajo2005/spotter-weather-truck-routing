import type {
  AnalyzeRoutesRequest,
  AnalyzeRoutesResponse,
  GeoLocation,
} from '../types/routing';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

export async function searchGeocode(
  query: string,
  signal?: AbortSignal
): Promise<GeoLocation[]> {
  const trimmed = query.trim();
  if (trimmed.length < 2) return [];
  const resp = await fetch(
    `${API_BASE}/api/geocode/?q=${encodeURIComponent(trimmed)}`,
    { signal }
  );
  if (!resp.ok) {
    throw new Error('Geocoding lookup failed');
  }
  const data = (await resp.json()) as { results?: GeoLocation[] };
  return data.results ?? [];
}

export async function analyzeRoutes(
  payload: AnalyzeRoutesRequest,
  signal?: AbortSignal
): Promise<AnalyzeRoutesResponse> {
  const resp = await fetch(`${API_BASE}/api/routes/analyze/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  });

  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const msg =
      body?.error ||
      (body?.details ? JSON.stringify(body.details) : 'Route analysis failed.');
    throw new Error(msg);
  }
  return body as AnalyzeRoutesResponse;
}

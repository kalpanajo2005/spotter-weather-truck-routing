export type SamplingInterval = 10 | 25 | 50;

export type RiskLevelNum = 1 | 2 | 3 | 4 | 5;

export type RiskSlug = 'low' | 'moderate' | 'high' | 'severe' | 'no_travel';

export type HeatmapMetric = 'risk' | 'wind' | 'rain' | 'snow';

export type WeatherMode = 'live' | 'demo_storm';

export interface GeoLocation {
  label: string;
  lat: number;
  lon: number;
  type?: string;
}

export interface Checkpoint {
  index: number;
  mile: number;
  segment_miles: number;
  lat: number;
  lon: number;
  drive_elapsed_seconds?: number;
  elapsed_seconds: number;
  eta_utc: string;
  wind_mph: number;
  gust_mph: number;
  rain_in_hr: number;
  snow_in_hr: number;
  temp_f: number;
  weather_code: number;
  base_wind_risk: RiskLevelNum;
  adjusted_wind_risk: RiskLevelNum;
  rain_risk: RiskLevelNum;
  snow_risk: RiskLevelNum;
  risk_level: RiskLevelNum;
  risk_label: string;
  risk_slug: RiskSlug;
  dominant_hazard: 'wind' | 'rain' | 'snow' | 'clear';
  load_rule_applied: boolean;
  load_rule_reason: string | null;
}

export interface HosStop {
  label: string;
  mile: number;
  lat: number;
  lon: number;
  duration_minutes: number;
  arrival_utc: string;
  departure_utc: string;
}

export interface RouteRiskSummary {
  low_miles: number;
  moderate_miles: number;
  high_miles: number;
  severe_miles: number;
  no_travel_miles: number;
  average_risk: number;
  max_risk_level: RiskLevelNum;
  max_risk_label: string;
  load_escalations: number;
  peak_wind_mph: number;
  peak_rain_in_hr: number;
  peak_snow_in_hr: number;
}

export interface RouteOption {
  id: string;
  name: string;
  provider: string;
  rank: number;
  is_recommended: boolean;
  recommendation_reason: string;
  distance_miles: number;
  drive_duration_seconds?: number;
  duration_seconds: number;
  eta_arrival_utc: string;
  hos_stops?: HosStop[];
  geometry: {
    type: 'LineString';
    coordinates: [number, number][];
  };
  checkpoints: Checkpoint[];
  risk_summary: RouteRiskSummary;
}

export interface CorridorHeatmapPoint {
  lat: number;
  lon: number;
  wind: number[];
  rain: number[];
  snow: number[];
  temp: number[];
}

export interface CorridorHeatmapData {
  bbox: {
    min_lat: number;
    max_lat: number;
    min_lon: number;
    max_lon: number;
  };
  buffer_miles: number;
  hours: number;
  timestamps_utc: string[];
  points: CorridorHeatmapPoint[];
}

export interface NwsAlert {
  id: string;
  event: string;
  severity: string;
  urgency: string;
  headline: string;
  area_desc: string;
  expires_utc: string | null;
}

export interface DepartureWindowOption {
  offset_hours: number;
  departure_utc: string;
  best_route_name: string;
  no_travel_miles: number;
  severe_miles: number;
  high_miles: number;
  average_risk: number;
  max_risk_level: RiskLevelNum;
  max_risk_label: string;
  is_safer: boolean;
}

export interface DepartureWindowsSummary {
  recommended_offset_hours: number | null;
  windows: DepartureWindowOption[];
}

export interface TripAdvisories {
  all_routes_no_travel: boolean;
  message: string | null;
  forecast_horizon_clamped?: boolean;
  forecast_horizon_note?: string | null;
}

export interface AnalyzeRoutesResponse {
  origin: GeoLocation;
  destination: GeoLocation;
  departure_utc: string;
  load_weight_lbs: number;
  interval_miles: SamplingInterval;
  hos_enabled?: boolean;
  weather_mode?: WeatherMode;
  nws_alerts?: NwsAlert[];
  departure_windows?: DepartureWindowsSummary;
  advisories: TripAdvisories;
  routes: RouteOption[];
  corridor_heatmap: CorridorHeatmapData;
}

export interface AnalyzeRoutesRequest {
  origin: GeoLocation | string;
  destination: GeoLocation | string;
  departure_time: string;
  load_weight_lbs: number;
  interval_miles: SamplingInterval;
  hos_enabled: boolean;
  weather_mode: WeatherMode;
}

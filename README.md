# Spotter RouteShield — Weather-Aware Truck Routing

A full-stack **React + TypeScript + MapLibre GL JS + Django REST Framework** web application that helps commercial truck drivers and dispatchers choose the safest, fastest corridor by combining **3 distinct route options**, **ETA-synchronized checkpoint weather forecasting** (every `10`, `25`, or `50` miles), **load-weight crosswind escalation rules**, **safety-first lexicographic route ranking**, and a **60fps 0–48h Web Mercator corridor weather heatmap**.

Built around a **100% free, zero-API-key default stack** (with an optional TomTom commercial truck routing upgrade):

| Layer | Technology | Purpose |
|---|---|---|
| **Frontend UI** | React 19, TypeScript, Tailwind CSS v4, Vite 6 | Dispatch form, route comparison cards, SVG milepost profile, departure optimizer |
| **Map & Heatmap** | MapLibre GL JS v5, OpenFreeMap (`positron` / `dark`), HTML5 `<canvas>` | Interactive corridor map, risk-colored route segments, 60fps IDW weather heatmap |
| **Backend API** | Django 6.1, Django REST Framework, Gunicorn, WhiteNoise | Validation, orchestration, concurrent upstream fetching, single-service SPA serving |
| **Routing** | OSRM (`router.project-osrm.org`) + optional TomTom Truck API | `alternatives=3` + `annotations=duration` + perpendicular lateral corridor perturbation |
| **Weather** | Open-Meteo Forecast API + NWS (`api.weather.gov`) | Batched UTC hourly forecasts (`cm → in/hr` snowfall guard) + fail-open US alerts |
| **Geocoding** | Photon (`photon.komoot.io`) + Nominatim fallback | Search-as-you-type autocomplete + direct `lat, lon` coordinate parsing |

---

## Table of Contents

- [Key Features](#key-features)
- [System Architecture](#system-architecture)
  - [High-Level Component Diagram](#high-level-component-diagram)
  - [End-to-End Request Lifecycle](#end-to-end-request-lifecycle)
  - [Backend Architecture (`backend/`)](#backend-architecture-backend)
  - [Frontend Architecture (`frontend/`)](#frontend-architecture-frontend)
- [Weather Risk, Load Rules & Ranking Math](#weather-risk-load-rules--ranking-math)
- [Corridor Heatmap Engine (0–48h at 60fps)](#corridor-heatmap-engine-048h-at-60fps)
- [REST API Reference](#rest-api-reference)
- [Edge Cases & Fault-Tolerance Design](#edge-cases--fault-tolerance-design)
- [Project Structure](#project-structure)
- [Local Development & Testing](#local-development--testing)
- [Docker & Free Render Deployment](#docker--free-render-deployment)
- [5–10 Minute Loom Walkthrough Guide](#510-minute-loom-walkthrough-guide)

---

## Key Features

### Core Dispatch & Assessment Capabilities
- **3 Distinct Route Options (`routing.py`)**: Requests up to 3 alternatives from OSRM (or TomTom Truck API when `TOMTOM_API_KEY` is set). On long continental corridors where OSRM returns only 1 route, perpendicular via-waypoints at ~48% of the chord automatically generate distinct northern and southern highway corridors, filtered by chord-scaled spatial separation.
- **ETA-Synchronized Checkpoint Sampling (`sampling.py`)**: Samples each route every `10`, `25`, or `50` miles using OSRM per-segment `annotations=duration` (falling back to distance-proportional timing when unavailable) so every checkpoint evaluates weather at the truck's **predicted arrival time in UTC**, not departure time.
- **Load-Weight Wind Escalation (`risk_engine.py`)**: Evaluates wind, rain, and snow at each checkpoint and applies commercial trailer weight escalations (`>30,000 lb` and `>40,000 lb` crosswind rules).
- **Safety-First Route Recommendation (`risk_engine.py`)**: Ranks corridors lexicographically by fewest **No Travel** miles → fewest **Severe** miles → fewest **High** miles → lowest distance-weighted **average risk** → shortest **travel time**, with transparent rule explanations on both the winner and runner-up cards.
- **0–48h Corridor Weather Heatmap (`corridor.py`, `corridorHeatmap.ts`)**: Precomputes a Web Mercator-aligned ±50-mile corridor grid and interpolates hourly frames on an offscreen `<canvas>` across **Overall Risk**, **Wind**, **Rain**, and **Snow** with play/pause animation, opacity control, and an animated truck position marker.

### Dispatch & UX Enhancements
- **FMCSA Hours-of-Service (HOS) Mode**: Toggleable `11h/10h + 30m break` compliance shifts downstream checkpoint ETAs accurately across multi-day hauls and plots `30m Break` and `10h Rest Stop` markers on the map.
- **Departure Window Optimizer (`+0h` to `+24h`)**: Re-evaluates `+3h`, `+6h`, `+9h`, `+12h`, `+18h`, and `+24h` departure offsets against the already-fetched forecast horizon (**0 extra weather API calls**) and lets drivers apply a safer departure window with one click.
- **Interactive Milepost Hazard Profile (`RouteWeatherProfile.tsx`)**: SVG chart plotting wind, rain, or snow across route mileposts with dynamic load-rule threshold guides and clickable checkpoint dots that focus and open the map popup.
- **Fail-Open NWS Active Advisories (`nws_alerts.py`)**: Concurrently queries `api.weather.gov` across US corridors (CONUS, Alaska, Hawaii, Puerto Rico) with a 1.8s per-point timeout and 10-minute cache so non-US routes or NWS outages never block trip analysis.
- **Storm Demo Mode**: Deterministic moving storm front simulation (`weather_mode="demo_storm"`) requiring zero external weather calls, allowing instant verification of load escalations, No Travel advisories, and departure shifts regardless of current weather.
- **Copy Driver Brief & Day/Night Cab Map**: One-click formatted clipboard dispatch summary plus light/dark OpenFreeMap basemap switching and clickable route/checkpoint/HOS map popups.

---

## System Architecture

### High-Level Component Diagram

```mermaid
flowchart LR
    subgraph Client["Frontend SPA (React 19 + TypeScript + MapLibre GL JS)"]
        Form["DispatchForm &<br/>LocationAutocomplete"]
        Cards["RouteCardList &<br/>DepartureWindowStrip"]
        Profile["RouteWeatherProfile<br/>(SVG Milepost Chart)"]
        Map["RouteMap &<br/>ForecastSliderBar"]
        Heatmap["corridorHeatmap.ts<br/>(Web Mercator IDW + LUT)"]
    end

    subgraph Backend["Django 6 + DRF Backend (Gunicorn + WhiteNoise)"]
        Views["API Views<br/>/api/health · /api/geocode · /api/routes/analyze"]
        Val["AnalyzeRouteRequestSerializer"]
        Orch["analyzer.py<br/>(Trip Orchestrator)"]
        Geo["geocoding.py"]
        Rtg["routing.py"]
        Smp["sampling.py"]
        Cor["corridor.py"]
        Wx["weather.py"]
        NWS["nws_alerts.py"]
        Risk["risk_engine.py"]
        Cache[("FileBasedCache<br/>(Geo · Routes · Wx · NWS)")]
    end

    subgraph External["External APIs (Zero-Key Default + Optional TomTom)"]
        Photon["Photon / Nominatim<br/>(Geocoding)"]
        OSRM["OSRM Public API<br/>(or TomTom Truck API)"]
        OpenMeteo["Open-Meteo<br/>(Hourly Forecast)"]
        WeatherGov["NWS api.weather.gov<br/>(Active Alerts)"]
        OFM["OpenFreeMap<br/>(Vector Tiles)"]
    end

    Form -->|"GET /api/geocode/"| Views
    Form -->|"POST /api/routes/analyze/"| Views
    Views --> Val --> Orch
    Orch --> Geo --> Photon
    Orch --> Rtg --> OSRM
    Orch --> Smp
    Orch --> Cor
    Orch --> Wx --> OpenMeteo
    Orch --> NWS --> WeatherGov
    Orch --> Risk
    Geo -.-> Cache
    Rtg -.-> Cache
    Wx -.-> Cache
    NWS -.-> Cache
    Views -->|"JSON (Routes, Checkpoints, 49h Grid)"| Cards & Profile & Map
    Map --> Heatmap
    Map -->|"Vector Style & Tiles"| OFM
```

### End-to-End Request Lifecycle

```mermaid
sequenceDiagram
    actor Driver
    participant UI as React + MapLibre UI
    participant API as DRF AnalyzeRoutesView
    participant Geo as geocoding.py
    participant Rtg as routing.py
    participant Smp as sampling.py + corridor.py
    participant Pool as ThreadPoolExecutor
    participant Eng as risk_engine.py + analyzer.py

    Driver->>UI: Enter Origin, Destination, Departure, Load Weight, Interval
    UI->>API: POST /api/routes/analyze/
    API->>Geo: resolve_location(origin, destination)
    Geo-->>API: Normalized {label, lat, lon}
    API->>Rtg: fetch_three_routes(origin, dest, weight)
    Note over Rtg: Primary alternatives=3 + perpendicular<br/>corridor perturbation if < 3 distinct routes
    Rtg-->>API: Up to 3 RawRoutes (polylines + duration annotations)
    API->>Smp: Sample 10/25/50 mi checkpoints (+ HOS rests) & ±50 mi corridor grid
    Smp-->>API: Checkpoints with UTC ETAs + Corridor points
    par Concurrent Upstream I/O (or deterministic Storm Demo)
        API->>Pool: fetch_weather_for_points(checkpoints + corridor, min_utc..max_utc+24h)
        API->>Pool: fetch_corridor_nws_alerts(route geometries)
    end
    Pool-->>API: Batched UTC hourly series + NWS alerts
    API->>Eng: evaluate_departure_windows(+0h..+24h)
    API->>Eng: Evaluate checkpoint risk + load rules + rank routes
    API->>Eng: Build 49-hour (0–48h) corridor matrix
    Eng-->>UI: Complete JSON payload
    UI->>UI: Precompute K-nearest IDW weights on offscreen canvas
    UI-->>Driver: Ranked cards, SVG profile, risk-sliced routes & 60fps heatmap
```

### Backend Architecture (`backend/`)

- **`config/settings.py` & `config/urls.py`**:
  - Configures `FileBasedCache` in the OS temp directory (`MAX_ENTRIES=5000`), `CORS` for Vite dev (`localhost:5173`), and `WhiteNoise` (`CompressedManifestStaticFilesStorage` + `WHITENOISE_ROOT`) to serve the compiled React bundle from `frontend/dist` under a single process.
  - Non-`/api/*` paths fall through to `spa_index` so client routing works seamlessly.
- **`routing/serializers.py`**:
  - `LocationInputField` accepts either free-text strings, `"lat, lon"` strings, or structured `{label, lat, lon}` objects, rejecting booleans, non-finite floats, out-of-range coordinates, and overly long strings.
  - `AnalyzeRouteRequestSerializer` validates `load_weight_lbs` (`0 – 200,000`, finite), `interval_miles` (`10 | 25 | 50`), `hos_enabled`, `weather_mode` (`live | demo_storm`), and `departure_time` (`now - 24h` to `now + 12d` in UTC).
- **`routing/services/geocoding.py`**:
  - Checks `"lat, lon"` regex first, then `FileBasedCache` (`3600s` TTL), then Photon (`/api/` biased toward continental US), then Nominatim (`/search` protected by a `1.05s` `threading.Lock` rate limiter). Distinguishes upstream network outages (`502`) from unmatched queries (`400`).
- **`routing/services/routing.py`**:
  - Caches 3-route OSRM results for `3600s`. Requests `overview=full`, `geometries=polyline`, `annotations=duration`, `alternatives=3` with transient retry.
  - When TomTom (`TOMTOM_API_KEY`) is configured, queries native `travelMode=truck` with `vehicleWeight` in kg and falls back/tops-up with OSRM if needed.
  - Computes chord-scaled spatial separation (`_routes_are_distinct`) and spawns up to 2 parallel rounds of lateral perpendicular via-waypoints (`_perturbed_midpoints`) when fewer than 3 distinct corridors exist.
- **`routing/services/sampling.py`**:
  - Computes great-circle haversine distances and scales checkpoints cleanly to reported route miles so Voronoi `segment_miles` sum strictly to `route.distance_miles`.
  - Uses OSRM per-segment `segment_durations_s` when available and computes FMCSA HOS events (`30m` break after `8h` driving, `10h` rest after `11h` driving) from a single shared event schedule so `checkpoints[-1].eta_utc` and `route.eta_arrival_utc` match identically.
  - Simplifies polylines via Douglas-Peucker (`simplify_polyline`, `max_points=750`) for crisp, lightweight map rendering.
- **`routing/services/corridor.py`**:
  - Builds a bounding box padded by `±50 mi`, evaluates point-to-segment distance in local equirectangular miles across all 3 routes, and traverses cells in a snake pattern before capping at `75` unique points.
- **`routing/services/weather.py`**:
  - Snaps coordinates into `0.15°` (~10.4 mi) spatial buckets cached for `900s` per UTC hour, chunks requests up to 80 coordinates per Open-Meteo call across up to 4 worker threads with 3-attempt retry/backoff, normalizes missing arrays, converts `cm → in/hr` snowfall when reported in `cm`, and interpolates variables at exact checkpoint ETAs using `bisect_right`.
  - `build_demo_storm_weather_map` generates a deterministic moving storm core across the corridor bbox for zero-network Storm Demo verification.
- **`routing/services/nws_alerts.py`**:
  - Concurrently checks up to 6 representative points across US corridors (CONUS, Alaska, Hawaii, Puerto Rico) against `api.weather.gov/alerts/active` with a `1.8s` timeout, `600s` cache, and strict fail-open handling.
- **`routing/services/risk_engine.py` & `analyzer.py`**:
  - Pure, deterministic classification, load-escalation, Voronoi summarization, lexicographic route ranking, departure-window optimization (`+0h..+24h`), and forecast-horizon boundary checking.

### Frontend Architecture (`frontend/`)

- **`App.tsx`**: Manages trip inputs, `AbortController` concurrency (safe under React 19 `<StrictMode>`), mobile drawer visibility (`< 1024px`), playback timer (`240ms` per forecast hour), and synchronized `sliderHour` state driving both the heatmap and truck progress marker.
- **`DispatchForm.tsx` & `LocationAutocomplete.tsx`**: Debounced (`260ms`) keyboard-accessible (`ArrowUp`/`ArrowDown`/`Enter`/`Escape`) place autocomplete, origin/destination swap, corridor presets, load weight presets (`20k`/`35k`/`45k`), `10/25/50 mi` toggle, HOS checkbox, and `Live` vs. `Storm Demo` switch.
- **`RouteCardList.tsx`, `DepartureWindowStrip.tsx` & `RouteWeatherProfile.tsx`**: Ranked comparison cards with stacked proportional risk-exposure bars, expandable checkpoint logs, interactive SVG milepost hazard profile with dynamic load-rule guide lines, departure shift strip, NWS alert banner, and clipboard **Copy Driver Brief**.
- **`RouteMap.tsx`**: Manages the MapLibre GL JS instance, `ResizeObserver` for responsive mobile drawer transitions, Day/Night OpenFreeMap style switching, custom layer stack (heatmap raster → route casings → route lines → risk-colored curved segments → checkpoint circles & load-escalation rings → HOS rest stops → A/B endpoints → animated truck marker), and rich HTML checkpoint/HOS popups.

---

## Weather Risk, Load Rules & Ranking Math

### 1. Checkpoint Classification Thresholds

| Condition | Low (`1`) | Moderate (`2`) | High (`3`) | Severe (`4`) | No Travel (`5`) |
|---|---|---|---|---|---|
| **Wind (`mph`)** | `< 25` | `25 – 34` (`[25, 35)`) | `35 – 44` (`[35, 45)`) | `45 – 54` (`[45, 55)`) | `≥ 55` |
| **Rain (`in/hr`)** | `< 0.10` | `0.10 – 0.25` (`[0.10, 0.25)`) | `0.25 – 0.50` (`[0.25, 0.50)`) | `0.50 – 1.00` (`[0.50, 1.00]`) | `> 1.00` |
| **Snow (`in/hr`)** | `< 0.5` | `0.5 – 1.0` (`[0.5, 1.0)`) | `1.0 – 2.0` (`[1.0, 2.0)`) | `2.0 – 3.0` (`[2.0, 3.0]`) | `> 3.0` |

### 2. Commercial Load-Weight Crosswind Escalations

- **Wind `≥ 55 mph`** → **No Travel** for any load weight
- **Wind `45 – 54 mph` + Load `> 30,000 lb`** → Escalated from **Severe** to **No Travel**
- **Wind `35 – 44 mph` + Load `> 40,000 lb`** → Escalated from **High** to **Severe**

Checkpoint overall risk is `max(adjusted_wind_risk, rain_risk, snow_risk)`.

### 3. Voronoi Segment Miles & Route Ranking

Each checkpoint `i` at milepost `m_i` owns the midpoint-to-midpoint corridor span around it:

$$\text{left}_i = \begin{cases} 0 & i = 0 \\ \frac{m_{i-1} + m_i}{2} & i > 0 \end{cases}, \qquad \text{right}_i = \begin{cases} M_{\text{total}} & i = N - 1 \\ \frac{m_i + m_{i+1}}{2} & i < N - 1 \end{cases}$$

This guarantees $\sum_i \text{segment\_miles}_i = M_{\text{total}}$ with zero uncounted or double-counted miles. Routes are ranked lexicographically:

1. **Fewest `No Travel` miles** *(triggers `NO TRAVEL ADVISORY` banner if all 3 routes > 0)*
2. **Fewest `Severe` miles**
3. **Fewest `High` miles**
4. **Lowest distance-weighted average risk** (`1.0 – 5.0`)
5. **Shortest total travel time** (`duration_seconds`)

---

## Corridor Heatmap Engine (0–48h at 60fps)

Implemented in [`corridorHeatmap.ts`](frontend/src/utils/corridorHeatmap.ts):

1. **One-Time Precomputation per Trip**:
   - Projects the `±50 mi` corridor bbox into Web Mercator Y coordinates (`latToMercatorY`) on a `240 × 160` compute grid.
   - Masks out pixels outside `50 mi` of all 3 routes and applies linear feathering from `31 mi` (`0.62 × 50`) to `50 mi`.
   - Precomputes `K = 6` nearest corridor weather points and normalized Inverse Distance Weighting (`w = 1 / (d² + 18)`) weights into typed arrays (`Int32Array`, `Int16Array`, `Float32Array`).
2. **Per-Frame Update (`< 2 ms`)**:
   - Evaluates the `<= 75` corridor grid scalars for the active `sliderHour` (`0..48`) and `metric` (`risk | wind | rain | snow`), where `risk` uses `computeContinuousRiskScore` incorporating the active `load_weight_lbs`.
   - Maps interpolated `[0, 1]` values through a prebuilt 256-entry RGBA lookup table (`Uint8ClampedArray`), upscales smoothly to `480 × 320`, and triggers MapLibre `CanvasSource` texture upload.

---

## REST API Reference

### `GET /api/health/`
Readiness probe returning UTC timestamp and active routing provider (`"osrm"` or `"tomtom"`).

```json
{
  "status": "ok",
  "timestamp_utc": "2026-12-16T12:00:00+00:00",
  "routing_provider": "osrm"
}
```

### `GET /api/geocode/?q=<query>`
Searches places/addresses (minimum 2 characters, max 200 characters) or parses `"lat, lon"` directly.

```json
{
  "results": [
    {
      "label": "Chicago, Illinois, United States",
      "lat": 41.878114,
      "lon": -87.629798,
      "type": "city"
    }
  ]
}
```

### `POST /api/routes/analyze/`
Runs full routing, checkpoint sampling, weather interpolation, risk evaluation, departure optimization, NWS alert enrichment, and 49-hour heatmap generation.

**Request Body:**
```json
{
  "origin": { "label": "Chicago, Illinois, United States", "lat": 41.8781, "lon": -87.6298 },
  "destination": "Denver, Colorado",
  "departure_time": "2026-12-16T15:00:00Z",
  "load_weight_lbs": 35000,
  "interval_miles": 25,
  "hos_enabled": false,
  "weather_mode": "live"
}
```

**Status Codes:**
- `200 OK`: Returns `origin`, `destination`, `departure_utc`, `load_weight_lbs`, `interval_miles`, `hos_enabled`, `weather_mode`, `nws_alerts`, `departure_windows`, `advisories`, `routes` (ranked `#1..#3`), and `corridor_heatmap` (`hours: 49`).
- `400 Bad Request`: Validation error (invalid interval, out-of-range weight/coordinates, non-finite numbers, origin/destination `< 0.5 mi` apart, unresolvable location, or departure outside `-24h .. +12d`).
- `502 Bad Gateway`: Upstream routing, geocoding, or weather service unavailable.
- `500 Internal Server Error`: Unexpected internal error (`details` included only when `DJANGO_DEBUG=True`).

---

## Edge Cases & Fault-Tolerance Design

| Scenario | Handling |
|---|---|
| **Short-haul urban trips (`1–50 mi`)** | Chord-scaled distinctness threshold (`max(0.5, min(35, chord * 0.045))`) and proportional lateral perturbation (`2–145 mi`) keep urban highway alternatives instead of collapsing to 1 route. |
| **Long continental routes (`> 2,500 mi`)** | Point-to-segment corridor masking (`80` samples/route) + snake grid traversal prevent pinched gaps; `0.15°` Open-Meteo bucketing + 80-point chunking prevent burst/rate-limit errors. |
| **Route with `< 3` physical highways** | Safely ranks and renders `1` or `2` routes without crashing (`_explain_winner` handles single-route corridors). |
| **OSRM annotations omitted / truncated polyline** | `_extract_osrm_annotations` falls back to distance-proportional ETAs; `_decode_polyline` guards against truncated payloads; `_query_osrm` retries transient `429/502/503`/timeouts. |
| **FMCSA HOS shift boundaries (`8h` / `11h`)** | Single shared `_compute_hos_events` schedule drives both `hos_stops` and checkpoint `rest_sec`, keeping `checkpoints[-1].eta_utc == route.eta_arrival_utc`. |
| **Open-Meteo partial arrays or `cm` snow** | `_normalize_series` pads/truncates arrays to `len(times)`, clamps precipitation/wind `>= 0` (preserving sub-zero `temp_f`), and converts `cm → in/hr`. |
| **Departures near UTC midnight / 16d horizon** | Requests `past_days=1` near/before current UTC time; filters Departure Window Optimizer shifts past `+12d`; surfaces `forecast_horizon_note` if HOS ETAs exceed 16 days. |
| **Non-US routes or NWS outage** | `nws_alerts.py` skips non-US coordinates immediately and fails open on timeouts without impacting route analysis. |
| **React `<StrictMode>` & concurrent clicks** | `AbortController` cleans up stale fetches; `finally` checks active controller identity before clearing spinner; stale checkpoint focus resets per trip. |
| **Mobile (`< 1024px`) drawer & map resize** | `ResizeObserver` triggers `map.resize()` and deferred `fitBounds`/`easeTo` once the map container expands from `0px`; failed submits auto-reopen the rail to display errors. |

---

## Project Structure

```text
Spotter AI/
├── backend/
│   ├── config/
│   │   ├── settings.py          # Django, FileBasedCache, CORS, WhiteNoise, upstream URLs
│   │   ├── urls.py              # /api/* + SPA index fallback
│   │   └── wsgi.py
│   ├── routing/
│   │   ├── serializers.py       # Payload & coordinate validation
│   │   ├── urls.py              # health/, geocode/, routes/analyze/
│   │   ├── views.py             # DRF APIViews & error mapping
│   │   ├── services/
│   │   │   ├── analyzer.py      # Top-level trip orchestrator + departure windows
│   │   │   ├── corridor.py      # ±50 mi corridor grid generator
│   │   │   ├── geocoding.py     # Photon + Nominatim + lat/lon parser
│   │   │   ├── nws_alerts.py    # Fail-open US NWS active alerts
│   │   │   ├── risk_engine.py   # Thresholds, load rules, Voronoi summary, ranking
│   │   │   ├── routing.py       # OSRM + lateral perturbation + optional TomTom
│   │   │   ├── sampling.py      # 10/25/50 mi ETA sampling, HOS stops, Douglas-Peucker
│   │   │   └── weather.py       # Batched Open-Meteo client, interpolation, Storm Demo
│   │   └── tests/               # 28 Django unit & API integration tests
│   ├── .env.example
│   ├── manage.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/routingApi.ts
│   │   ├── components/
│   │   │   ├── ControlPanel/    # DispatchForm.tsx, LocationAutocomplete.tsx
│   │   │   ├── HeatmapBar/      # ForecastSliderBar.tsx
│   │   │   ├── Map/             # RouteMap.tsx
│   │   │   └── RouteCards/      # RouteCardList.tsx, DepartureWindowStrip.tsx, RouteWeatherProfile.tsx
│   │   ├── types/routing.ts
│   │   ├── utils/               # corridorHeatmap.ts, riskColors.ts, routeGeometry.ts, formatters.ts
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── package.json
│   └── vite.config.ts           # Dev server proxy /api -> 127.0.0.1:8000
├── Dockerfile                   # Multi-stage Node 22 + Python 3.13 container
├── render.yaml                  # Free Render Blueprint spec
├── build.sh                     # Build helper script
└── README.md
```

---

## Local Development & Testing

### Prerequisites
- Python `3.12+`
- Node.js `20+`

### 1. Backend Setup & Tests

```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
python manage.py test routing -v 2
python manage.py runserver 8000
```

### 2. Frontend Setup, Tests & Typecheck

```bash
cd frontend
npm install
npm run test
npx tsc -b --noEmit
npm run dev
```

Open `http://localhost:5173` (Vite proxies `/api/*` to `http://127.0.0.1:8000`).

### 3. Production Single-Service Mode (Matches Docker/Render)

```bash
cd frontend && npm run build
cd ../backend && python manage.py collectstatic --noinput && python manage.py runserver 8000
```

Open `http://127.0.0.1:8000`.

### Environment Variables (`backend/.env`)

See [`backend/.env.example`](backend/.env.example):
- `DJANGO_DEBUG`: `True` locally, `False` in production.
- `DJANGO_SECRET_KEY`: Set a strong secret in production.
- `DJANGO_ALLOWED_HOSTS`: Comma-separated hostnames (default `localhost,127.0.0.1,.onrender.com`).
- `CORS_ALLOWED_ORIGINS`: Comma-separated dev origins.
- `TOMTOM_API_KEY`: Optional commercial truck routing key (leave blank for free OSRM).
- `OSRM_BASE_URL`, `PHOTON_BASE_URL`, `NOMINATIM_BASE_URL`, `OPEN_METEO_BASE_URL`: Upstream overrides.

---

## Docker & Free Render Deployment

This repository includes [`Dockerfile`](Dockerfile) and [`render.yaml`](render.yaml) for single-service `$0` hosting on Render (no database add-on required):

1. Push the repository to GitHub.
2. In the Render Dashboard, select **New → Blueprint** and connect the repository.
3. Render builds the multi-stage Docker image (`node:22-alpine` builds `frontend/dist`, `python:3.13-slim` serves `/api/*` and the SPA via Gunicorn + WhiteNoise) and checks `/api/health/`.
4. *(Optional)* Set `TOMTOM_API_KEY` in Render Environment Variables to switch routing from OSRM to commercial TomTom Truck routing.

---

## 5–10 Minute Loom Walkthrough Guide

1. **0:00 – 1:00 | Problem & Architecture**: Introduce the React + TypeScript + MapLibre + Django stack, zero-key APIs (`OSRM`, `Open-Meteo`, `Photon`, `OpenFreeMap`), and single-service deployment.
2. **1:00 – 3:00 | Route Generation & Checkpoint Sampling**: Load *Chicago → Denver*, toggle `10 / 25 / 50 mi` sampling and `HOS Rests (11h/10h)`, and show how every checkpoint carries its own ETA-interpolated weather in UTC.
3. **3:00 – 5:00 | Risk Rules & Load Weight Escalation**: Switch to `Storm Demo` (or a stormy corridor), step load weight between `20k`, `35k` (`>30,000 lb` rule), and `45k` (`>40,000 lb` rule), click checkpoints on the SVG profile or map to inspect load-rule badges, and show the Departure Window Optimizer (`+3h..+24h`).
4. **5:00 – 7:00 | 0–48h Corridor Heatmap Performance**: Scrub and play the `0–48h` timeline across `Overall Risk`, `Wind`, `Rain`, and `Snow`, highlighting the precomputed Web Mercator IDW `<canvas>` overlay and animated truck marker.
5. **7:00 – 8:30 | Code Quality & Tests**: Show [`risk_engine.py`](backend/routing/services/risk_engine.py), [`corridorHeatmap.ts`](frontend/src/utils/corridorHeatmap.ts), and run `python manage.py test routing -v 2` alongside `npm run test`.

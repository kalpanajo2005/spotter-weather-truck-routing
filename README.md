# Spotter RouteShield — Weather-Aware Truck Routing

A full-stack **React + TypeScript + MapLibre GL JS + Django REST Framework** application that helps commercial truck drivers and dispatchers choose the safest, fastest corridor using **real-time route alternatives**, **ETA-synchronized weather forecasts**, **load-weight crosswind rules**, **US NWS alerts**, and a **0–48h corridor weather heatmap**.

**Live App:** https://spotter-weather-truck-routing-ga27.onrender.com/  
*(Hosted on Render Free Tier — if idle for 15+ minutes, the first load takes ~50–90 seconds to wake up.)*

---

## Core Features

- **Up to 3 Distinct Routes:** Fetches highway alternatives from OSRM (or TomTom Truck API when `TOMTOM_API_KEY` is configured), generating lateral corridor alternatives when only one highway is returned.
- **ETA-Synchronized Checkpoints:** Samples routes every `10`, `25`, or `50` miles and evaluates weather at each checkpoint's **predicted UTC arrival time** (with optional FMCSA `11h/10h + 30m` Hours-of-Service rest stops).
- **Load-Weight Crosswind Escalation:** Escalates wind severity automatically for heavy trailers (`>30,000 lb` and `>40,000 lb` thresholds).
- **Safety-First Ranking & Departure Optimizer:** Ranks routes by fewest **No Travel** → **Severe** → **High** miles → lowest average risk → shortest time, and checks `+3h` to `+24h` departure offsets for safer windows.
- **0–48h Interactive Heatmap & Milepost Profile:** Smooth `60fps` Web Mercator corridor heatmap (**Risk**, **Wind**, **Rain**, **Snow**), animated truck marker, clickable SVG milepost chart, and active **US NWS Advisories**.
- **100% Real-World Data (+ Optional Storm Demo):** Defaults to live geocoding (Photon/Nominatim), highway routing (OSRM/TomTom), hourly weather forecasts (Open-Meteo with MET Norway fallback), and US NWS alerts, with a toggleable `Storm Demo` mode for testing storm rules on calm days.

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | React 19, TypeScript, Tailwind CSS v4, Vite 6, MapLibre GL JS v5 |
| **Backend** | Python 3.13, Django 6.1, Django REST Framework, Gunicorn, WhiteNoise |
| **Routing & Geocoding** | OSRM (`router.project-osrm.org`), Photon, Nominatim fallback, optional TomTom |
| **Weather & Map Tiles** | Open-Meteo (MET Norway fallback), NWS (`api.weather.gov`), OpenFreeMap vector tiles |

---

## Architecture & Request Flow

### System Architecture

```mermaid
flowchart LR
    UI["React + MapLibre UI"] -->|"REST JSON"| API["Django + DRF API"]
    API -->|"Routes"| OSRM["OSRM / TomTom"]
    API -->|"Places"| Geo["Photon / Nominatim"]
    API -->|"Hourly Forecast"| Wx["Open-Meteo / MET Norway"]
    API -->|"US Alerts"| NWS["NWS Weather.gov"]
    API -->|"Cache"| Tmp["FileBasedCache"]
    UI -->|"Vector Tiles"| Map["OpenFreeMap"]
```

### Trip Analysis Pipeline

```mermaid
flowchart TD
    A["1. Validate Origin, Destination, Departure, Load & Interval"] --> B["2. Resolve Coordinates & Fetch up to 3 Routes"]
    B --> C["3. Sample 10/25/50 mi Checkpoints with UTC ETAs + Corridor Grid"]
    C --> D["4. Fetch Batched Hourly Weather & US NWS Alerts Concurrently"]
    D --> E["5. Apply Load Rules, Rank Routes & Check +0h..+24h Windows"]
    E --> F["6. Render Ranked Cards, Milepost Chart & 48h Heatmap"]
```

---

## Risk Thresholds & Ranking

| Condition | Low (1) | Moderate (2) | High (3) | Severe (4) | No Travel (5) |
|---|---|---|---|---|---|
| **Wind (`mph`)** | `< 25` | `25 to <35` | `35 to <45` | `45 to <55` | `>= 55` |
| **Rain (`in/hr`)** | `< 0.10` | `0.10 to <0.25` | `0.25 to <0.50` | `0.50 to 1.00` | `> 1.00` |
| **Snow (`in/hr`)** | `< 0.5` | `0.5 to <1.0` | `1.0 to <2.0` | `2.0 to 3.0` | `> 3.0` |

- **Load > 30,000 lb:** `45 – 54 mph` wind escalates from **Severe** to **No Travel**.
- **Load > 40,000 lb:** `35 – 44 mph` wind escalates from **High** to **Severe**.
- **Route Ranking Priority:** Fewest `No Travel` miles → fewest `Severe` miles → fewest `High` miles → lowest weighted average risk → shortest duration.

---

## API Endpoints

| Method & Path | Purpose |
|---|---|
| `GET /api/health/` | Health probe returning status, UTC timestamp, and active routing provider |
| `GET /api/geocode/?q=<query>` | Place autocomplete and `"lat, lon"` coordinate parsing |
| `POST /api/routes/analyze/` | Full route generation, ETA weather analysis, NWS alerts, and 48h heatmap grid |

---

## Project Structure

```text
├── backend/
│   ├── config/                # Django settings, URLs (API + SPA fallback), WSGI
│   ├── routing/
│   │   ├── services/          # analyzer, routing, sampling, corridor, weather, nws_alerts, risk_engine, geocoding
│   │   ├── tests/             # 28 backend unit & API integration tests
│   │   ├── serializers.py
│   │   ├── urls.py
│   │   └── views.py
│   ├── .env.example
│   ├── manage.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/               # Backend API client
│   │   ├── components/        # DispatchForm, RouteMap, RouteCardList, RouteWeatherProfile, ForecastSliderBar
│   │   ├── types/
│   │   └── utils/             # corridorHeatmap, riskColors, routeGeometry, formatters
│   └── package.json
├── Dockerfile                 # Multi-stage Node 22 + Python 3.13 build
└── render.yaml                # Render Free Blueprint configuration
```

---

## Local Setup & Testing

**Prerequisites:** Python `3.12+` and Node.js `20+`.

### 1. Backend
```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install -r requirements.txt
python manage.py test routing -v 2
python manage.py runserver 8000
```

### 2. Frontend
```bash
cd frontend
npm install
npm run test
npx tsc -b --noEmit
npm run dev
```
Open `http://localhost:5173` (Vite proxies `/api/*` to `http://127.0.0.1:8000`).

---

## Deployment (Docker + Render Free Tier)

1. Push this repository to GitHub.
2. In **Render Dashboard**, choose **New → Blueprint** and connect the repository.
3. Deploy using [render.yaml](render.yaml) and [Dockerfile](Dockerfile) — builds `frontend/dist` and serves both the SPA and `/api/*` from one container via Gunicorn + WhiteNoise.

**Key Environment Variables** (see [backend/.env.example](backend/.env.example)):
- `DJANGO_DEBUG` (`True` locally, `False` in production)
- `DJANGO_SECRET_KEY` (generated automatically on Render)
- `DJANGO_ALLOWED_HOSTS` (`.onrender.com,localhost,127.0.0.1`)
- `TOMTOM_API_KEY` *(optional — leave blank for free OSRM routing)*

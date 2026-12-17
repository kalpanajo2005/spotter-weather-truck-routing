"""API endpoint validation and end-to-end orchestration tests with mocked external services."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIClient

from routing.services.routing import RawRoute


class RoutingApiTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()

    def test_health_endpoint(self):
        resp = self.client.get("/api/health/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ok")

    @patch("routing.views.geocode_search")
    def test_geocode_endpoint(self, mock_geo):
        mock_geo.return_value = [{"label": "Chicago, IL, US", "lat": 41.8781, "lon": -87.6298, "type": "city"}]
        resp = self.client.get("/api/geocode/?q=Chicago")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["results"]), 1)

    def test_analyze_rejects_invalid_interval_and_negative_weight(self):
        resp = self.client.post(
            "/api/routes/analyze/",
            {
                "origin": {"label": "Chicago", "lat": 41.8781, "lon": -87.6298},
                "destination": {"label": "Denver", "lat": 39.7392, "lon": -104.9903},
                "load_weight_lbs": -500,
                "interval_miles": 15,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 400)

    def test_analyze_rejects_boolean_coords_and_identical_endpoints(self):
        resp_bool = self.client.post(
            "/api/routes/analyze/",
            {
                "origin": {"label": "Bad", "lat": True, "lon": -87.6},
                "destination": {"label": "Denver", "lat": 39.7, "lon": -104.9},
                "load_weight_lbs": 30000,
                "interval_miles": 25,
            },
            format="json",
        )
        self.assertEqual(resp_bool.status_code, 400)

        resp_same = self.client.post(
            "/api/routes/analyze/",
            {
                "origin": {"label": "Chicago", "lat": 41.8781, "lon": -87.6298},
                "destination": {"label": "Chicago", "lat": 41.8781, "lon": -87.6298},
                "load_weight_lbs": 30000,
                "interval_miles": 25,
            },
            format="json",
        )
        self.assertEqual(resp_same.status_code, 400)

    @patch("routing.services.analyzer.fetch_weather_for_points")
    @patch("routing.services.analyzer.fetch_three_routes")
    def test_analyze_end_to_end_with_mocked_routing_and_weather(self, mock_routes, mock_weather):
        dep = datetime.now(timezone.utc) + timedelta(hours=1)
        mock_routes.return_value = [
            RawRoute(
                name="Route A",
                provider="osrm",
                coordinates=[[-88.0, 41.8], [-89.0, 41.8], [-90.0, 41.8]],
                distance_meters=168_000,
                duration_seconds=6000,
            ),
            RawRoute(
                name="Route B",
                provider="osrm",
                coordinates=[[-88.0, 41.8], [-89.0, 42.3], [-90.0, 41.8]],
                distance_meters=185_000,
                duration_seconds=6800,
            ),
            RawRoute(
                name="Route C",
                provider="osrm",
                coordinates=[[-88.0, 41.8], [-89.0, 41.2], [-90.0, 41.8]],
                distance_meters=190_000,
                duration_seconds=7100,
            ),
        ]

        def fake_weather(points, min_utc, max_utc):
            times = [dep + timedelta(hours=h) for h in range(52)]
            out = {}
            for lat, lon in points:
                # Route A (lat ~41.8) gets 48 mph wind (Severe, escalated to No Travel at >30,000 lb)
                # Route B (lat > 42.0) stays calm 15 mph wind
                # Route C (lat < 41.5) gets 38 mph wind (High)
                wind = 48.0 if abs(lat - 41.8) < 0.05 and abs(lon - (-89.0)) < 0.6 else (38.0 if lat < 41.5 else 15.0)
                out[(lat, lon)] = {
                    "times": times,
                    "wind_mph": [wind] * 52,
                    "gust_mph": [wind + 8.0] * 52,
                    "rain_in_hr": [0.0] * 52,
                    "snow_in_hr": [0.0] * 52,
                    "precip_in_hr": [0.0] * 52,
                    "temp_f": [42.0] * 52,
                    "weather_code": [3] * 52,
                }
            return out

        mock_weather.side_effect = fake_weather

        resp = self.client.post(
            "/api/routes/analyze/",
            {
                "origin": {"label": "Origin", "lat": 41.8, "lon": -88.0},
                "destination": {"label": "Dest", "lat": 41.8, "lon": -90.0},
                "departure_time": dep.isoformat(),
                "load_weight_lbs": 35_000,
                "interval_miles": 25,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(len(body["routes"]), 3)
        # Route B (calmest) should be recommended #1, Route C #2, Route A (No Travel escalated) #3
        self.assertEqual(body["routes"][0]["name"], "Route B")
        self.assertTrue(body["routes"][0]["is_recommended"])
        self.assertEqual(body["routes"][2]["name"], "Route A")
        self.assertGreater(body["routes"][2]["risk_summary"]["no_travel_miles"], 0.0)
        self.assertEqual(body["corridor_heatmap"]["hours"], 49)

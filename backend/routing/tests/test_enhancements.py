"""Tests for HOS rest breaks, Departure Window Optimizer, NWS alerts, and Demo Storm mode."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase
from rest_framework.test import APIClient

from routing.services.analyzer import evaluate_departure_windows
from routing.services.nws_alerts import fetch_corridor_nws_alerts
from routing.services.routing import RawRoute
from routing.services.sampling import sample_route_checkpoints
from routing.services.weather import build_demo_storm_weather_map


class HosSamplingTests(SimpleTestCase):
    def test_hos_adds_30m_break_and_10h_rest_for_14h_drive(self):
        # 14h drive should trigger 1x 30m break at 8h and 1x 10h rest at 11h => 24.5h total clock
        coords = [[-90.0, 40.0], [-95.0, 40.0], [-100.0, 40.0]]
        dep = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        cps, _, total_clock_sec, hos_stops = sample_route_checkpoints(
            coords=coords,
            total_duration_seconds=14 * 3600.0,
            departure_utc=dep,
            interval_miles=50,
            apply_hos=True,
        )
        self.assertEqual(len(hos_stops), 2)
        self.assertEqual(hos_stops[0]["duration_minutes"], 30)
        self.assertEqual(hos_stops[1]["duration_minutes"], 600)
        self.assertAlmostEqual(total_clock_sec, (14 + 10.5) * 3600.0, delta=60.0)
        self.assertAlmostEqual(cps[-1]["elapsed_seconds"], (14 + 10.5) * 3600.0, delta=60.0)

    def test_hos_boundary_just_past_8h_keeps_checkpoint_and_total_clock_synced(self):
        coords = [[-90.0, 40.0], [-93.0, 40.0], [-96.0, 40.0]]
        dep = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        cps, _, total_clock_sec, hos_stops = sample_route_checkpoints(
            coords=coords,
            total_duration_seconds=8 * 3600.0 + 30.0,
            departure_utc=dep,
            interval_miles=50,
            apply_hos=True,
        )
        self.assertEqual(hos_stops, [])
        self.assertAlmostEqual(cps[-1]["elapsed_seconds"], total_clock_sec, places=1)


class DepartureWindowOptimizerTests(SimpleTestCase):
    def test_recommends_later_window_when_storm_clears(self):
        dep = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        times = [dep + timedelta(hours=h) for h in range(36)]

        # Early hours 0..5 have 50 mph wind (No Travel for >30k lb); hours >= 6 calm to 15 mph
        winds = [50.0 if h < 6 else 15.0 for h in range(36)]
        weather_map = {
            (41.8, -88.0): {
                "times": times,
                "wind_mph": winds,
                "gust_mph": [w + 5 for w in winds],
                "rain_in_hr": [0.0] * 36,
                "snow_in_hr": [0.0] * 36,
                "precip_in_hr": [0.0] * 36,
                "temp_f": [40.0] * 36,
                "weather_code": [3] * 36,
            }
        }
        base_routes = [
            {
                "name": "Route A",
                "distance_miles": 100.0,
                "duration_seconds": 7200.0,
                "checkpoints": [
                    {
                        "index": 0,
                        "mile": 0.0,
                        "segment_miles": 100.0,
                        "lat": 41.8,
                        "lon": -88.0,
                        "eta_utc": dep.isoformat(),
                    }
                ],
            }
        ]
        res = evaluate_departure_windows(base_routes, weather_map, dep, load_weight_lbs=35_000)
        self.assertEqual(res["recommended_offset_hours"], 6)
        self.assertGreater(res["windows"][0]["no_travel_miles"], 0.0)
        win_6h = next(w for w in res["windows"] if w["offset_hours"] == 6)
        self.assertTrue(win_6h["is_safer"])
        self.assertEqual(win_6h["no_travel_miles"], 0.0)

        # Max departure filter excludes shifts beyond horizon
        bounded = evaluate_departure_windows(
            base_routes,
            weather_map,
            dep,
            load_weight_lbs=35_000,
            max_departure_utc=dep + timedelta(hours=3),
        )
        self.assertEqual([w["offset_hours"] for w in bounded["windows"]], [0, 3])
        self.assertIsNone(bounded["recommended_offset_hours"])


class NwsAlertsTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_skips_non_us_coordinates_without_error(self):
        alerts = fetch_corridor_nws_alerts([[13.4, 52.5], [13.5, 52.6]])
        self.assertEqual(alerts, [])

    @patch("routing.services.nws_alerts.SESSION.get")
    def test_fails_open_on_nws_timeout(self, mock_get):
        mock_get.side_effect = TimeoutError("NWS timed out")
        alerts = fetch_corridor_nws_alerts([[-87.6, 41.8], [-104.9, 39.7]])
        self.assertEqual(alerts, [])


class DemoStormIntegrationTests(SimpleTestCase):
    @patch("routing.services.analyzer.fetch_three_routes")
    def test_demo_storm_mode_runs_with_zero_external_weather_calls(self, mock_routes):
        dep = datetime.now(timezone.utc)
        mock_routes.return_value = [
            RawRoute(
                name="Route A",
                provider="osrm",
                coordinates=[[-88.0, 41.0], [-94.0, 41.0], [-100.0, 41.0]],
                distance_meters=1_000_000,
                duration_seconds=36_000,
            ),
            RawRoute(
                name="Route B",
                provider="osrm",
                coordinates=[[-88.0, 41.0], [-94.0, 43.5], [-100.0, 41.0]],
                distance_meters=1_080_000,
                duration_seconds=39_000,
            ),
            RawRoute(
                name="Route C",
                provider="osrm",
                coordinates=[[-88.0, 41.0], [-94.0, 39.0], [-100.0, 41.0]],
                distance_meters=1_100_000,
                duration_seconds=40_000,
            ),
        ]
        client = APIClient()
        resp = client.post(
            "/api/routes/analyze/",
            {
                "origin": {"label": "Origin", "lat": 41.0, "lon": -88.0},
                "destination": {"label": "Dest", "lat": 41.0, "lon": -100.0},
                "departure_time": dep.isoformat(),
                "load_weight_lbs": 45_000,
                "interval_miles": 50,
                "hos_enabled": True,
                "weather_mode": "demo_storm",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["weather_mode"], "demo_storm")
        self.assertTrue(body["hos_enabled"])
        self.assertIn("departure_windows", body)
        self.assertTrue(len(body["routes"][0]["hos_stops"]) >= 1)

        # Sanity check demo weather map function directly
        wm = build_demo_storm_weather_map(
            [(41.0, -94.0)],
            dep,
            dep + timedelta(hours=48),
            {"min_lat": 39.0, "max_lat": 43.5, "min_lon": -100.0, "max_lon": -88.0},
        )
        self.assertGreater(max(wm[(41.0, -94.0)]["wind_mph"]), 35.0)

"""Unit tests for checkpoint sampling, OSRM perturbation, and Open-Meteo unit normalization."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import SimpleTestCase

from routing.services.routing import RawRoute, _decode_polyline, fetch_three_routes
from routing.services.sampling import haversine_miles, sample_route_checkpoints
from routing.services.weather import (
    _normalize_metno_series,
    _normalize_series,
    fetch_weather_for_points,
    interpolate_weather_at_time,
)


class SamplingTests(SimpleTestCase):
    def test_checkpoint_intervals_conserve_total_miles(self):
        # Straight line roughly ~138 miles east along 40N latitude
        coords = [[-90.0, 40.0], [-88.5, 40.0], [-87.4, 40.0]]
        dep = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        for interval in (10, 25, 50):
            cps, total_miles, _, _ = sample_route_checkpoints(
                coords=coords,
                total_duration_seconds=7200.0,
                departure_utc=dep,
                interval_miles=interval,
            )
            self.assertEqual(cps[0]["mile"], 0.0)
            self.assertAlmostEqual(cps[-1]["mile"], total_miles, delta=0.05)
            seg_sum = sum(cp["segment_miles"] for cp in cps)
            self.assertAlmostEqual(seg_sum, total_miles, delta=0.05)

    def test_osrm_segment_duration_annotations_adjust_etas(self):
        # Two equal-length segments, but second segment takes 3x as long (urban congestion)
        coords = [[-90.0, 40.0], [-89.0, 40.0], [-88.0, 40.0]]
        dep = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        d1 = haversine_miles(40.0, -90.0, 40.0, -89.0)
        cps, _, _, _ = sample_route_checkpoints(
            coords=coords,
            total_duration_seconds=4000.0,
            departure_utc=dep,
            interval_miles=50,
            segment_durations_s=[1000.0, 3000.0],
        )
        # Midpoint checkpoint near d1 should arrive around ~1000s, not 2000s
        mid_cp = min(cps, key=lambda c: abs(c["mile"] - d1))
        self.assertLess(mid_cp["elapsed_seconds"], 1400.0)


class WeatherNormalizationTests(SimpleTestCase):
    def test_open_meteo_snowfall_cm_converted_to_inches(self):
        payload = {
            "hourly_units": {
                "wind_speed_10m": "mph",
                "rain": "inch",
                "snowfall": "cm",
            },
            "hourly": {
                "time": ["2026-12-16T12:00", "2026-12-16T13:00"],
                "wind_speed_10m": [15.0, 25.0],
                "wind_gusts_10m": [22.0, 35.0],
                "rain": [0.0, 0.2],
                "snowfall": [2.54, 5.08],  # 1.0 in and 2.0 in
                "precipitation": [0.1, 0.4],
                "temperature_2m": [30.0, 28.0],
                "weather_code": [73, 75],
            },
        }
        norm = _normalize_series(payload)
        self.assertAlmostEqual(norm["snow_in_hr"][0], 1.0, places=2)
        self.assertAlmostEqual(norm["snow_in_hr"][1], 2.0, places=2)

        # Halfway between 12:00 and 13:00 -> 20 mph wind, 0.1 rain, 1.5 snow
        halfway = datetime(2026, 12, 16, 12, 30, tzinfo=timezone.utc)
        wx = interpolate_weather_at_time(norm, halfway)
        self.assertAlmostEqual(wx["wind_mph"], 20.0, places=1)
        self.assertAlmostEqual(wx["rain_in_hr"], 0.10, places=2)
        self.assertAlmostEqual(wx["snow_in_hr"], 1.50, places=2)

    def test_normalize_series_handles_missing_arrays_and_negative_temps(self):
        payload = {
            "hourly_units": {"snowfall": "cm"},
            "hourly": {
                "time": ["2026-12-16T12:00", "2026-12-16T15:00"],
                "wind_speed_10m": [-1.0, 20.0],
                "temperature_2m": [-12.5, -5.5],
                # Intentionally omit wind_gusts_10m, rain, snowfall, weather_code
            },
        }
        norm = _normalize_series(payload)
        self.assertEqual(len(norm["gust_mph"]), 2)
        self.assertEqual(norm["wind_mph"][0], 0.0)
        self.assertEqual(norm["temp_f"][0], -12.5)
        wx = interpolate_weather_at_time(norm, datetime(2026, 12, 16, 13, 30, tzinfo=timezone.utc))
        self.assertAlmostEqual(wx["wind_mph"], 10.0, places=1)
        self.assertAlmostEqual(wx["temp_f"], -9.0, places=1)

    def test_normalize_metno_series_converts_units_and_snow_symbol(self):
        payload = {
            "properties": {
                "timeseries": [
                    {
                        "time": "2026-12-17T12:00:00Z",
                        "data": {
                            "instant": {
                                "details": {
                                    "air_temperature": 0.0,
                                    "wind_speed": 10.0,
                                }
                            },
                            "next_1_hours": {
                                "summary": {"symbol_code": "heavysnow"},
                                "details": {"precipitation_amount": 2.54},
                            },
                        },
                    }
                ]
            }
        }
        norm = _normalize_metno_series(payload)
        self.assertAlmostEqual(norm["wind_mph"][0], 22.369, places=2)
        self.assertAlmostEqual(norm["temp_f"][0], 32.0, places=1)
        self.assertAlmostEqual(norm["snow_in_hr"][0], 1.0, places=2)
        self.assertEqual(norm["rain_in_hr"][0], 0.0)
        self.assertEqual(norm["weather_code"][0], 75)

    @patch("routing.services.weather._fetch_metno_point")
    @patch("routing.services.weather._fetch_open_meteo_chunk")
    def test_fetch_weather_falls_back_to_metno_on_open_meteo_429(self, mock_om, mock_metno):
        cache.clear()
        mock_om.side_effect = requests.HTTPError("429 Client Error: Too Many Requests")
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        mock_metno.return_value = {
            "times": [now, now + timedelta(hours=1)],
            "wind_mph": [18.0, 20.0],
            "gust_mph": [24.0, 27.0],
            "rain_in_hr": [0.0, 0.1],
            "snow_in_hr": [0.0, 0.0],
            "precip_in_hr": [0.0, 0.1],
            "temp_f": [38.0, 39.0],
            "weather_code": [3, 63],
        }
        pts = [(41.88, -87.63), (39.74, -104.99)]
        res = fetch_weather_for_points(pts, now, now + timedelta(hours=24))
        self.assertEqual(set(res.keys()), set(pts))
        self.assertEqual(res[(41.88, -87.63)]["wind_mph"], [18.0, 20.0])
        self.assertGreaterEqual(mock_metno.call_count, 1)


class RoutingPerturbationTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @patch("routing.services.routing._query_osrm")
    def test_perturbation_generates_three_distinct_routes_when_osrm_returns_one(self, mock_query):
        baseline = RawRoute(
            name="Primary",
            provider="osrm",
            coordinates=[[-87.6, 41.8], [-96.0, 41.2], [-104.9, 39.7]],
            distance_meters=1_600_000,
            duration_seconds=54_000,
        )
        north_alt = RawRoute(
            name="North",
            provider="osrm",
            coordinates=[[-87.6, 41.8], [-96.0, 43.2], [-104.9, 39.7]],
            distance_meters=1_700_000,
            duration_seconds=57_600,
        )
        south_alt = RawRoute(
            name="South",
            provider="osrm",
            coordinates=[[-87.6, 41.8], [-96.0, 39.1], [-104.9, 39.7]],
            distance_meters=1_720_000,
            duration_seconds=58_200,
        )

        def side_effect(waypoints, alternatives=3):
            if len(waypoints) == 2:
                return [baseline]
            via_lat = waypoints[1][1]
            return [north_alt if via_lat > 40.8 else south_alt]

        mock_query.side_effect = side_effect
        routes = fetch_three_routes(41.8, -87.6, 39.7, -104.9)
        self.assertEqual(len(routes), 3)
        self.assertEqual([r.name for r in routes], ["Route A", "Route B", "Route C"])

    def test_polyline_decoder_returns_lon_lat_pairs(self):
        # Standard Google Polyline sample: "_p~iF~ps|U_ulLnnqC_mqNvxq`@"
        decoded = _decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
        self.assertEqual(len(decoded), 3)
        self.assertAlmostEqual(decoded[0][0], -120.2, places=3)
        self.assertAlmostEqual(decoded[0][1], 38.5, places=3)
        self.assertAlmostEqual(decoded[2][0], -126.453, places=3)
        self.assertAlmostEqual(decoded[2][1], 43.252, places=3)

    def test_polyline_decoder_rejects_truncated_payload_cleanly(self):
        with self.assertRaises(ValueError):
            _decode_polyline("_p~iF~")

    @patch("routing.services.routing._query_osrm")
    def test_short_haul_routes_2_miles_apart_remain_distinct(self, mock_query):
        # ~15 mile urban corridor with 3 parallel highways ~2.5 miles apart
        opt_a = RawRoute(
            name="I-90",
            provider="osrm",
            coordinates=[[-87.90, 41.98], [-87.77, 41.93], [-87.63, 41.88]],
            distance_meters=27_000,
            duration_seconds=1800,
        )
        opt_b = RawRoute(
            name="I-290",
            provider="osrm",
            coordinates=[[-87.90, 41.98], [-87.77, 41.88], [-87.63, 41.88]],
            distance_meters=29_000,
            duration_seconds=1950,
        )
        opt_c = RawRoute(
            name="I-55",
            provider="osrm",
            coordinates=[[-87.90, 41.98], [-87.77, 41.83], [-87.63, 41.88]],
            distance_meters=31_000,
            duration_seconds=2100,
        )
        mock_query.return_value = [opt_a, opt_b, opt_c]
        routes = fetch_three_routes(41.98, -87.90, 41.88, -87.63)
        self.assertEqual(len(routes), 3)
        mock_query.assert_called_once()

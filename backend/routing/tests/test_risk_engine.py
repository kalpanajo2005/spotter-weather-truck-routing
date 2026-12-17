"""Unit tests for weather risk thresholds, load weight escalations, and route ranking."""

from django.test import SimpleTestCase

from routing.services.risk_engine import (
    RiskLevel,
    classify_rain,
    classify_snow,
    classify_wind,
    evaluate_checkpoint_risk,
    rank_and_recommend_routes,
    summarize_route_risk,
)


class RiskThresholdsTests(SimpleTestCase):
    def test_wind_thresholds(self):
        self.assertEqual(classify_wind(0.0), RiskLevel.LOW)
        self.assertEqual(classify_wind(24.9), RiskLevel.LOW)
        self.assertEqual(classify_wind(25.0), RiskLevel.MODERATE)
        self.assertEqual(classify_wind(34.9), RiskLevel.MODERATE)
        self.assertEqual(classify_wind(35.0), RiskLevel.HIGH)
        self.assertEqual(classify_wind(44.9), RiskLevel.HIGH)
        self.assertEqual(classify_wind(45.0), RiskLevel.SEVERE)
        self.assertEqual(classify_wind(54.9), RiskLevel.SEVERE)
        self.assertEqual(classify_wind(55.0), RiskLevel.NO_TRAVEL)
        self.assertEqual(classify_wind(72.0), RiskLevel.NO_TRAVEL)

    def test_rain_thresholds(self):
        self.assertEqual(classify_rain(0.0), RiskLevel.LOW)
        self.assertEqual(classify_rain(0.09), RiskLevel.LOW)
        self.assertEqual(classify_rain(0.10), RiskLevel.MODERATE)
        self.assertEqual(classify_rain(0.24), RiskLevel.MODERATE)
        self.assertEqual(classify_rain(0.25), RiskLevel.HIGH)
        self.assertEqual(classify_rain(0.49), RiskLevel.HIGH)
        self.assertEqual(classify_rain(0.50), RiskLevel.SEVERE)
        self.assertEqual(classify_rain(1.00), RiskLevel.SEVERE)
        self.assertEqual(classify_rain(1.01), RiskLevel.NO_TRAVEL)

    def test_snow_thresholds(self):
        self.assertEqual(classify_snow(0.0), RiskLevel.LOW)
        self.assertEqual(classify_snow(0.49), RiskLevel.LOW)
        self.assertEqual(classify_snow(0.5), RiskLevel.MODERATE)
        self.assertEqual(classify_snow(0.99), RiskLevel.MODERATE)
        self.assertEqual(classify_snow(1.0), RiskLevel.HIGH)
        self.assertEqual(classify_snow(1.99), RiskLevel.HIGH)
        self.assertEqual(classify_snow(2.0), RiskLevel.SEVERE)
        self.assertEqual(classify_snow(3.0), RiskLevel.SEVERE)
        self.assertEqual(classify_snow(3.01), RiskLevel.NO_TRAVEL)

    def test_load_weight_escalation_rules(self):
        # >= 55 mph is No Travel regardless of empty/light load
        res_light = evaluate_checkpoint_risk(55.0, 0.0, 0.0, load_weight_lbs=1000)
        self.assertEqual(res_light.overall_risk, RiskLevel.NO_TRAVEL)

        # 45-54 mph + <= 30,000 lb remains Severe
        res_30k = evaluate_checkpoint_risk(48.0, 0.0, 0.0, load_weight_lbs=30_000)
        self.assertEqual(res_30k.overall_risk, RiskLevel.SEVERE)
        self.assertFalse(res_30k.load_rule_applied)

        # 45-54 mph + > 30,000 lb escalates to No Travel
        res_over_30k = evaluate_checkpoint_risk(48.0, 0.0, 0.0, load_weight_lbs=30_001)
        self.assertEqual(res_over_30k.overall_risk, RiskLevel.NO_TRAVEL)
        self.assertTrue(res_over_30k.load_rule_applied)

        # 35-44 mph + <= 40,000 lb remains High
        res_40k = evaluate_checkpoint_risk(40.0, 0.0, 0.0, load_weight_lbs=40_000)
        self.assertEqual(res_40k.overall_risk, RiskLevel.HIGH)
        self.assertFalse(res_40k.load_rule_applied)

        # 35-44 mph + > 40,000 lb escalates to Severe
        res_over_40k = evaluate_checkpoint_risk(40.0, 0.0, 0.0, load_weight_lbs=40_001)
        self.assertEqual(res_over_40k.overall_risk, RiskLevel.SEVERE)
        self.assertTrue(res_over_40k.load_rule_applied)

    def test_combined_max_hazard(self):
        # Moderate wind + Severe snow => Severe overall dominated by snow
        res = evaluate_checkpoint_risk(28.0, 0.05, 2.2, load_weight_lbs=25_000)
        self.assertEqual(res.overall_risk, RiskLevel.SEVERE)
        self.assertEqual(res.dominant_hazard, "snow")


class RouteRecommendationTests(SimpleTestCase):
    def _make_route(
        self,
        name: str,
        duration_seconds: float,
        no_travel_mi: float = 0.0,
        severe_mi: float = 0.0,
        high_mi: float = 0.0,
        avg_risk: float = 1.0,
    ) -> dict:
        return {
            "name": name,
            "duration_seconds": duration_seconds,
            "risk_summary": {
                "no_travel_miles": no_travel_mi,
                "severe_miles": severe_mi,
                "high_miles": high_mi,
                "moderate_miles": 0.0,
                "low_miles": 100.0,
                "average_risk": avg_risk,
            },
        }

    def test_ranking_avoids_no_travel_then_severe_then_high_then_avg_then_time(self):
        r_no_travel = self._make_route("Route A", duration_seconds=3600, no_travel_mi=10.0)
        r_severe = self._make_route("Route B", duration_seconds=3800, severe_mi=25.0)
        r_high = self._make_route("Route C", duration_seconds=4000, high_mi=25.0)
        ranked = rank_and_recommend_routes([r_no_travel, r_severe, r_high])
        self.assertEqual([r["name"] for r in ranked], ["Route C", "Route B", "Route A"])
        self.assertTrue(ranked[0]["is_recommended"])

    def test_ranking_tiebreaks_by_average_risk_then_travel_time(self):
        r_low_avg_slower = self._make_route("Route A", duration_seconds=7200, avg_risk=1.2)
        r_high_avg_faster = self._make_route("Route B", duration_seconds=6000, avg_risk=1.5)
        r_low_avg_fastest = self._make_route("Route C", duration_seconds=6500, avg_risk=1.2)
        ranked = rank_and_recommend_routes([r_low_avg_slower, r_high_avg_faster, r_low_avg_fastest])
        self.assertEqual([r["name"] for r in ranked], ["Route C", "Route A", "Route B"])
        self.assertIn("fastest travel time", ranked[0]["recommendation_reason"].lower())

    def test_summarize_route_risk_weighted_average(self):
        checkpoints = [
            {"segment_miles": 50.0, "risk_level": 1, "wind_mph": 10.0, "rain_in_hr": 0.0, "snow_in_hr": 0.0},
            {"segment_miles": 50.0, "risk_level": 3, "wind_mph": 38.0, "rain_in_hr": 0.0, "snow_in_hr": 0.0},
        ]
        summary = summarize_route_risk(checkpoints, total_miles=100.0)
        self.assertEqual(summary["low_miles"], 50.0)
        self.assertEqual(summary["high_miles"], 50.0)
        self.assertAlmostEqual(summary["average_risk"], 2.0, places=3)

    def test_ranking_handles_zero_second_ties_and_sub_tenth_mile_deltas(self):
        r1 = self._make_route("Route A", duration_seconds=7200)
        r2 = self._make_route("Route B", duration_seconds=7210)
        ranked_tie = rank_and_recommend_routes([r1, r2])
        self.assertIn("tied on weather risk and travel time", ranked_tie[0]["recommendation_reason"].lower())
        self.assertNotIn("1m faster", ranked_tie[0]["recommendation_reason"].lower())

        r_clean = self._make_route("Route A", duration_seconds=7200, no_travel_mi=0.0)
        r_tiny = self._make_route("Route B", duration_seconds=7000, no_travel_mi=0.03)
        ranked_tiny = rank_and_recommend_routes([r_clean, r_tiny])
        self.assertIn("<0.1", ranked_tiny[0]["recommendation_reason"])
        self.assertIn("<0.1", ranked_tiny[1]["recommendation_reason"])

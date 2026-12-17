"""Weather risk classification, load-weight escalation, and route ranking engine."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class RiskLevel(IntEnum):
    """Discrete checkpoint weather risk tiers matching assessment rules."""

    LOW = 1
    MODERATE = 2
    HIGH = 3
    SEVERE = 4
    NO_TRAVEL = 5

    @property
    def label(self) -> str:
        return RISK_LABELS[self]

    @property
    def slug(self) -> str:
        return RISK_SLUGS[self]


RISK_LABELS: dict[RiskLevel, str] = {
    RiskLevel.LOW: "Low",
    RiskLevel.MODERATE: "Moderate",
    RiskLevel.HIGH: "High",
    RiskLevel.SEVERE: "Severe",
    RiskLevel.NO_TRAVEL: "No Travel",
}

RISK_SLUGS: dict[RiskLevel, str] = {
    RiskLevel.LOW: "low",
    RiskLevel.MODERATE: "moderate",
    RiskLevel.HIGH: "high",
    RiskLevel.SEVERE: "severe",
    RiskLevel.NO_TRAVEL: "no_travel",
}


@dataclass(frozen=True, slots=True)
class CheckpointRiskEvaluation:
    """Detailed risk breakdown for a single checkpoint."""

    base_wind_risk: RiskLevel
    adjusted_wind_risk: RiskLevel
    rain_risk: RiskLevel
    snow_risk: RiskLevel
    overall_risk: RiskLevel
    dominant_hazard: str
    load_rule_applied: bool
    load_rule_reason: str | None


def classify_wind(wind_mph: float) -> RiskLevel:
    """Classify 10m wind speed (mph) into base risk tier."""
    wind = max(0.0, float(wind_mph))
    if wind >= 55.0:
        return RiskLevel.NO_TRAVEL
    if wind >= 45.0:
        return RiskLevel.SEVERE
    if wind >= 35.0:
        return RiskLevel.HIGH
    if wind >= 25.0:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_rain(rain_in_hr: float) -> RiskLevel:
    """Classify liquid rain rate (in/hr) into risk tier."""
    rain = max(0.0, float(rain_in_hr))
    if rain > 1.00:
        return RiskLevel.NO_TRAVEL
    if rain >= 0.50:
        return RiskLevel.SEVERE
    if rain >= 0.25:
        return RiskLevel.HIGH
    if rain >= 0.10:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_snow(snow_in_hr: float) -> RiskLevel:
    """Classify snowfall rate (in/hr) into risk tier."""
    snow = max(0.0, float(snow_in_hr))
    if snow > 3.0:
        return RiskLevel.NO_TRAVEL
    if snow >= 2.0:
        return RiskLevel.SEVERE
    if snow >= 1.0:
        return RiskLevel.HIGH
    if snow >= 0.5:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def apply_load_rules(
    wind_mph: float,
    base_wind_risk: RiskLevel,
    load_weight_lbs: float,
) -> tuple[RiskLevel, str | None]:
    """Apply commercial truck load-weight escalation rules for crosswinds."""
    wind = max(0.0, float(wind_mph))
    weight = max(0.0, float(load_weight_lbs))

    if wind >= 55.0:
        return RiskLevel.NO_TRAVEL, None

    if 45.0 <= wind < 55.0 and weight > 30_000.0:
        return (
            RiskLevel.NO_TRAVEL,
            "45–54 mph wind with >30,000 lb load → escalated Severe to No Travel",
        )

    if 35.0 <= wind < 45.0 and weight > 40_000.0:
        return (
            RiskLevel.SEVERE,
            "35–44 mph wind with >40,000 lb load → escalated High to Severe",
        )

    return base_wind_risk, None


def evaluate_checkpoint_risk(
    wind_mph: float,
    rain_in_hr: float,
    snow_in_hr: float,
    load_weight_lbs: float,
) -> CheckpointRiskEvaluation:
    """Evaluate combined checkpoint weather risk incorporating load weight rules."""
    base_wind = classify_wind(wind_mph)
    adjusted_wind, load_reason = apply_load_rules(wind_mph, base_wind, load_weight_lbs)
    rain_risk = classify_rain(rain_in_hr)
    snow_risk = classify_snow(snow_in_hr)

    overall = max(adjusted_wind, rain_risk, snow_risk)

    if overall == RiskLevel.LOW:
        dominant_hazard = "clear"
    else:
        candidates = [
            (adjusted_wind, "wind"),
            (snow_risk, "snow"),
            (rain_risk, "rain"),
        ]
        # Prefer showing wind/load hazard first if tied at max severity
        dominant_hazard = max(candidates, key=lambda item: int(item[0]))[1]

    return CheckpointRiskEvaluation(
        base_wind_risk=base_wind,
        adjusted_wind_risk=adjusted_wind,
        rain_risk=rain_risk,
        snow_risk=snow_risk,
        overall_risk=overall,
        dominant_hazard=dominant_hazard,
        load_rule_applied=load_reason is not None,
        load_rule_reason=load_reason,
    )


def summarize_route_risk(checkpoints: list[dict], total_miles: float) -> dict:
    """Aggregate miles per risk tier and compute distance-weighted average risk."""
    miles_by_level: dict[RiskLevel, float] = {level: 0.0 for level in RiskLevel}
    weighted_sum = 0.0
    measured_miles = 0.0
    load_escalations = 0
    max_wind_mph = 0.0
    max_rain_in_hr = 0.0
    max_snow_in_hr = 0.0
    max_risk = RiskLevel.LOW

    for cp in checkpoints:
        seg_miles = float(cp.get("segment_miles", 0.0))
        level = RiskLevel(int(cp["risk_level"]))
        miles_by_level[level] += seg_miles
        weighted_sum += int(level) * seg_miles
        measured_miles += seg_miles
        if cp.get("load_rule_applied"):
            load_escalations += 1
        max_wind_mph = max(max_wind_mph, float(cp.get("wind_mph", 0.0)))
        max_rain_in_hr = max(max_rain_in_hr, float(cp.get("rain_in_hr", 0.0)))
        max_snow_in_hr = max(max_snow_in_hr, float(cp.get("snow_in_hr", 0.0)))
        if level > max_risk:
            max_risk = level

    denom = measured_miles if measured_miles > 0 else max(total_miles, 1e-6)
    average_risk = round(weighted_sum / denom, 3)

    return {
        "low_miles": round(miles_by_level[RiskLevel.LOW], 2),
        "moderate_miles": round(miles_by_level[RiskLevel.MODERATE], 2),
        "high_miles": round(miles_by_level[RiskLevel.HIGH], 2),
        "severe_miles": round(miles_by_level[RiskLevel.SEVERE], 2),
        "no_travel_miles": round(miles_by_level[RiskLevel.NO_TRAVEL], 2),
        "average_risk": average_risk,
        "max_risk_level": int(max_risk),
        "max_risk_label": max_risk.label,
        "load_escalations": load_escalations,
        "peak_wind_mph": round(max_wind_mph, 1),
        "peak_rain_in_hr": round(max_rain_in_hr, 2),
        "peak_snow_in_hr": round(max_snow_in_hr, 2),
    }


def _ranking_key(route: dict) -> tuple[float, float, float, float, float]:
    """
    4-tier route preference (plus avoiding No Travel miles first):
      0. Fewest No Travel miles
      1. Fewest Severe miles
      2. Fewest High miles
      3. Lowest average risk
      4. Shortest travel time
    """
    summary = route["risk_summary"]
    return (
        round(summary["no_travel_miles"], 2),
        round(summary["severe_miles"], 2),
        round(summary["high_miles"], 2),
        round(summary["average_risk"], 3),
        round(float(route["duration_seconds"]), 1),
    )


def _format_duration_compact(seconds: float) -> str:
    total_mins = max(1, int(round(seconds / 60)))
    hours, mins = divmod(total_mins, 60)
    if hours == 0:
        return f"{mins}m"
    return f"{hours}h {mins}m"


def _format_duration_delta(seconds: float) -> str:
    if seconds < 30.0:
        return "<1m"
    return _format_duration_compact(seconds)


def _format_miles_compact(miles: float) -> str:
    if 0.0 < miles < 0.05:
        return "<0.1"
    return f"{miles:.1f}"


def _explain_winner(winner: dict, runners_up: list[dict]) -> str:
    """Generate a transparent explanation of which ranking rule selected the winner."""
    ws = winner["risk_summary"]
    if not runners_up:
        if ws["no_travel_miles"] > 0:
            return (
                f"Only available route; encounters {_format_miles_compact(ws['no_travel_miles'])} mi of "
                "No Travel weather."
            )
        return "Selected as best available corridor."

    next_best = runners_up[0]
    ns = next_best["risk_summary"]

    if ws["no_travel_miles"] == 0 and ns["no_travel_miles"] > 0:
        return (
            f"Avoids all No Travel conditions (alternative hits {_format_miles_compact(ns['no_travel_miles'])} "
            "No Travel mi)."
        )
    if round(ws["no_travel_miles"], 2) < round(ns["no_travel_miles"], 2):
        return (
            f"Minimizes No Travel exposure ({_format_miles_compact(ws['no_travel_miles'])} mi vs "
            f"{_format_miles_compact(ns['no_travel_miles'])} mi)."
        )
    if round(ws["severe_miles"], 2) < round(ns["severe_miles"], 2):
        return (
            f"Fewest Severe miles ({_format_miles_compact(ws['severe_miles'])} mi vs "
            f"{_format_miles_compact(ns['severe_miles'])} mi on {next_best['name']})."
        )
    if round(ws["high_miles"], 2) < round(ns["high_miles"], 2):
        return (
            f"Fewest High-risk miles ({_format_miles_compact(ws['high_miles'])} mi vs "
            f"{_format_miles_compact(ns['high_miles'])} mi on {next_best['name']})."
        )
    if round(ws["average_risk"], 3) < round(ns["average_risk"], 3):
        return (
            f"Lowest average route risk ({ws['average_risk']:.2f} vs "
            f"{ns['average_risk']:.2f} on {next_best['name']})."
        )

    time_diff_sec = max(0.0, float(next_best["duration_seconds"]) - float(winner["duration_seconds"]))
    if time_diff_sec < 30.0:
        return (
            f"Tied on weather risk and travel time "
            f"({_format_duration_compact(winner['duration_seconds'])})."
        )
    return (
        f"Tied on weather risk profile; fastest travel time "
        f"({_format_duration_compact(winner['duration_seconds'])}, "
        f"{_format_duration_delta(time_diff_sec)} faster than {next_best['name']})."
    )


def rank_and_recommend_routes(routes: list[dict]) -> list[dict]:
    """Sort routes by the safety-first hierarchy and annotate recommendation metadata."""
    sorted_routes = sorted(routes, key=_ranking_key)
    for idx, route in enumerate(sorted_routes, start=1):
        route["rank"] = idx
        route["is_recommended"] = idx == 1

    if sorted_routes:
        winner = sorted_routes[0]
        winner["recommendation_reason"] = _explain_winner(winner, sorted_routes[1:])
        for alt in sorted_routes[1:]:
            ws = winner["risk_summary"]
            asum = alt["risk_summary"]
            if asum["no_travel_miles"] > ws["no_travel_miles"]:
                alt["recommendation_reason"] = (
                    f"+{_format_miles_compact(asum['no_travel_miles'] - ws['no_travel_miles'])} more No Travel mi than #1"
                )
            elif asum["severe_miles"] > ws["severe_miles"]:
                alt["recommendation_reason"] = (
                    f"+{_format_miles_compact(asum['severe_miles'] - ws['severe_miles'])} more Severe mi than #1"
                )
            elif asum["high_miles"] > ws["high_miles"]:
                alt["recommendation_reason"] = (
                    f"+{_format_miles_compact(asum['high_miles'] - ws['high_miles'])} more High-risk mi than #1"
                )
            elif asum["average_risk"] > ws["average_risk"]:
                alt["recommendation_reason"] = (
                    f"Higher avg risk ({asum['average_risk']:.2f} vs {ws['average_risk']:.2f})"
                )
            else:
                extra = max(0.0, float(alt["duration_seconds"]) - float(winner["duration_seconds"]))
                if extra < 30.0:
                    alt["recommendation_reason"] = "Tied on weather risk and travel time with #1"
                else:
                    alt["recommendation_reason"] = (
                        f"+{_format_duration_delta(extra)} longer travel time than #1"
                    )

    return sorted_routes

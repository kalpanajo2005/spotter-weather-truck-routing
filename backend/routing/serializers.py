"""DRF serializers validating trip routing and geocoding payloads."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from rest_framework import serializers


class LocationInputField(serializers.Field):
    """Accept either a free-text query string or a structured {label, lat, lon} dict."""

    def to_internal_value(self, data):
        if isinstance(data, str):
            cleaned = data.strip()
            if not cleaned:
                raise serializers.ValidationError("Location string cannot be empty.")
            if len(cleaned) > 250:
                raise serializers.ValidationError("Location query is too long (max 250 characters).")
            return cleaned
        if isinstance(data, dict):
            lat = data.get("lat")
            lon = data.get("lon")
            label = str(data.get("label") or "").strip()[:250]
            if lat is not None and lon is not None:
                if isinstance(lat, bool) or isinstance(lon, bool):
                    raise serializers.ValidationError("Coordinates must be numeric.")
                try:
                    lat_f = float(lat)
                    lon_f = float(lon)
                except (TypeError, ValueError) as exc:
                    raise serializers.ValidationError("Coordinates must be numeric.") from exc
                if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
                    raise serializers.ValidationError("Coordinates must be finite numbers.")
                if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0):
                    raise serializers.ValidationError("Coordinates out of geographic range.")
                return {"label": label, "lat": lat_f, "lon": lon_f}
            if label:
                return {"label": label}
        raise serializers.ValidationError("Expected a location string or {label, lat, lon} object.")


class AnalyzeRouteRequestSerializer(serializers.Serializer):
    """Validate origin, destination, departure datetime, load weight, and sampling interval."""

    origin = LocationInputField()
    destination = LocationInputField()
    departure_time = serializers.DateTimeField(required=False, allow_null=True)
    load_weight_lbs = serializers.FloatField(min_value=0.0, max_value=200_000.0)
    interval_miles = serializers.ChoiceField(choices=[10, 25, 50], default=25)
    hos_enabled = serializers.BooleanField(default=False)
    weather_mode = serializers.ChoiceField(choices=["live", "demo_storm"], default="live")

    def validate_load_weight_lbs(self, value: float) -> float:
        if not math.isfinite(value):
            raise serializers.ValidationError("Load weight must be a finite number.")
        return value

    def validate_departure_time(self, value: datetime | None) -> datetime:
        if value is None:
            return datetime.now(timezone.utc)
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        dt_utc = dt.astimezone(timezone.utc)
        now_utc = datetime.now(timezone.utc)
        if dt_utc < now_utc - timedelta(hours=24):
            raise serializers.ValidationError(
                "Departure time cannot be more than 24 hours in the past."
            )
        if dt_utc > now_utc + timedelta(days=12):
            raise serializers.ValidationError(
                "Departure time must be within the next 12 days for forecast coverage."
            )
        return dt_utc

    def validate(self, attrs):
        if not attrs.get("departure_time"):
            attrs["departure_time"] = datetime.now(timezone.utc)
        return attrs

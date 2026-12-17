"""REST API views for health checks, geocoding autocomplete, and trip weather-risk analysis."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import requests
from django.conf import settings
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import AnalyzeRouteRequestSerializer
from .services.analyzer import analyze_trip
from .services.geocoding import geocode_search

logger = logging.getLogger(__name__)


class HealthView(APIView):
    """Lightweight readiness probe."""

    def get(self, _request: Request) -> Response:
        return Response(
            {
                "status": "ok",
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "routing_provider": "tomtom" if settings.TOMTOM_API_KEY else "osrm",
            }
        )


class GeocodeView(APIView):
    """Search places/addresses via Photon + Nominatim fallback."""

    def get(self, request: Request) -> Response:
        query = (request.query_params.get("q") or "").strip()[:200]
        if len(query) < 2:
            return Response({"results": []})
        results = geocode_search(query, limit=6)
        return Response({"results": results})


class AnalyzeRoutesView(APIView):
    """Generate 3 routes, sample checkpoint weather, evaluate load/risk rules, and rank routes."""

    def post(self, request: Request) -> Response:
        serializer = AnalyzeRouteRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"error": "Invalid request parameters.", "details": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        data = serializer.validated_data
        try:
            result = analyze_trip(
                origin_input=data["origin"],
                destination_input=data["destination"],
                departure_utc=data["departure_time"],
                load_weight_lbs=float(data["load_weight_lbs"]),
                interval_miles=int(data["interval_miles"]),
                hos_enabled=bool(data.get("hos_enabled", False)),
                weather_mode=str(data.get("weather_mode", "live")),
            )
            return Response(result, status=status.HTTP_200_OK)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except requests.RequestException as exc:
            logger.exception("Upstream API request failed during route analysis")
            return Response(
                {
                    "error": "Upstream routing or weather service is temporarily unavailable. Please retry.",
                    "details": str(exc),
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except Exception as exc:
            logger.exception("Unexpected error during route analysis")
            payload: dict[str, object] = {"error": "Failed to analyze route weather risk."}
            if settings.DEBUG:
                payload["details"] = str(exc)
            return Response(
                payload,
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

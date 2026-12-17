"""URL routes for the routing API."""

from django.urls import path

from .views import AnalyzeRoutesView, GeocodeView, HealthView

urlpatterns = [
    path("health/", HealthView.as_view(), name="api-health"),
    path("geocode/", GeocodeView.as_view(), name="api-geocode"),
    path("routes/analyze/", AnalyzeRoutesView.as_view(), name="api-routes-analyze"),
]

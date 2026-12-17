"""Root URL configuration for Spotter Weather-Aware Truck Routing."""

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.urls import include, path, re_path


def spa_index(_request):
    """Serve compiled React SPA index.html when present in frontend/dist."""
    index_path = settings.FRONTEND_DIST_DIR / "index.html"
    if index_path.exists():
        return HttpResponse(index_path.read_text(encoding="utf-8"), content_type="text/html")
    return JsonResponse(
        {
            "status": "backend-ready",
            "message": "Frontend build not found at frontend/dist. Run the Vite dev server or build the frontend.",
        }
    )


urlpatterns = [
    path("api/", include("routing.urls")),
    re_path(r"^(?!api/).*$", spa_index, name="spa-index"),
]

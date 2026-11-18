"""Liveness and readiness probes."""
from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView


class HealthView(APIView):
    """Liveness: is the process up? No dependencies touched."""

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def get(self, request):
        return JsonResponse({"status": "ok"})


class ReadyView(APIView):
    """Readiness: can we serve traffic? Checks the database and cache, and says which idempotency backend is in use
    (IDEM-FS-01 Part C: `redis`, or `filesystem` - the fallback that must never be live in production)."""

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def get(self, request):
        checks = {"database": "down", "cache": "unknown"}

        # 1. Database check
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            checks["database"] = "up"
        except Exception:  # noqa: BLE001 - any DB failure means not ready
            return JsonResponse({"status": "unavailable", **checks}, status=503)

        # 2. Cache check
        try:
            cache.set("health_check_ping", "pong", 5)
            val = cache.get("health_check_ping")
            checks["cache"] = "up" if val == "pong" else "degraded"
        except Exception:  # noqa: BLE001
            checks["cache"] = "degraded"

        # 3. Idempotency backend: reported, not gated. The staging checklist and smoke.sh require "redis".
        try:
            from apps.pipeline.idempotency import idempotency_guard

            checks["idempotency"] = idempotency_guard.backend()
        except Exception:  # noqa: BLE001
            checks["idempotency"] = "unknown"

        return JsonResponse({"status": "ready", **checks})

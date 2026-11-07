"""Tests for Phase 07: Production Backend & Infrastructure.

Covers:
- Liveness and Readiness probes (/v1/health, /v1/live, /v1/ready)
- Degraded / failure modes for readiness probes
- Correlation-ID propagation via middleware
- Structured access logging
- Background Celery task execution for agent runs
- Async run resumption API
"""
from __future__ import annotations

import logging
from unittest.mock import MagicMock, patch
import uuid

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import RequestFactory
from django.urls import reverse
import pytest
from rest_framework.test import APIClient

from apps.agents.models import AgentRun, RunStatus
from apps.agents.tasks import execute_agent_run_task
from apps.core.context import correlation_id_var
from apps.core.middleware import CORRELATION_HEADER, CorrelationIdMiddleware, RequestLoggingMiddleware
from apps.organisations.models import default_organization_for

User = get_user_model()


@pytest.mark.django_db
def test_liveness_probes(client: APIClient):
    # Test both /v1/health and /v1/live
    res_health = client.get(reverse("health"))
    assert res_health.status_code == 200
    assert res_health.json() == {"status": "ok"}

    res_live = client.get(reverse("live"))
    assert res_live.status_code == 200
    assert res_live.json() == {"status": "ok"}


@pytest.mark.django_db
def test_readiness_probe_healthy(client: APIClient):
    res = client.get(reverse("ready"))
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ready"
    assert data["database"] == "up"
    assert "cache" in data


@pytest.mark.django_db
def test_readiness_probe_database_failure(client: APIClient):
    with patch.object(connection, "cursor", side_effect=Exception("Database connection timeout")):
        res = client.get(reverse("ready"))
        assert res.status_code == 503
        data = res.json()
        assert data["status"] == "unavailable"
        assert data["database"] == "down"


def test_correlation_id_middleware_generates_id():
    factory = RequestFactory()
    request = factory.get("/v1/health")

    def get_response(req):
        assert hasattr(req, "correlation_id")
        assert req.correlation_id is not None
        assert correlation_id_var.get() == req.correlation_id
        from django.http import HttpResponse
        return HttpResponse("OK")

    middleware = CorrelationIdMiddleware(get_response)
    response = middleware(request)

    assert response[CORRELATION_HEADER] == request.correlation_id
    assert len(response[CORRELATION_HEADER]) > 10


def test_correlation_id_middleware_echoes_existing_id():
    custom_trace_id = "trace-custom-" + uuid.uuid4().hex[:12]
    factory = RequestFactory()
    request = factory.get("/v1/health", HTTP_X_REQUEST_ID=custom_trace_id)

    def get_response(req):
        assert req.correlation_id == custom_trace_id
        assert correlation_id_var.get() == custom_trace_id
        from django.http import HttpResponse
        return HttpResponse("OK")

    middleware = CorrelationIdMiddleware(get_response)
    response = middleware(request)

    assert response[CORRELATION_HEADER] == custom_trace_id


def test_request_logging_middleware(caplog):
    factory = RequestFactory()
    request = factory.get("/v1/test-log")

    def get_response(req):
        from django.http import HttpResponse
        return HttpResponse("OK", status=200)

    middleware = RequestLoggingMiddleware(get_response)
    with caplog.at_level(logging.INFO, logger="salaar.request"):
        response = middleware(request)
        assert response.status_code == 200

    log_records = [r for r in caplog.records if r.name == "salaar.request"]
    assert len(log_records) >= 1
    assert getattr(log_records[0], "method", None) == "GET"
    assert getattr(log_records[0], "path", None) == "/v1/test-log"
    assert getattr(log_records[0], "status", None) == 200


@pytest.mark.django_db
def test_celery_execute_agent_run_task():
    user = User.objects.create_user(email="worker_founder@salaar.ai", password="password123")
    org = default_organization_for(user)

    run = AgentRun.objects.create(
        owner=user,
        organization=org,
        goal="Analyse cloud kitchen capex",
        status=RunStatus.INTERRUPTED,
        trace_id="test-trace-12345",
        plan=[{"node": "research"}],
    )

    with patch("apps.agents.orchestrator.AgentOrchestrator.resume") as mock_resume:
        mock_resume.return_value = [("step", {"node": "finalize", "status": "succeeded"})]

        result = execute_agent_run_task(str(run.id))
        assert result["run_id"] == str(run.id)
        assert mock_resume.called


@pytest.mark.django_db
def test_async_resume_api_dispatch():
    client = APIClient()
    user = User.objects.create_user(email="async_user@salaar.ai", password="password123")
    org = default_organization_for(user)
    client.force_authenticate(user=user)

    run = AgentRun.objects.create(
        owner=user,
        organization=org,
        goal="Async execution test",
        status=RunStatus.INTERRUPTED,
        plan=[{"node": "research"}],
    )

    with patch("apps.agents.tasks.execute_agent_run_task.delay") as mock_delay:
        mock_task = MagicMock()
        mock_task.id = "celery-task-uuid-999"
        mock_delay.return_value = mock_task

        res = client.post(reverse("run-resume", kwargs={"pk": run.id}), {"async": True}, format="json")
        assert res.status_code == 200
        data = res.json()
        assert data["resumed"] is True
        assert data["async"] is True
        assert data["task_id"] == "celery-task-uuid-999"
        mock_delay.assert_called_once_with(str(run.id))

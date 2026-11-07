# syntax=docker/dockerfile:1
#
# Two stages: a builder that resolves dependencies, and a runtime that carries only
# the result. The runtime runs as a non-root user and declares its own healthcheck,
# so the platform can tell a live container from a started one.
#
# NOTE: this file has not been built in the development sandbox (no container
# runtime available there). `apps/ops/tests/test_deploy_artifacts.py` validates its
# structure and that every COPY source exists; build it once in CI before you rely
# on it.

FROM python:3.12-slim AS builder
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential libpq-dev \
 && rm -rf /var/lib/apt/lists/*
COPY requirements/base.txt requirements/base.txt
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --upgrade pip \
 && /opt/venv/bin/pip install -r requirements/base.txt

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=config.settings.prod
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpq5 curl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 --shell /usr/sbin/nologin salaar
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY manage.py manage.py
COPY config/ config/
COPY apps/ apps/
COPY deploy/gunicorn.conf.py deploy/gunicorn.conf.py
RUN chown -R salaar:salaar /app
USER salaar
EXPOSE 8000
# Liveness only: the platform should not restart a container that is merely busy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/v1/health || exit 1
CMD ["gunicorn", "config.wsgi:application", "--config", "deploy/gunicorn.conf.py"]

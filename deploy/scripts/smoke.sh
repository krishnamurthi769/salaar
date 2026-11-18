#!/usr/bin/env bash
# Post-deploy smoke test. Run against a real URL after every release.
#
#   ./smoke.sh https://salaar.example.com
set -euo pipefail

BASE="${1:?usage: smoke.sh <base-url>}"

check() {
  local path="$1" expected="$2"
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' "${BASE}${path}")"
  if [ "${code}" != "${expected}" ]; then
    echo "FAIL ${path} -> ${code} (expected ${expected})" >&2
    exit 1
  fi
  echo "ok   ${path} -> ${code}"
}

check /v1/health 200
check /v1/ready 200
# IDEM-FS-01 Part C: the API must be on Redis. On the filesystem fallback a retry a minute later runs (and pays for)
# a finished request again, and nothing else reports it.
ready="$(curl -s "${BASE}/v1/ready")"
if ! printf '%s' "${ready}" | grep -Eq '"idempotency": *"redis"'; then
  echo "FAIL /v1/ready idempotency is not redis: ${ready}" >&2
  exit 1
fi
echo "ok   /v1/ready idempotency -> redis"
check /v1/billing/plans 200
# The chat endpoint must require authentication.
check /v1/chat 405
# Metrics must not be public.
check /v1/metrics 401

echo "smoke test passed"

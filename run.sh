#!/usr/bin/env bash
#
# SALAAR — run everything, one command (macOS / Linux).
#
# Applies migrations, runs the gate, then starts BOTH services: the interface in the
# background and the API in the foreground. Ctrl+C stops both.
#
#     ./run.sh
#
# First time on a machine? Run ./start.sh once instead. After that, this is all you need.
#
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$root"

api_port="${API_PORT:-8000}"
web_port="${WEB_PORT:-3000}"

say()  { printf '  %s\n' "$1"; }
ok()   { printf '  [ok] %s\n' "$1"; }
warn() { printf '  [!!] %s\n' "$1"; }

printf '\nSALAAR\n\n'

# ---------------------------------------------------------------- the venv
if [ ! -f ".venv/bin/activate" ]; then
  warn "No virtual environment here yet."
  printf '\n  Run this once first:  ./start.sh\n\n'
  exit 1
fi
# shellcheck disable=SC1091
. ".venv/bin/activate"
ok "environment ready"

if [ ! -f ".env" ]; then
  warn "No .env found. Run ./start.sh once to create one."
  exit 1
fi

# ---------------------------------------------------------------- database + gate
python manage.py migrate --settings=config.settings.dev >/dev/null
ok "database ready"

if ! python manage.py preflight --settings=config.settings.dev; then
  warn "preflight failed - fix the checks above"
  exit 1
fi

# ---------------------------------------------------------------- the interface
web_pid=""
if [ "${NO_WEB:-0}" != "1" ]; then
  ( cd frontend && python ../scripts/serve_web.py "$web_port" >/dev/null 2>&1 ) &   # UI-SERVE-01
  web_pid=$!
  ok "interface starting on http://localhost:$web_port"
fi

cleanup() {
  if [ -n "$web_pid" ]; then kill "$web_pid" 2>/dev/null || true; fi
}
trap cleanup EXIT INT TERM

# ---------------------------------------------------------------- the API
printf '\n  interface  http://localhost:%s\n' "$web_port"
printf '  API        http://localhost:%s/v1/health\n\n' "$api_port"
printf '  Press Ctrl+C to stop.\n\n'

python manage.py runserver "$api_port" --settings=config.settings.dev

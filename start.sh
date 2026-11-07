#!/usr/bin/env bash
#
# SALAAR — start the API (macOS / Linux).
#
# The twin of start.ps1. It creates the virtual environment if missing, installs
# dependencies, writes a working .env on first run, applies migrations, runs the
# deployment gate, and serves the API.
#
#     ./start.sh
#     SKIP_INSTALL=1 ./start.sh      # after the first run
#
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$root"

port="${PORT:-8000}"
skip_install="${SKIP_INSTALL:-0}"

say()  { printf '  %s\n' "$1"; }
ok()   { printf '  [ok] %s\n' "$1"; }
warn() { printf '  [!!] %s\n' "$1"; }
head() { printf '\n%s\n' "$1"; }

head "SALAAR - starting up"

# ---------------------------------------------------------------- 1. Python
python_bin=""
for candidate in python3.12 python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then python_bin="$candidate"; break; fi
done
if [ -z "$python_bin" ]; then
  warn "Python was not found. Install Python 3.12, then run this again."
  exit 1
fi
ok "python: $("$python_bin" --version 2>&1)"

# ---------------------------------------------------------------- 2. venv
venv="$root/.venv"
if [ ! -f "$venv/bin/activate" ]; then
  say "creating a virtual environment (one time, about a minute)"
  "$python_bin" -m venv "$venv"
  ok "virtual environment created at .venv"
else
  ok "virtual environment found"
fi
# shellcheck disable=SC1091
. "$venv/bin/activate"

# ---------------------------------------------------------------- 3. deps
if [ "$skip_install" != "1" ]; then
  say "installing dependencies (skip next time with SKIP_INSTALL=1)"
  # PIP_USER=0 because a machine with it set globally refuses a --user install
  # inside a virtualenv, and the failure reads like a broken script.
  PIP_USER=0 python -m pip install --upgrade pip --quiet
  PIP_USER=0 python -m pip install -r requirements/dev.txt --quiet
  ok "dependencies installed"
else
  say "skipping dependency install (SKIP_INSTALL=1)"
fi

# ---------------------------------------------------------------- 4. .env
if [ ! -f ".env" ]; then
  # Leave DATABASE_URL commented out, so a first run needs no PostgreSQL.
  # The template's signing key is a public placeholder, so each install gets its own.
  SIGNING_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(64))')"
  sed -E -e 's|^[[:space:]]*#?[[:space:]]*DATABASE_URL[[:space:]]*=.*$|# DATABASE_URL=postgres://salaar:salaar@localhost:5432/salaar|' \
    -e "s|^[[:space:]]*DJANGO_SECRET_KEY[[:space:]]*=.*$|DJANGO_SECRET_KEY=${SIGNING_KEY}|" \
    .env.example > .env
  ok ".env created with a unique signing key - running on SQLite"
  warn "to get real answers, add your model key to .env (see START.md)"
else
  ok ".env already exists - leaving it untouched"
fi

# ---------------------------------------------------------------- 5. database
say "applying migrations"
python manage.py migrate --settings=config.settings.dev
ok "database ready"

# ---------------------------------------------------------------- 6. the gate
say "preflight"
if ! python manage.py preflight --settings=config.settings.dev; then
  warn "preflight failed - fix the checks above before serving traffic"
  exit 1
fi

# ---------------------------------------------------------------- 7. serve
head "API   http://localhost:$port"
printf 'web   http://localhost:3000   - run ./web.sh in a second terminal\n\n'
python manage.py runserver "$port" --settings=config.settings.dev

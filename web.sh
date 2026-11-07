#!/usr/bin/env bash
#
# SALAAR — start the interface (macOS / Linux). A second terminal, alongside start.sh.
# The interface is a static app, so it needs no virtual environment.
#
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$root/frontend"

port="${PORT:-3000}"
printf '\nweb   http://localhost:%s\n' "$port"
printf '      sign in or create an account, then try the Wall tab\n\n'
python -m http.server "$port"

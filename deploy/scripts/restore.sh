#!/usr/bin/env bash
# Restore a backup. Deliberately awkward: it refuses to run without an explicit
# confirmation, because the failure mode is destroying production.
#
#   CONFIRM=yes ./restore.sh /backups/salaar-20260101T000000Z.dump
set -euo pipefail

FILE="${1:?usage: restore.sh <dump-file>}"
: "${DATABASE_URL:?DATABASE_URL must be set}"

if [ "${CONFIRM:-}" != "yes" ]; then
  echo "Refusing to restore without CONFIRM=yes. This overwrites the target database." >&2
  exit 2
fi

echo "verifying archive"
pg_restore --list "${FILE}" > /dev/null

echo "restoring into the target database"
pg_restore --clean --if-exists --no-owner --no-privileges \
  --dbname="${DATABASE_URL}" "${FILE}"

echo "restore complete; run the preflight before serving traffic:"
echo "  python manage.py preflight"

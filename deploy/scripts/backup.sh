#!/usr/bin/env bash
# Take a compressed logical backup of the database.
#
#   ./backup.sh /backups
#
# Uses the connection string already in the environment; it never takes credentials
# as arguments, so they do not end up in a process list.
set -euo pipefail

DEST="${1:-/backups}"
: "${DATABASE_URL:?DATABASE_URL must be set}"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FILE="${DEST}/salaar-${STAMP}.dump"

mkdir -p "${DEST}"
echo "backing up to ${FILE}"
pg_dump --format=custom --no-owner --no-privileges --dbname="${DATABASE_URL}" --file="${FILE}"

# Verify the archive is readable before declaring success.
pg_restore --list "${FILE}" > /dev/null
echo "backup verified: $(du -h "${FILE}" | cut -f1)"

# Keep 14 days.
find "${DEST}" -name 'salaar-*.dump' -type f -mtime +14 -delete

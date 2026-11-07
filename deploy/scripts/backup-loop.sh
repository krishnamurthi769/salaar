#!/usr/bin/env sh
# Daily backup loop for the single-VM compose deployment.
set -eu
INTERVAL="${BACKUP_INTERVAL_SECONDS:-86400}"
while true; do
  /scripts/backup.sh /backups || echo "backup failed" >&2
  sleep "${INTERVAL}"
done

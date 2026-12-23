#!/usr/bin/env bash
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPOSE_FILE="${SCRIPT_DIR}/compose.yaml"
BACKUP_DIR="/opt/yunshu/backups"
KEEP_DAYS=7
TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
TARGET="${BACKUP_DIR}/yunshu-${TIMESTAMP}.sql.gz"
TMP_TARGET="${TARGET}.tmp"

mkdir -p "${BACKUP_DIR}"

cleanup() {
  rm -f "${TMP_TARGET}"
}
trap cleanup EXIT

docker compose -f "${COMPOSE_FILE}" exec -T mysql \
  sh -c 'mysqldump --single-transaction --routines --triggers --hex-blob --no-tablespaces --set-gtid-purged=OFF -u root -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"' \
  | gzip -9 > "${TMP_TARGET}"

mv "${TMP_TARGET}" "${TARGET}"
find "${BACKUP_DIR}" -type f -name 'yunshu-*.sql.gz' -mtime "+${KEEP_DAYS}" -delete

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Backup completed: ${TARGET}"

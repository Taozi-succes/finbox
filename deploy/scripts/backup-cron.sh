#!/usr/bin/env bash
set -euo pipefail

# FinBox 每日定时自动加密备份脚本模板（建议配合 crontab: 0 2 * * *）
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEPLOY_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="${DEPLOY_DIR}/.env.prod"

if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

: "${BACKUP_PASSPHRASE:?请在 .env.prod 设置 BACKUP_PASSPHRASE}"
: "${BACKUP_DIR:=/var/backups/finbox}"
: "${BACKUP_RETAIN_DAYS:=30}"
: "${POSTGRES_USER:=finbox}"
: "${POSTGRES_PASSWORD:?请在 .env.prod 设置 POSTGRES_PASSWORD}"
: "${POSTGRES_DB:=finbox}"

python3 "${SCRIPT_DIR}/backup_restore.py" backup \
  --database-url "postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@127.0.0.1:5432/${POSTGRES_DB}" \
  --pg-container "finbox-prod-postgres" \
  --s3-endpoint "http://127.0.0.1:${S3_BACKUP_PORT:-8333}" \
  --s3-bucket "${S3_BUCKET:-finbox-attachments}" \
  --out-dir "$BACKUP_DIR" \
  --retain-days "$BACKUP_RETAIN_DAYS"

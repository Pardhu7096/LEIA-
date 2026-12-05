#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"

: "${LEIA_BACKUP_ENV_FILE:?Path to the root-readable Compose environment file}"
: "${LEIA_BACKUP_RECIPIENT:?Public age recipient}"
: "${LEIA_BACKUP_REMOTE:?Private rclone destination, for example leia-backups:leia-private}"

mode=${1:-full}
[[ "$mode" == full || "$mode" == journal ]] || { echo 'Usage: backup.sh [full|journal]' >&2; exit 2; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
stamp=$(date -u +%Y%m%dT%H%M%SZ)
compose=(docker compose --env-file "$LEIA_BACKUP_ENV_FILE")

db() {
  "${compose[@]}" exec -T db sh -c 'export PGPASSWORD="$POSTGRES_PASSWORD"; exec "$@"' sh "$@"
}

upload() {
  local file=$1 key=$2
  rclone copyto --immutable --retries 3 "$file" "$LEIA_BACKUP_REMOTE/$key"
  # Check the actual remote bytes against the locally encrypted file.
  rclone cat "$LEIA_BACKUP_REMOTE/$key" | cmp -- "$file" -
}

if [[ "$mode" == full ]]; then
  dump="$work/leia-$stamp.dump.age"
  db pg_dump -U postgres -d leia -Fc | age -r "$LEIA_BACKUP_RECIPIENT" -o "$dump"
  upload "$dump" "database/$(basename "$dump")"
fi

journal="$work/deletions-$stamp.jsonl.age"
db psql -X -v ON_ERROR_STOP=1 -At -U postgres -d leia -c \
  "SELECT row_to_json(entry) FROM (SELECT receipt_hash, account_id, completed_at FROM public.customer_deletion_audit WHERE completed_at > CURRENT_TIMESTAMP - INTERVAL '30 days' ORDER BY completed_at, receipt_hash) entry" \
  | age -r "$LEIA_BACKUP_RECIPIENT" -o "$journal"
upload "$journal" "deletions/$(basename "$journal")"

if [[ "$mode" == full ]]; then
  db psql -X -v ON_ERROR_STOP=1 -q -U postgres -d leia -c \
    "DELETE FROM public.customer_deletion_audit WHERE completed_at <= CURRENT_TIMESTAMP - INTERVAL '29 days'; DELETE FROM public.request_limits WHERE expires_at <= CURRENT_TIMESTAMP;"
fi

printf 'LEIA %s backup verified at %s\n' "$mode" "$stamp"

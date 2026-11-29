#!/bin/sh
# One backup run: pg_dump (custom format — compressed, selective
# restore) → /backups/trading-<ts>.dump, then prune older than
# BACKUP_KEEP_DAYS. Restores: pg_restore -d <db> <file>.dump
#
# NOTE: this volume lives on the same host as the DB — it survives
# container loss, not host loss. Off-box copy (rclone/S3) is the
# follow-up when a target exists.
set -eu

TS=$(date +%Y%m%d-%H%M%S)
OUT="/backups/trading-${TS}.dump"

pg_dump -Fc -f "$OUT"
echo "pg-backup: wrote $OUT ($(du -h "$OUT" | cut -f1))"

find /backups -name 'trading-*.dump' -mtime "+${BACKUP_KEEP_DAYS:-14}" -delete

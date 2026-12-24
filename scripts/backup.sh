#!/bin/sh
# One backup: dump the database, check the copy by restoring it, delete old copies.
# Runs inside the "backup" container (postgres image); PG* variables point at the live database.
set -eu

BACKUP_DIR="${BACKUP_DIR:-/backups}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
stamp="$(date -u +%Y%m%d-%H%M%S)"
file="$BACKUP_DIR/bot-$stamp.dump"

mkdir -p "$BACKUP_DIR"
# Write to .part first, so a half-written file never looks like a good backup.
pg_dump --format=custom --no-owner --file="$file.part"
mv "$file.part" "$file"
echo "backup: written $file ($(du -h "$file" | cut -f1))"

/bin/sh /scripts/restore-check.sh "$file"

# Keep only the last KEEP_DAYS days.
find "$BACKUP_DIR" -name 'bot-*.dump' -type f -mtime +"$KEEP_DAYS" -print -delete
echo "backup: done"

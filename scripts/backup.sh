#!/bin/sh
# One backup: dump the database, check the copy by restoring it, encrypt a copy for offsite
# download, delete old copies.
# Runs inside the "backup" container; PG* variables point at the live database.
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

# Encrypted copy for the owner's computer. Only the PUBLIC key is on the server, so a stolen
# server cannot read the copies; the private key stays with the owner.
if [ -n "${BACKUP_AGE_RECIPIENT:-}" ]; then
  age --encrypt --recipient "$BACKUP_AGE_RECIPIENT" --output "$file.age.part" "$file"
  mv "$file.age.part" "$file.age"
  echo "backup: encrypted copy $file.age"
else
  echo "backup: BACKUP_AGE_RECIPIENT is not set, no encrypted copy for offsite download" >&2
fi

# Keep only the last KEEP_DAYS days (plain and encrypted).
find "$BACKUP_DIR" \( -name 'bot-*.dump' -o -name 'bot-*.dump.age' \) -type f \
  -mtime +"$KEEP_DAYS" -print -delete
echo "backup: done"

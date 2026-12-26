#!/bin/sh
# One backup: dump the database, check the copy by restoring it, encrypt a copy for offsite
# download, delete old copies.
# Runs inside the "backup" container; PG* variables point at the live database.
set -eu

BACKUP_DIR="${BACKUP_DIR:-/backups}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
# Deletion marks of /delete_me (written by the bot, outside the database).
MARKS_FILE="${BACKUP_MARKS_FILE:-/deletions/marks.jsonl}"
now="$(date -u +%s)"
stamp="$(date -u -d "@$now" +%Y%m%d-%H%M%S)"
taken_at="$(date -u -d "@$now" +%Y-%m-%dT%H:%M:%SZ)"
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
  # The deletion marks travel with the copy: after a restore on a new server they delete
  # again the people who used /delete_me (services/deletion_marks.py).
  if [ -f "$MARKS_FILE" ]; then
    marks="$BACKUP_DIR/deletions-$stamp.jsonl.age"
    age --encrypt --recipient "$BACKUP_AGE_RECIPIENT" --output "$marks.part" "$MARKS_FILE"
    mv "$marks.part" "$marks"
    echo "backup: encrypted deletion marks $marks"
  fi
else
  echo "backup: BACKUP_AGE_RECIPIENT is not set, no encrypted copy for offsite download" >&2
fi

# External storage (rclone remote, e.g. "ovh:polish-exam-backups"): only the encrypted copy
# leaves the server. After a successful upload the mark tells the bot that sales may run.
if [ -n "${BACKUP_RCLONE_REMOTE:-}" ] && [ -f "$file.age" ]; then
  name="$(basename "$file.age")"
  rclone copyto "$file.age" "$BACKUP_RCLONE_REMOTE/$name"
  # Make sure it is really there, with the same size.
  local_size="$(wc -c < "$file.age" | tr -d ' ')"
  remote_size="$(rclone lsf --format s "$BACKUP_RCLONE_REMOTE/$name" | tr -d ' ')"
  if [ "$local_size" != "$remote_size" ]; then
    echo "backup: FAILED, external copy size $remote_size, expected $local_size" >&2
    exit 1
  fi
  echo "$taken_at" > "$BACKUP_DIR/EXTERNAL_COPIED_AT"
  echo "backup: external copy $BACKUP_RCLONE_REMOTE/$name"
  if [ -f "$BACKUP_DIR/deletions-$stamp.jsonl.age" ]; then
    rclone copyto "$BACKUP_DIR/deletions-$stamp.jsonl.age" "$BACKUP_RCLONE_REMOTE/deletions-$stamp.jsonl.age" \
      || echo "backup: WARNING, deletion marks were not copied to external storage" >&2
  fi
  rclone delete --min-age "${KEEP_DAYS}d" --include 'bot-*.dump.age' --include 'deletions-*.jsonl.age' "$BACKUP_RCLONE_REMOTE"
elif [ -z "${BACKUP_RCLONE_REMOTE:-}" ]; then
  echo "backup: BACKUP_RCLONE_REMOTE is not set, no external copy (new sales stay closed)" >&2
fi

# Keep only the last KEEP_DAYS days (plain and encrypted).
find "$BACKUP_DIR" \( -name 'bot-*.dump' -o -name 'bot-*.dump.age' -o -name 'deletions-*.jsonl.age' \) -type f \
  -mtime +"$KEEP_DAYS" -print -delete
echo "backup: done"

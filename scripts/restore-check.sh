#!/bin/sh
# Check a backup by really restoring it into a scratch database "restore_check":
# the restore must succeed, every live table must exist, the migration version must match,
# and each restored table must have rows if the live one has rows.
# Usage: restore-check.sh /backups/bot-YYYYMMDD-HHMMSS.dump
set -eu

file="$1"
check_db="restore_check"
live_db="${PGDATABASE:-bot}"

q() { psql --no-psqlrc --tuples-only --no-align --quiet --dbname="$1" --command="$2"; }

dropdb --if-exists "$check_db"
createdb "$check_db"
trap 'dropdb --if-exists "$check_db"' EXIT

pg_restore --no-owner --exit-on-error --dbname="$check_db" "$file"

tables="$(q "$live_db" "select tablename from pg_tables where schemaname = 'public' order by 1")"
for table in $tables; do
  live_rows="$(q "$live_db" "select count(*) from \"$table\"")"
  restored_rows="$(q "$check_db" "select count(*) from \"$table\"" 2>/dev/null || echo missing)"
  echo "restore-check: $table live=$live_rows restored=$restored_rows"
  if [ "$restored_rows" = "missing" ]; then
    echo "restore-check: FAILED, table $table is missing in the backup" >&2
    exit 1
  fi
  if [ "$live_rows" -gt 0 ] && [ "$restored_rows" -eq 0 ]; then
    echo "restore-check: FAILED, table $table is empty in the backup" >&2
    exit 1
  fi
done

restored_version="$(q "$check_db" "select version_num from alembic_version" 2>/dev/null || true)"
if [ -z "$restored_version" ]; then
  echo "restore-check: FAILED, the backup has no migration version" >&2
  exit 1
fi
# On a fresh server (moving to a new host) the live database is still empty: nothing to compare.
live_version="$(q "$live_db" "select version_num from alembic_version" 2>/dev/null || true)"
if [ -n "$live_version" ] && [ "$live_version" != "$restored_version" ]; then
  echo "restore-check: FAILED, migration $restored_version in backup, $live_version live" >&2
  exit 1
fi
echo "restore-check: OK ($file, migration $restored_version)"

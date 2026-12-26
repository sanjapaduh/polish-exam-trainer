#!/bin/sh
# Disaster recovery: replace the live database with a backup.
# Stop the bot first:  docker compose -f docker-compose.prod.yml stop bot
# Then:                docker compose -f docker-compose.prod.yml run --rm --entrypoint sh backup \
#                        /scripts/restore.sh /backups/bot-YYYYMMDD-HHMMSS.dump
# Start the bot again: docker compose -f docker-compose.prod.yml start bot
# At start the bot deletes again everyone who used /delete_me after this copy
# (deletions/marks.jsonl and DELETION_HMAC_KEY; on a new server see docs/deploy.md).
set -eu

file="$1"
db="${PGDATABASE:-bot}"

# The backup is checked first: a broken file must not replace a working database.
/bin/sh /scripts/restore-check.sh "$file"

echo "restore: replacing database $db with $file"
psql --no-psqlrc --dbname=postgres --command="select pg_terminate_backend(pid) from pg_stat_activity where datname = '$db' and pid <> pg_backend_pid()" >/dev/null
dropdb "$db"
createdb "$db"
pg_restore --no-owner --exit-on-error --dbname="$db" "$file"
echo "restore: done. Start the bot again: it re-applies the /delete_me marks."

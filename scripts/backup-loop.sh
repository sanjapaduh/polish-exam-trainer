#!/bin/sh
# Backup container entrypoint: one backup right away, then every day at BACKUP_HOUR (UTC).
# A failed backup or check is reported to the first admin in ADMIN_IDS through the bot.
set -u

HOUR="$(printf '%02d' "${BACKUP_HOUR:-3}")"

alert() {
  admin="$(echo "${ADMIN_IDS:-}" | tr -d '[] ' | cut -d, -f1)"
  if [ -z "$admin" ] || [ -z "${BOT_TOKEN:-}" ]; then
    echo "backup-loop: cannot alert, ADMIN_IDS or BOT_TOKEN is not set" >&2
    return
  fi
  wget -q -O /dev/null \
    --post-data "chat_id=$admin&text=$1" \
    "https://api.telegram.org/bot$BOT_TOKEN/sendMessage" \
    || echo "backup-loop: alert could not be sent" >&2
}

run_backup() {
  if /bin/sh /scripts/backup.sh; then
    echo "backup-loop: backup OK at $(date -u)"
  else
    echo "backup-loop: backup FAILED at $(date -u)" >&2
    alert "Backup FAILED on $(hostname) at $(date -u '+%Y-%m-%d %H:%M UTC'). Check: docker compose -f docker-compose.prod.yml logs backup"
  fi
}

run_backup
while true; do
  now=$(date -u +%s)
  next=$(date -u -d "$(date -u +%Y-%m-%d) $HOUR:00:00" +%s 2>/dev/null || echo 0)
  [ "$next" -le "$now" ] && next=$((next + 86400))
  [ "$next" -le "$now" ] && next=$((now + 86400))  # date -d unsupported: just wait a day
  sleep $((next - now))
  run_backup
done

#!/bin/bash
# Free prediction sources (newsletters / blogs over RSS, Bluesky): daily run.
# Cron-safe: explicit PATH, flock against overlap, DB URL fresh from Railway
# with a cached fallback, `claude -p` on the Claude subscription
# (ANTHROPIC_API_KEY must NOT be exported).
#
# Both collectors are OFF until their switch file holds 1:
#   echo 1 > ~/quantanalytics/.newsletter_scout_enabled
#   echo 1 > ~/quantanalytics/.bluesky_scout_enabled
# Turn one off again by writing 0, or remove the cron line.
# Bluesky also needs a monitored contact address before it will write:
#   echo you@example.com > ~/eidolum-ops/.free_sources_contact
#
# Suggested cron (WSL user crontab), once a day:
#   40 6 * * * /bin/bash $HOME/eidolum-ops/free_sources_daily.sh
set -u
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"

OPS="$HOME/eidolum-ops"
QA="$HOME/quantanalytics"
SRC="${FREE_SOURCES_SRC:-$QA}"          # checkout that holds backend/scripts/free_sources
LOGDIR="$OPS/logs"
ENV_CACHE="$OPS/.free_sources.env"
LOG="$LOGDIR/free_sources_$(date +%Y%m%d).log"
mkdir -p "$LOGDIR"

on() { [ -f "$QA/.$1_enabled" ] && grep -qiE '^(1|true|yes|on)$' "$QA/.$1_enabled"; }

exec 9>"$OPS/.free_sources.lock"
flock -n 9 || { echo "$(date -Is) another run holds the lock, skip" >> "$LOG"; exit 0; }

{
  echo "===== $(date -Is) free_sources_daily start ====="
  if ! on newsletter_scout && ! on bluesky_scout; then
    echo "both switches OFF, exiting"; exit 0
  fi

  DB_URL=""
  for i in 1 2 3 4; do
    cd "$QA"
    DB_URL="$(railway variables --service Postgres --kv 2>/dev/null | grep '^DATABASE_PUBLIC_URL=' | cut -d= -f2-)"
    if [ -n "$DB_URL" ]; then
      umask 077; printf 'DATABASE_PUBLIC_URL=%s\n' "$DB_URL" > "$ENV_CACHE"
    else
      DB_URL="$(grep '^DATABASE_PUBLIC_URL=' "$ENV_CACHE" 2>/dev/null | cut -d= -f2-)"
    fi
    if [ -n "$DB_URL" ] && python3 -c "import psycopg2,sys; psycopg2.connect(sys.argv[1], connect_timeout=15).close()" "$DB_URL" 2>/dev/null; then
      break
    fi
    DB_URL=""
    echo "$(date -Is) database not reachable, attempt $i/4"
    [ "$i" -lt 4 ] && sleep 1200
  done
  if [ -z "$DB_URL" ]; then echo "giving up for today: database unreachable"; exit 1; fi

  export DATABASE_PUBLIC_URL="$DB_URL"
  # Contact address shown to feed hosts (one line in a local file, never in the repo).
  if [ -z "${FREE_SOURCES_CONTACT:-}" ] && [ -s "$OPS/.free_sources_contact" ]; then
    FREE_SOURCES_CONTACT="$(head -n1 "$OPS/.free_sources_contact" | tr -d '[:space:]')"
  fi
  export FREE_SOURCES_CONTACT="${FREE_SOURCES_CONTACT:-}"
  unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN   # claude -p must use the subscription

  cd "$SRC/backend" || { echo "no checkout at $SRC/backend"; exit 1; }
  rc=0
  if on newsletter_scout; then
    python3 -m scripts.free_sources.collect newsletters --live || rc=$?
  fi
  if on bluesky_scout; then
    # look for new accounts once a week (Monday), follow the known ones daily
    if [ "$(date +%u)" = "1" ]; then DISCOVER="--discover"; else DISCOVER=""; fi
    python3 -m scripts.free_sources.collect bluesky --live $DISCOVER || rc=$?
  fi
  echo "===== $(date -Is) free_sources_daily exit=$rc ====="
  exit $rc
} >> "$LOG" 2>&1

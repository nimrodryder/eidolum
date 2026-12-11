#!/bin/bash
# Wall St analyst ratings (MarketBeat via Apify actor) — weekday daily run.
# Cron-safe: explicit PATH, flock against overlap, fresh DB creds from Railway
# with a cached fallback, local Apify token (free plan, $5/month credit).
# Hard stops: kill switch file, Apify real usage >= $4.60 (script refuses),
# --max-items 250 (~$0.10/run).
# Network-tolerant (2026-12-09): if Railway/Apify are unreachable, retry every
# 20 min for ~2 h; at most one successful run per day (done-marker).
# Disable: put 0 in ~/quantanalytics/.analyst_feed_enabled, or remove the cron line.
set -u
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
export HOME="${HOME:-/home/nimroddd}"

OPS="$HOME/eidolum-ops"
QA="$HOME/quantanalytics"
LOGDIR="$OPS/logs"
ENV_CACHE="$OPS/.x_scout.env"
LOG="$LOGDIR/analyst_feed_$(date +%Y%m%d).log"
DONE="$OPS/.analyst_feed_done_$(date +%Y%m%d)"
RETRIES=7
RETRY_SLEEP=1200
mkdir -p "$LOGDIR"

exec 9>"$OPS/.analyst_feed.lock"
flock -n 9 || { echo "$(date -Is) another analyst-feed run holds the lock — skip" >> "$LOG"; exit 0; }

{
  echo "===== $(date -Is) analyst_feed_daily start ====="
  if [ -e "$DONE" ]; then echo "already ran successfully today — skip"; exit 0; fi
  if [ ! -f "$QA/.analyst_feed_enabled" ] || ! grep -qE '^(1|true|yes|on)$' "$QA/.analyst_feed_enabled"; then
    echo "kill switch OFF — exiting"; exit 0
  fi

  AP_TOK=""
  [ -s "$OPS/.apify_token" ] && AP_TOK="$(tr -d '\r\n\t ' < "$OPS/.apify_token")"
  DB_URL=""
  for i in $(seq 1 $RETRIES); do
    cd "$QA"
    DB_URL="$(railway variables --service Postgres --kv 2>/dev/null | grep '^DATABASE_PUBLIC_URL=' | cut -d= -f2-)"
    [ -n "$DB_URL" ] || DB_URL="$(grep '^DATABASE_PUBLIC_URL=' "$ENV_CACHE" 2>/dev/null | cut -d= -f2-)"
    AP_OK="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 -H "Authorization: Bearer $AP_TOK" https://api.apify.com/v2/users/me/limits)"
    if [ -n "$DB_URL" ] && [ -n "$AP_TOK" ] && [ "$AP_OK" = "200" ] \
       && python3 -c "import psycopg2,sys; psycopg2.connect(sys.argv[1], connect_timeout=15).close()" "$DB_URL" 2>/dev/null; then
      break
    fi
    DB_URL=""
    echo "$(date -Is) network/Railway/Apify not reachable (apify=$AP_OK) — attempt $i/$RETRIES"
    [ "$i" -lt "$RETRIES" ] && sleep $RETRY_SLEEP
  done
  if [ -z "$DB_URL" ]; then echo "giving up for today: still unreachable after ~2h"; exit 1; fi

  export DATABASE_PUBLIC_URL="$DB_URL" DATABASE_URL="$DB_URL" APIFY_API_TOKEN="$AP_TOK"
  unset ANTHROPIC_API_KEY

  cd "$QA/backend"
  python3 scripts/analyst_feed_marketbeat.py --live --max-items 250
  rc=$?
  [ $rc -eq 0 ] && touch "$DONE"
  echo "===== $(date -Is) analyst_feed_daily exit=$rc ====="
  find "$LOGDIR" -name 'mb_items_*.json' -mtime +30 -delete 2>/dev/null
  find "$OPS" -maxdepth 1 -name '.analyst_feed_done_*' -mtime +7 -delete 2>/dev/null
} >> "$LOG" 2>&1

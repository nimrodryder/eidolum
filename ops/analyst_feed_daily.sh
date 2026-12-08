#!/bin/bash
# Wall St analyst ratings (MarketBeat via Apify actor) — weekday daily run.
# Cron-safe: explicit PATH, flock against overlap, fresh DB creds from Railway
# with a cached fallback, local Apify token (free plan, $5/month credit).
# Hard stops: kill switch file, Apify real usage >= $4.60 (script refuses),
# --max-items 250 (~$0.10/run).
# Disable: put 0 in ~/quantanalytics/.analyst_feed_enabled, or remove the cron line.
set -u
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
export HOME="${HOME:-/home/nimroddd}"

OPS="$HOME/eidolum-ops"
QA="$HOME/quantanalytics"
LOGDIR="$OPS/logs"
ENV_CACHE="$OPS/.x_scout.env"
LOG="$LOGDIR/analyst_feed_$(date +%Y%m%d).log"
mkdir -p "$LOGDIR"

exec 9>"$OPS/.analyst_feed.lock"
flock -n 9 || { echo "$(date -Is) another analyst-feed run holds the lock — skip" >> "$LOG"; exit 0; }

{
  echo "===== $(date -Is) analyst_feed_daily start ====="
  if [ ! -f "$QA/.analyst_feed_enabled" ] || ! grep -qE '^(1|true|yes|on)$' "$QA/.analyst_feed_enabled"; then
    echo "kill switch OFF — exiting"; exit 0
  fi

  cd "$QA"
  DB_URL="$(railway variables --service Postgres --kv 2>/dev/null | grep '^DATABASE_PUBLIC_URL=' | cut -d= -f2-)"
  if [ -z "$DB_URL" ]; then
    echo "railway CLI fetch failed — using cached DB creds"
    DB_URL="$(grep '^DATABASE_PUBLIC_URL=' "$ENV_CACHE" | cut -d= -f2-)"
  fi
  AP_TOK=""
  [ -s "$OPS/.apify_token" ] && AP_TOK="$(tr -d '\r\n\t ' < "$OPS/.apify_token")"
  if [ -z "$DB_URL" ] || [ -z "$AP_TOK" ]; then
    echo "no creds available — aborting"; exit 1
  fi
  export DATABASE_PUBLIC_URL="$DB_URL" DATABASE_URL="$DB_URL" APIFY_API_TOKEN="$AP_TOK"
  unset ANTHROPIC_API_KEY

  cd "$QA/backend"
  python3 scripts/analyst_feed_marketbeat.py --live --max-items 250
  echo "===== $(date -Is) analyst_feed_daily exit=$? ====="
  # keep 30 days of raw actor output
  find "$LOGDIR" -name 'mb_items_*.json' -mtime +30 -delete 2>/dev/null
} >> "$LOG" 2>&1

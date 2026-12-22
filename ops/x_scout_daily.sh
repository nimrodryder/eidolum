#!/bin/bash
# X scout daily run — free-tier economy mode (Apify FREE plan, $5/month).
# Cron-safe: explicit PATH, flock against overlap, fresh creds from Railway
# (DB password rotations) with a cached fallback, claude -p on Max plan
# (ANTHROPIC_API_KEY must NOT be exported).
# Network-tolerant (2026-12-09): if Railway/Apify are unreachable, retry every
# 20 min for ~2 h instead of giving up for the day; at most one successful run
# per day (done-marker in $OPS/.x_scout_done_YYYYMMDD).
# Disable: put 0 in ~/quantanalytics/.x_scout_enabled, or remove the cron line.
set -u
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
export HOME="${HOME:-/home/nimroddd}"
# Long-lived Claude login (claude setup-token, 2026-12-21) so claude -p does not
# stop when the interactive login expires. Mode-600 file, not in git.
[ -f "$HOME/.eidolum_claude_env" ] && . "$HOME/.eidolum_claude_env"

OPS="$HOME/eidolum-ops"
QA="$HOME/quantanalytics"
LOGDIR="$OPS/logs"
ENV_CACHE="$OPS/.x_scout.env"
LOG="$LOGDIR/x_scout_$(date +%Y%m%d).log"
DONE="$OPS/.x_scout_done_$(date +%Y%m%d)"
RETRIES=7          # 1 + 6 retries x 20 min ~= 2 h
RETRY_SLEEP=1200
mkdir -p "$LOGDIR"

exec 9>"$OPS/.x_scout.lock"
flock -n 9 || { echo "$(date -Is) another scout run holds the lock — skip" >> "$LOG"; exit 0; }

{
  echo "===== $(date -Is) x_scout_daily start ====="
  if [ -e "$DONE" ]; then echo "already ran successfully today — skip"; exit 0; fi

  # kill switch: bail before any spend
  if [ ! -f "$QA/.x_scout_enabled" ] || ! grep -qE '^(1|true|yes|on)$' "$QA/.x_scout_enabled"; then
    echo "kill switch OFF — exiting"; exit 0
  fi

  AP_TOK=""
  [ -s "$OPS/.apify_token" ] && AP_TOK="$(tr -d '\r\n\t ' < "$OPS/.apify_token")"
  DB_URL=""
  for i in $(seq 1 $RETRIES); do
    cd "$QA"
    DB_URL="$(railway variables --service Postgres --kv 2>/dev/null | grep '^DATABASE_PUBLIC_URL=' | cut -d= -f2-)"
    if [ -n "$DB_URL" ]; then
      umask 077; printf 'DATABASE_PUBLIC_URL=%s\n' "$DB_URL" > "$ENV_CACHE"
    else
      DB_URL="$(grep '^DATABASE_PUBLIC_URL=' "$ENV_CACHE" 2>/dev/null | cut -d= -f2-)"
    fi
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

  export DATABASE_PUBLIC_URL="$DB_URL" APIFY_API_TOKEN="$AP_TOK"
  unset ANTHROPIC_API_KEY   # claude -p must bill the Max plan, never API credit

  # Free-tier budget: ingest already-promoted accounts only, a rotating slice
  # per day (15 accounts since 2026-12-09, rebalanced for the YouTube trickle),
  # hard stops against Apify's own usage meter.
  export X_SCOUT_INGEST_ONLY=1 X_SCOUT_MAX_ACCOUNTS=15 X_SCOUT_INGEST_DEPTH=20 \
         X_SCOUT_DAILY_CAP=0.10 X_SCOUT_REAL_RUN_CAP_USD=0.10 X_SCOUT_REAL_MONTHLY_STOP_USD=4.0
  # 2026-12-10: apidojo's actor returns only free-plan placeholders, so use
  # kaitoeasyapi's ($0.0001/tweet, works on the free plan), ask only for tweets
  # since each account's last scan, skip replies, and scan the best accounts
  # (by past checkable predictions) every day: tiers file in $OPS.
  # 2026-12-21: kaitoeasyapi's actor was discontinued (410 Gone since 12-18);
  # xquik's takes the same search query, $0.15/1k on the free plan, input shape
  # below ("{query}"/"{max}" filled per account by x_scout.py).
  export X_SCOUT_ACTOR=xquik~x-tweet-scraper X_SCOUT_PER_TWEET_USD=0.00015 X_SCOUT_SEARCH=1 \
         X_SCOUT_SEARCH_INPUT='{"searchTerms": ["{query}"], "queryType": "Latest", "maxItems": "{max}", "maxItemsPerTarget": "{max}", "inputStatus": false}' \
         X_SCOUT_SKIP_REPLIES=1 X_SCOUT_TIERS_FILE="$OPS/x_account_tiers.json"

  cd "$QA/backend"
  python3 scripts/x_scout.py --live
  rc=$?
  [ $rc -eq 0 ] && touch "$DONE"
  find "$OPS" -maxdepth 1 -name '.x_scout_done_*' -mtime +7 -delete 2>/dev/null
  echo "===== $(date -Is) x_scout_daily exit=$rc ====="
} >> "$LOG" 2>&1

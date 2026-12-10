#!/usr/bin/env bash
# Hourly cron wrapper for the prediction judge (runs on the PC next to the
# YouTube / X collectors, on the Claude Max subscription).
#
#   crontab:  17 * * * * bash <repo>/backend/scripts/prediction_judge/run_prediction_judge.sh
#
# On/off switch:  echo 1 > ~/quantanalytics/.prediction_judge_enabled   (0 = off)
# Mode:           ~/eidolum-ops/prediction_judge/mode  holds "shadow" or "enforce"
#                 (missing file = shadow; nothing in the DB changes in shadow)
# Report:         python3 <this dir>/judge.py --report --days 7
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
# cron starts with a bare PATH: make claude (~/.local/bin) and railway findable.
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
FLAG="${PREDICTION_JUDGE_FLAG:-$HOME/quantanalytics/.prediction_judge_enabled}"
STATE="${PREDICTION_JUDGE_STATE:-$HOME/eidolum-ops/prediction_judge}"
mkdir -p "$STATE"

if [[ "$(cat "$FLAG" 2>/dev/null | tr -d '[:space:]')" != "1" ]]; then
  exit 0
fi

# One run at a time.
exec 9>"$STATE/.lock"
if ! flock -n 9; then
  echo "$(date -u +%FT%TZ) previous run still going; skipping" >> "$STATE/judge.log"
  exit 0
fi

if [[ -f "$STATE/mode" ]]; then
  export PREDICTION_JUDGE_MODE="$(tr -d '[:space:]' < "$STATE/mode")"
fi
export PREDICTION_JUDGE_STATE="$STATE"

# Same DB route as the other local collectors: the Postgres service's public URL.
# `railway variables` needs the linked project folder as its working dir.
if [[ -z "${DATABASE_PUBLIC_URL:-}" ]]; then
  cd "${EIDOLUM_REPO:-$HOME/quantanalytics}" 2>/dev/null || true
  DATABASE_PUBLIC_URL="$(railway variables -s Postgres --environment production --json 2>/dev/null \
    | python3 -c 'import sys,json; print(json.load(sys.stdin)["DATABASE_PUBLIC_URL"])' 2>/dev/null)"
  export DATABASE_PUBLIC_URL
fi
if [[ "${DATABASE_PUBLIC_URL:-}" != postgres* ]]; then
  echo "$(date -u +%FT%TZ) could not resolve DATABASE_PUBLIC_URL (railway login?)" >> "$STATE/judge.log"
  exit 1
fi

python3 "$HERE/judge.py" >> "$STATE/cron.out" 2>&1

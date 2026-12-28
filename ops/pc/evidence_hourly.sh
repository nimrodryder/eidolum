#!/bin/bash
# Hourly on the collection PC (cron). Files only: no database, no network,
# unless step 4 is switched on.
#   1. check: every video the reader finished has its caption times on disk,
#      the reader has not been gone for more than two hours, and no process
#      holds a database address in its arguments (count only); the result
#      goes to CHECK_STATUS.txt, a failure also to an alert file.
#   2. export: each kept video once, in the timed-caption shape.
#   3. mirror: a second copy of the evidence folder.
#   4. report (off unless EVIDENCE_REPORT_TO_DB=on): the result of step 1 as
#      one row in the database's config table, so the daily health email can
#      show it. EVIDENCE_REPORT_RUNNER is the command that gives the script
#      its database address (it is never written here or printed).
# Settings come from the environment so no machine path lives in the repo:
#   EVIDENCE_DIR          the evidence folder (required)
#   EVIDENCE_TREE         the checkout the reader runs from (required)
#   EVIDENCE_MIRROR_DIR   second copy; also gets CHECK_STATUS.txt and the alert
#   EVIDENCE_EXPORT_DIR   where the timed-caption files go
#   EVIDENCE_NOT_BEFORE   "YYYY-MM-DD HH:MM:SS" UTC, when the gate went on
# Stops at once while $HOME/eidolum-ops/PAUSED exists.
[ -f "$HOME/eidolum-ops/PAUSED" ] && exit 0
: "${EVIDENCE_DIR:?}" "${EVIDENCE_TREE:?}"
export EVIDENCE_DIR
cd "$EVIDENCE_TREE/backend" || exit 1
report="$EVIDENCE_DIR/hourly_last.json"
args=(--worker-log scripts/_artifacts/recovery_progress.log --hours 24
      --ops-dir "$HOME/eidolum-ops" --report-json "$report"
      --address-scan "$EVIDENCE_DIR/address_in_arguments.jsonl")
[ -n "$EVIDENCE_NOT_BEFORE" ] && args+=(--not-before "$EVIDENCE_NOT_BEFORE")
if [ -n "$EVIDENCE_MIRROR_DIR" ]; then
  mkdir -p "$EVIDENCE_MIRROR_DIR"
  args+=(--status-file "$EVIDENCE_MIRROR_DIR/CHECK_STATUS.txt"
         --alert-file "$EVIDENCE_MIRROR_DIR/ALERT_caption_times.txt")
fi
[ -n "$EVIDENCE_EXPORT_DIR" ] && args+=(--export-dir "$EVIDENCE_EXPORT_DIR")
echo "=== $(date -u +%FT%TZ)"
python3 scripts/evidence_hourly.py "${args[@]}"
rc=$?
if [ "$EVIDENCE_REPORT_TO_DB" = "on" ] && [ -n "$EVIDENCE_REPORT_RUNNER" ]; then
  # shellcheck disable=SC2086
  timeout 120 $EVIDENCE_REPORT_RUNNER python3 scripts/evidence_report.py --json "$report" 2>&1 | tail -2
fi
if [ -n "$EVIDENCE_MIRROR_DIR" ]; then
  cp -ru "$EVIDENCE_DIR/." "$EVIDENCE_MIRROR_DIR/" 2>&1 | tail -3
fi
exit $rc

#!/bin/bash
# STEP 2 OF 2 on the collection PC: bring the YouTube reader back, with the
# caption-time gate in place. Run only after gate_1_install_and_prove.sh ended
# with "RESULT: PASS".
#
#   bash ops/pc/gate_2_reader_back.sh
#
# What it does, in this order:
#   1. checks that the installed files are still the proven ones and that the
#      launcher check passes
#   2. removes the reader's two off switches and starts its keeper (ensure.sh);
#      the reader then reads new videos and writes forecasts to the database as
#      it did before the pause
#   3. waits for the launcher check's "ok" line and checks that the running
#      reader has the time-keeping set; if the gate refuses, or the reader
#      fails, it puts both off switches back and stops the reader itself
#   4. turns the 15-minute restart task back on (Windows)
#   5. schedule: brings back the two "extra channels" lines and adds the hourly
#      caption-time check; the schedule as it was is saved first
#   6. writes the notes (what runs, how to stop it, way back)
#
# To stop the reader again at any time: bash ops/pc/reader_stop.sh
# (the two off switches alone stop only its keepers, not a running reader)
set -u

SRC="$(cd "$(dirname "$0")/../.." && pwd)"
OPS="$HOME/eidolum-ops"
LIVE="$HOME/quantanalytics"
EVID="$OPS/evidence"
MARKER="$EVID/GATE_INSTALLED.txt"
LAUNCHER="$OPS/launch_worker.sh"
MONITOR=backend/jobs/youtube_channel_monitor.py
READER=backend/scripts/cc_recover_classifier_errors.py
READER_LOG="${GATE_READER_LOG:-/tmp/full_recovery.out}"
WAIT_S="${GATE_WAIT_S:-420}"
TASK='\EidolumRecoveryKeepalive'
CRON_SAVED="$OPS/crontab_backup_2026-12-24.txt"
HOURLY_LINE="47 * * * * /bin/bash $OPS/evidence_hourly_run.sh"

say()  { echo; echo "== $*"; }
stop() { echo "STOP: $*"; echo "RESULT: STOPPED."; exit 1; }
sha()  { sha256sum "$1" | cut -d' ' -f1; }
reader_pids() {  # the reader itself (python), never a shell that only names it
  for p in $(pgrep -f cc_recover_classifier_errors.py); do
    case "$(ps -o comm= -p "$p" 2>/dev/null)" in python*) echo "$p" ;; esac
  done
}
off_again() {  # put the off switches back AND stop the reader itself
  bash "$SRC/ops/pc/reader_stop.sh"
  stop "$*"
}

say "1. Checks before starting"
date -u +"%F %T UTC"
[ -f "$OPS/PAUSED" ] && stop "$OPS/PAUSED exists (all PC work is paused)"
[ -f "$MARKER" ] || stop "step 1 has not passed on this PC ($MARKER is missing)"
[ -f "$OPS/recovery.disabled" ] || stop "the reader's off switch is already gone; nothing to do here"
[ -z "$(reader_pids)" ] || stop "a reader process is still running; stop it first: bash $SRC/ops/pc/reader_stop.sh"
[ -e "$OPS/YT_BLOCKED" ] && stop "$OPS/YT_BLOCKED exists: YouTube blocked this address; only a person clears it"
grep -q "monitor_after=$(sha "$LIVE/$MONITOR")" "$MARKER" || stop "the channel-monitor file changed since step 1"
grep -q "reader_after=$(sha "$LIVE/$READER")" "$MARKER" || stop "the reader file changed since step 1"
grep -q "launcher_after=$(sha "$LAUNCHER")" "$MARKER" || stop "the launcher changed since step 1"
second="$(grep '^second_copy=' "$MARKER" | cut -d= -f2-)"
for f in jobs/evidence_files.py jobs/yt_share.py scripts/evidence_preflight.py scripts/evidence_hourly.py; do
  cmp -s "$SRC/backend/$f" "$LIVE/backend/$f" || stop "backend/$f is not the one in this code; run step 1 again first"
done
unread="$(cd "$LIVE/backend" && YT_SHARE_DIR="$OPS" python3 -c "
from datetime import datetime, timezone
from jobs import yt_share
rows = yt_share._read_day(yt_share.share_dir(), datetime.now(timezone.utc))
print(len(rows), sum(1 for t, _ in rows if t is None))" 2>&1 | tail -1)"
echo "today's shared request log: ${unread% *} lines, ${unread#* } with a time the reader cannot read"
[ "${unread#* }" = 0 ] || stop "the reader cannot read every line of today's request log, so the one-minute gap would not hold"
o="$(cd "$LIVE" && env -u EVIDENCE_GATE EVIDENCE_DIR="$EVID" YT_SHARE_DIR="$OPS" \
     python3 backend/scripts/evidence_preflight.py --reader "$READER" --need-share 2>&1)" \
  || stop "the launcher check refuses: $(echo "$o" | tail -1)"
echo "$o" | tail -1

say "2. Start the reader"
gate_on="$(date -u +'%F %T')"
# The keeper empties the reader's log at every launch. So that only lines of
# this start are read, the old log is kept aside and the log starts empty.
mkdir -p "$OPS/logs"
if [ -s "$READER_LOG" ]; then
  cp -p "$READER_LOG" "$OPS/logs/full_recovery_before_$(date -u +%Y%m%dT%H%M%SZ).out" && : > "$READER_LOG"
fi
rm -f "$OPS/recovery.disabled" "$OPS/recovery_watchdog.stop"
bash "$OPS/ensure.sh"
echo "started at $gate_on UTC; waiting up to $WAIT_S s for the launcher check's line"

say "3. Wait for the gate's answer"
ok=no; waited=0
while [ "$waited" -lt "$WAIT_S" ]; do
  new="$(cat "$READER_LOG" 2>/dev/null)"
  echo "$new" | grep -q 'evidence-preflight\] REFUSED\|NOT STARTING' \
    && off_again "the gate refused: $(echo "$new" | grep 'REFUSED\|NOT STARTING' | tail -1 | cut -c1-200)"
  echo "$new" | grep -q 'evidence-preflight\] ok' && { ok=yes; break; }
  sleep 5; waited=$((waited + 5))
done
[ "$ok" = yes ] || off_again "no line from the launcher check within $WAIT_S s"
[ -f "$EVID/GATE_ON.txt" ] || echo "$gate_on" > "$EVID/GATE_ON.txt"   # the hourly check counts from here
echo "$new" | grep 'evidence-preflight\] ok' | tail -1
sleep "${GATE_SETTLE_S:-45}"
new="$(cat "$READER_LOG" 2>/dev/null)"
echo "$new" | grep -q 'Traceback\|NOT STARTING' \
  && off_again "the reader failed right after starting: $(echo "$new" | grep -A3 'Traceback\|NOT STARTING' | tail -4 | cut -c1-200)"
pids="$(reader_pids | tr '\n' ' ')"
if [ -n "$pids" ]; then
  echo "reader process id: $pids"
  for p in $pids; do   # counts only; the values are never printed
    has_dir="$(tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep -c '^EVIDENCE_DIR=')"
    gate_off="$(tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep -c '^EVIDENCE_GATE=off$')"
    echo "the running reader $p: evidence folder set = $has_dir (must be 1), gate switched off = $gate_off (must be 0)"
    [ "$has_dir" = 1 ] && [ "$gate_off" = 0 ] || off_again "the running reader does not have the time-keeping set"
  done
else
  echo "NOTE: no reader process seen yet (its keeper retries every 90 s)"
fi

say "4. The 15-minute restart task (Windows)"
if command -v schtasks.exe >/dev/null 2>&1; then
  schtasks.exe /Change /TN "$TASK" /ENABLE 2>&1 | tr -d '\r' | tail -1
  schtasks.exe /Query /TN "$TASK" /FO LIST 2>&1 | tr -d '\r' | grep -i 'status\|scheduled task state' | head -2
else
  echo "NOT DONE: schtasks.exe not reachable from here; enable the task $TASK on the Windows side"
fi

say "5. Schedule"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
cron_before="$OPS/crontab_before_video_$stamp.txt"
cron_new="$(mktemp)"
crontab -l > "$cron_before" 2>/dev/null
python3 - "$cron_before" "$CRON_SAVED" "$HOURLY_LINE" > "$cron_new" <<'PY'
import sys
now = open(sys.argv[1]).read().splitlines()
saved = [l for l in open(sys.argv[2]).read().splitlines() if "pc_extra_channels_once.sh" in l]
hourly = sys.argv[3]
if len(saved) != 2:
    sys.exit(f"expected 2 extra-channels lines in the saved schedule, found {len(saved)}")
out, back = [], 0
for line in now:
    s = line.strip()
    hit = next((o for o in saved if s.startswith("#") and s.endswith(o)), None)
    if hit is not None:
        out.append(hit); back += 1
    else:
        out.append(line)
for o in saved:
    if sum(1 for l in out if l.strip() == o) != 1:
        sys.exit(f"extra-channels line not found exactly once: {o[:40]}")
if hourly not in [l.strip() for l in out]:
    out.append(hourly)
print("\n".join(out))
print(f"brought back {back} line(s)", file=sys.stderr)
PY
if [ $? -eq 0 ] && [ -s "$cron_new" ]; then
  crontab "$cron_new" && echo "schedule installed; the one before is in $cron_before"
  echo "active lines now: $(crontab -l | grep -vc '^\s*#\|^\s*$')"
  crontab -l | grep -v '^\s*#\|^\s*$' | cut -c1-70
else
  echo "NOT DONE: the schedule was left as it is (see the message above)"
fi
rm -f "$cron_new"

say "6. Notes"
cp "$SRC/ops/pc/reader_stop.sh" "$OPS/youtube_reader_stop.sh"
cat >> "$OPS/RUNNING_JOBS.md" <<EOF

## YouTube reader, back on $gate_on UTC (with the caption-time gate)
- Chain: Windows task $TASK (every 15 min) and logon, then ensure.sh, supervise.sh, recovery_watchdog.py, launch_worker.sh, the reader.
  Stop: bash $OPS/youtube_reader_stop.sh (sets the two off switches AND tells the reader itself to stop; the off switches alone leave a running reader running)
- Schedule lines "pc_extra_channels_once.sh" (06:00 and every 2 h at :15): queue new videos. Stop: comment the two lines out.
- Hourly caption-time check (minute 47): $OPS/evidence_hourly_run.sh. Files only. Stop: comment its line out.
- Schedule before this step: $cron_before
EOF
note="
## Video collection resumed $gate_on UTC
The YouTube reader, its restart task and the two extra-channels lines are back, with the caption-time gate (launch_worker.sh refuses to start the reader without it). See RUNNING_JOBS.md.
"
for f in "$OPS/PAUSED_2026-12-24.md" "$second/PAUSED_2026-12-24.md"; do
  [ -f "$f" ] && echo "$note" >> "$f"
done
[ -f "$EVID/ROLLBACK.txt" ] && cp -p "$EVID/ROLLBACK.txt" "$EVID/ROLLBACK_before_$stamp.txt"
cat > "$EVID/ROLLBACK.txt" <<EOF
Caption-time gate, installed $(grep '^installed_at=' "$MARKER" | cut -d= -f2-) UTC, reader back $gate_on UTC.

Stop the reader (no approval needed to stop):
  bash $OPS/youtube_reader_stop.sh
It sets the two off switches (recovery.disabled, recovery_watchdog.stop) and
sends the reader itself the normal stop signal. The off switches alone only
stop its keepers; a reader that is already running would go on.

Take the gate out (needs the owner's word, because video collection would
then run without keeping the caption times): with the reader stopped, copy
youtube_channel_monitor.py, cc_recover_classifier_errors.py and
launch_worker.sh back from
  $(grep '^backup=' "$MARKER" | cut -d= -f2-)
and start the reader again.
EOF
echo "notes written"

say "RESULT: the reader is back (started $gate_on UTC), gate in place."

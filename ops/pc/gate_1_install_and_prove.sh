#!/bin/bash
# STEP 1 OF 2 on the collection PC: install the caption-time gate and prove
# that it blocks. Run it while the YouTube reader is OFF.
#
#   bash ops/pc/gate_1_install_and_prove.sh SECOND_COPY_FOLDER
#
# SECOND_COPY_FOLDER is the synced project folder that holds "evidence" and
# "data-collection" (the hourly check writes its second copy there).
#
# What it does, in this order, stopping at the first thing that is not as
# expected:
#   1. checks the reader is off and the files are the ones the patch was made for
#   2. tries the change on a throw-away copy and runs the tests there
#   3. backs up, then installs: five new files, two patched files, and the
#      gate lines in the launcher (launch_worker.sh)
#   4. proves the gate: the launcher check and the reader itself must refuse to
#      start when the time-keeping is off, and the tests must pass in the
#      installed code
#   5. reads the shared YouTube files
# Run again after a fix to the gate's own files: it then only updates those
# files (keeping the ones before) and proves the gate again.
#
# What it does NOT do: it starts nothing, changes no schedule, reads and writes
# no database, and sends nothing to YouTube. Step 2 (gate_2_reader_back.sh)
# brings the reader back.
set -u

SRC="$(cd "$(dirname "$0")/../.." && pwd)"
OPS="$HOME/eidolum-ops"
LIVE="$HOME/quantanalytics"
EVID="$OPS/evidence"
SCRATCH="${GATE_SCRATCH:-/tmp/evidence-gate-fit}"
SECOND="${1:-}"

PATCH="$SRC/ops/pc/live_gate_2026_12_25.patch"
PATCH_SHA=abc968b1f556c9c06a1f754bd1edfc3f6c642fcf491832a35cf559591220ee91
MONITOR=backend/jobs/youtube_channel_monitor.py
READER=backend/scripts/cc_recover_classifier_errors.py
MONITOR_BEFORE=cad7bffefb714274ae8862cb971adfcf2e8a7a310fc26588f4f0b62694b1b33c
READER_BEFORE=5cb86b99af9a93614b120be4941339b354e75e19be9cb887f73f491068746e48
# Second, small patch on top of the first: the reader takes a video's captions
# from its kept times file instead of asking YouTube again (see gate_3_update.sh,
# which adds it to a PC where only the first patch is installed).
PATCH2="$SRC/ops/pc/live_reuse_kept_times_2026_12_25.patch"
PATCH2_SHA=77213c49620a0ec5e331303423441301eaee89231b62f333eef6cd3399b24d8f
NEW_FILES="jobs/evidence_files.py jobs/yt_share.py scripts/evidence_preflight.py scripts/evidence_hourly.py scripts/evidence_trial.py scripts/evidence_report.py"
TEST_FILES="tests/test_evidence_gate.py tests/test_evidence_files.py"
LAUNCHER="$OPS/launch_worker.sh"
ANCHOR="cd $LIVE || exit 1"
MARKER="$EVID/GATE_INSTALLED.txt"

say()  { echo; echo "== $*"; }
stop() { echo "STOP: $*"; echo "RESULT: STOPPED. Nothing was started."; exit 1; }
sha()  { sha256sum "$1" | cut -d' ' -f1; }
preflight() { python3 backend/scripts/evidence_preflight.py --reader "$READER" --need-share; }

say "0. Before anything"
date -u +"%F %T UTC"
echo "code: $(git -C "$SRC" log -1 --format='%h %s' 2>/dev/null)"
[ -f "$OPS/PAUSED" ] && stop "$OPS/PAUSED exists (all PC work is paused)"
[ -n "$SECOND" ] && [ -d "$SECOND" ] || stop "give the second-copy folder as the first argument"
[ -f "$OPS/recovery.disabled" ] || stop "the reader's off switch ($OPS/recovery.disabled) is not there; run this only while the reader is off"
for p in $(pgrep -f cc_recover_classifier_errors.py); do
  case "$(ps -o comm= -p "$p" 2>/dev/null)" in python*) stop "a reader process is running (process id $p)" ;; esac
done
[ "$(sha "$PATCH")" = "$PATCH_SHA" ] || stop "the patch file is not the tested one"
[ "$(sha "$PATCH2")" = "$PATCH2_SHA" ] || stop "the second patch file is not the tested one"
[ -f "$LAUNCHER" ] || stop "launcher not found"

monitor_now="$(sha "$LIVE/$MONITOR")"
reader_now="$(sha "$LIVE/$READER")"
already=no
if [ "$monitor_now" = "$MONITOR_BEFORE" ] && [ "$reader_now" = "$READER_BEFORE" ]; then
  echo "the two live files are the ones the patch was made for"
elif [ -f "$MARKER" ] && grep -q "monitor_after=$monitor_now" "$MARKER" && grep -q "reader_after=$reader_now" "$MARKER"; then
  already=yes
  echo "the gate is already installed (same files as in $MARKER); only proving it again"
else
  stop "the live files changed since they were copied (monitor ${monitor_now:0:8}, reader ${reader_now:0:8})"
fi

if [ "$already" = no ]; then
  say "1. Try it on a throw-away copy ($SCRATCH)"
  rm -rf "$SCRATCH" && mkdir -p "$SCRATCH" || stop "cannot make the scratch folder"
  tar -C "$LIVE" --exclude='backend/scripts/_artifacts' --exclude='__pycache__' \
      --exclude='.pytest_cache' -cf - backend | tar -C "$SCRATCH" -xf - || stop "copy failed"
  for f in $NEW_FILES $TEST_FILES; do
    cp "$SRC/backend/$f" "$SCRATCH/backend/$f" || stop "cannot copy $f"
  done
  out="$(cd "$SCRATCH" && patch -p1 --no-backup-if-mismatch < "$PATCH" 2>&1 \
         && patch -p1 --no-backup-if-mismatch < "$PATCH2" 2>&1)"; rc=$?
  echo "$out"
  [ $rc -eq 0 ] || stop "the patch did not apply on the copy"
  echo "$out" | grep -qi 'fuzz\|FAILED\|reject' && stop "the patch applied only loosely on the copy"
  (cd "$SCRATCH" && python3 -m py_compile "$MONITOR" "$READER" $(for f in $NEW_FILES; do echo "backend/$f"; done)) \
    || stop "compile error on the copy"
  t="$(cd "$SCRATCH/backend" && python3 -m pytest $TEST_FILES -q -p no:cacheprovider 2>&1)"; rc=$?
  echo "$t" | tail -4
  [ $rc -eq 0 ] || { echo "$t" | tail -40; stop "tests failed on the copy"; }
  tests_copy="$(echo "$t" | grep -o '[0-9]* passed' | tail -1)"
  monitor_after="$(sha "$SCRATCH/$MONITOR")"
  reader_after="$(sha "$SCRATCH/$READER")"

  say "2. Back up, then install in $LIVE"
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  backup="$OPS/backup_evidence_gate_$stamp"
  mkdir -p "$backup" "$EVID" "$OPS/logs" || stop "cannot make the backup folder"
  cp "$LIVE/$MONITOR" "$LIVE/$READER" "$LAUNCHER" "$backup/" || stop "backup failed"
  crontab -l > "$backup/crontab.txt" 2>/dev/null
  echo "backup: $backup"
  for f in $NEW_FILES $TEST_FILES; do
    cp "$SRC/backend/$f" "$LIVE/backend/$f" || stop "cannot install $f"
  done
  (cd "$LIVE" && patch -p1 --no-backup-if-mismatch < "$PATCH" >/dev/null 2>&1 \
     && patch -p1 --no-backup-if-mismatch < "$PATCH2" >/dev/null 2>&1) \
    || stop "the patch did not apply on the live files; copy the two files back from $backup"
  [ "$(sha "$LIVE/$MONITOR")" = "$monitor_after" ] && [ "$(sha "$LIVE/$READER")" = "$reader_after" ] \
    || stop "the installed files differ from the tested copy; copy the two files back from $backup"
  echo "installed: 6 new files, 2 test files, 2 patched files (same as the tested copy)"

  if grep -q 'evidence_preflight.py' "$LAUNCHER"; then
    echo "the launcher already has the gate lines"
  else
    [ "$(grep -cxF "$ANCHOR" "$LAUNCHER")" = 1 ] || stop "the launcher has no single line '$ANCHOR'"
    block="$(mktemp)"
    cat > "$block" <<EOF
# Gate (2026-12-25, the owner: the collection must not be able to run without
# keeping the caption times). Set for every start of the reader. The check
# refuses to start the reader when the time-keeping part is missing, off, or
# not in the reader code. Way back needs the owner's word: see
# $EVID/ROLLBACK.txt
export EVIDENCE_DIR=$EVID
export YT_SHARE_DIR=$OPS
unset EVIDENCE_GATE
if ! python3 backend/scripts/evidence_preflight.py --reader $READER --need-share; then
  sleep 300   # the watchdog relaunches at once; do not spin
  exit 78
fi
EOF
    awk -v anchor="$ANCHOR" -v block="$block" '
      { print }
      $0 == anchor { while ((getline line < block) > 0) print line }
    ' "$LAUNCHER" > "$LAUNCHER.new" && bash -n "$LAUNCHER.new" \
      && cat "$LAUNCHER.new" > "$LAUNCHER" && rm -f "$LAUNCHER.new" "$block" \
      || stop "could not add the gate lines to the launcher; copy it back from $backup"
    echo "launcher: gate lines added after '$ANCHOR'"
  fi

  cp "$SRC/ops/pc/evidence_hourly.sh" "$OPS/evidence_hourly.sh"
  cat > "$OPS/evidence_hourly_run.sh" <<EOF
#!/bin/bash
# Hourly check that every video the reader read has its caption times on disk.
export EVIDENCE_DIR=$EVID
export EVIDENCE_TREE=$LIVE
export EVIDENCE_MIRROR_DIR="$SECOND/evidence"
export EVIDENCE_EXPORT_DIR="$SECOND/data-collection/ten_voices/timed_captions"
[ -f $EVID/GATE_ON.txt ] && export EVIDENCE_NOT_BEFORE="\$(cat $EVID/GATE_ON.txt)"
/bin/bash $OPS/evidence_hourly.sh >> $OPS/logs/evidence_hourly.log 2>&1
EOF
  bash -n "$OPS/evidence_hourly_run.sh" || stop "the hourly wrapper has a syntax error"
  echo "hourly check files written (not scheduled yet)"
else
  say "1-2. Already installed: bring the gate's own files up to this code"
  tests_copy="(not re-run)"
  monitor_after="$monitor_now"; reader_after="$reader_now"
  backup="$(grep '^backup=' "$MARKER" | cut -d= -f2-)"
  replaced="$backup/replaced_$(date -u +%Y%m%dT%H%M%SZ)"
  changed=0
  for f in $NEW_FILES $TEST_FILES; do
    cmp -s "$SRC/backend/$f" "$LIVE/backend/$f" && continue
    mkdir -p "$replaced" && cp "$LIVE/backend/$f" "$replaced/" 2>/dev/null
    cp "$SRC/backend/$f" "$LIVE/backend/$f" || stop "cannot update $f"
    echo "updated: backend/$f (the one before is in $replaced)"
    changed=$((changed + 1))
  done
  echo "$changed file(s) updated; the two patched files and the launcher are unchanged"
  (cd "$LIVE" && python3 -m py_compile $(for f in $NEW_FILES; do echo "backend/$f"; done)) \
    || stop "compile error after the update"
  cp "$SRC/ops/pc/evidence_hourly.sh" "$OPS/evidence_hourly.sh"
fi

say "3. Proof: with the time-keeping off, nothing starts"
cd "$LIVE" || stop "cannot enter $LIVE"
fail=0
check() {  # name, wanted exit code, got exit code, last line of output
  if [ "$2" = "$3" ]; then echo "PASS  $1: exit $3 | $4"; else echo "FAIL  $1: exit $3, wanted $2 | $4"; fail=1; fi
}
o="$(env -u EVIDENCE_DIR -u EVIDENCE_GATE YT_SHARE_DIR="$OPS" python3 backend/scripts/evidence_preflight.py --reader "$READER" --need-share 2>&1)"
check "launcher check, evidence folder not named" 78 $? "$(echo "$o" | tail -1)"
o="$(env EVIDENCE_DIR="$EVID" EVIDENCE_GATE=off YT_SHARE_DIR="$OPS" python3 backend/scripts/evidence_preflight.py --reader "$READER" --need-share 2>&1)"
check "launcher check, gate switched off" 78 $? "$(echo "$o" | tail -1)"
o="$(env -u EVIDENCE_GATE EVIDENCE_DIR="$EVID" YT_SHARE_DIR="$OPS" python3 backend/scripts/evidence_preflight.py --reader "$READER" --need-share 2>&1)"
check "launcher check, everything in place" 0 $? "$(echo "$o" | tail -1)"
mkdir -p /tmp/evidence-gate-proof
o="$(env -u DATABASE_URL -u RECOVERY_DATABASE_URL -u DATABASE_PUBLIC_URL -u EVIDENCE_DIR -u EVIDENCE_GATE \
     timeout 60 python3 "$READER" --limit 1 --checkpoint-path /tmp/evidence-gate-proof/cp.json 2>&1)"
rc=$?
check "the reader itself, no database address, evidence folder not named" 78 $rc "$(echo "$o" | grep 'NOT STARTING' | tail -1 | cut -c1-160)"
echo "$o" | grep -q 'NOT STARTING' || { echo "FAIL  the reader did not print NOT STARTING"; fail=1; }
t="$(cd "$LIVE/backend" && python3 -m pytest $TEST_FILES -q -p no:cacheprovider 2>&1)"; rc=$?
tests_live="$(echo "$t" | grep -o '[0-9]* passed' | tail -1)"
check "tests in the installed code (a video without saved times is not read and not recorded)" 0 $rc "$(echo "$t" | tail -1)"
[ $fail -eq 0 ] || { echo "$t" | tail -30; stop "the proof did not come out as expected; the reader stays off"; }

say "4. The shared YouTube files (read only)"
today="$(date -u +%F)"
[ -e "$OPS/YT_BLOCKED" ] && stop "$OPS/YT_BLOCKED exists: YouTube blocked this address; only a person clears it"
[ -f "$OPS/YT_PRIORITY_LEFT" ] || stop "$OPS/YT_PRIORITY_LEFT is missing"
echo "requests logged today: $(wc -l < "$OPS/yt_requests/$today.jsonl" 2>/dev/null || echo 0)"
echo "last one: $(tail -1 "$OPS/yt_requests/$today.jsonl" 2>/dev/null | cut -c1-120)"
echo "priority captions still to fetch: $(cat "$OPS/YT_PRIORITY_LEFT")"
echo "may the reader ask now: $(cd "$LIVE/backend" && YT_SHARE_DIR="$OPS" python3 -c "from jobs import yt_share; print(yt_share.may_request('worker'))" 2>&1 | tail -1)"

{
  echo "installed_at=$(date -u +'%F %T')"
  echo "code=$(git -C "$SRC" log -1 --format=%H 2>/dev/null)"
  echo "backup=$backup"
  echo "monitor_after=$monitor_after"
  echo "reader_after=$reader_after"
  echo "launcher_after=$(sha "$LAUNCHER")"
  echo "second_copy=$SECOND"
  echo "tests_copy=$tests_copy"
  echo "tests_live=$tests_live"
} > "$MARKER"

say "RESULT: PASS. The gate is installed and proven. The reader is still OFF."
echo "tests on the copy: $tests_copy; in the installed code: $tests_live"
echo "backup: $backup"
echo "next: bash $SRC/ops/pc/gate_2_reader_back.sh"

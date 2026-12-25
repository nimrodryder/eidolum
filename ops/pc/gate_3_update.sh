#!/bin/bash
# STEP 3 on the collection PC (any time after step 2; the reader may be running):
#
#   bash ops/pc/gate_3_update.sh
#
# Two small improvements to what steps 1 and 2 installed:
#   a. the reader takes a video's captions from its kept times file when the
#      file is already on disk, instead of asking YouTube a second time
#      (happens after a restart between the fetch and the reading)
#   b. the hourly check also says whether the reader is running, and reports a
#      reader that has been gone for more than two hours, and the shared
#      YouTube stop file
#
# What it does, in this order:
#   1. tries the change on a throw-away copy and runs the tests there
#   2. keeps the files it is about to replace in the install's backup folder
#   3. installs: the gate's own files first, the reader file last (so a reader
#      that starts in between never meets a half-installed change)
#   4. runs the hourly check once (files only) and prints its line
#
# It stops or starts nothing, reads and writes no database, and sends nothing
# to YouTube. A reader that is running keeps the code it was started with; it
# uses the new file from its next start. The report row to the database
# (EVIDENCE_REPORT_TO_DB) stays off.
set -u

SRC="$(cd "$(dirname "$0")/../.." && pwd)"
OPS="$HOME/eidolum-ops"
LIVE="$HOME/quantanalytics"
EVID="$OPS/evidence"
SCRATCH="${GATE_SCRATCH:-/tmp/evidence-gate-update}"
MARKER="$EVID/GATE_INSTALLED.txt"

PATCH="$SRC/ops/pc/live_reuse_kept_times_2026_12_25.patch"
PATCH_SHA=77213c49620a0ec5e331303423441301eaee89231b62f333eef6cd3399b24d8f
READER=backend/scripts/cc_recover_classifier_errors.py
READER_GATED=1a750542b828ba290f8af4c1160b027acaee18c8cf8c528cf78c1bfc806026a4
READER_REUSE=9e257b44f7ffceb7ce74a75971f84fe84b3f9878d2dc00e2c948c596dbb39668
NEW_FILES="jobs/evidence_files.py jobs/yt_share.py scripts/evidence_preflight.py scripts/evidence_hourly.py scripts/evidence_trial.py scripts/evidence_report.py"
TEST_FILES="tests/test_evidence_gate.py tests/test_evidence_files.py"

say()  { echo; echo "== $*"; }
stop() { echo "STOP: $*"; echo "RESULT: STOPPED."; exit 1; }
sha()  { sha256sum "$1" | cut -d' ' -f1; }
put()  { cp "$1" "$2.new$$" && mv -f "$2.new$$" "$2"; }   # whole file or nothing

say "0. Before anything"
date -u +"%F %T UTC"
echo "code: $(git -C "$SRC" log -1 --format='%h %s' 2>/dev/null)"
[ -f "$OPS/PAUSED" ] && stop "$OPS/PAUSED exists (all PC work is paused)"
[ -f "$MARKER" ] || stop "the gate is not installed on this PC ($MARKER is missing)"
[ "$(sha "$PATCH")" = "$PATCH_SHA" ] || stop "the patch file is not the tested one"
reader_now="$(sha "$LIVE/$READER")"
case "$reader_now" in
  "$READER_GATED") reader_done=no;  echo "the reader file is the gated one the change was made for" ;;
  "$READER_REUSE") reader_done=yes; echo "the reader file already has the change; only the other files are brought up to date" ;;
  *) stop "the reader file is neither the gated one nor the changed one (${reader_now:0:8})" ;;
esac
backup="$(grep '^backup=' "$MARKER" | cut -d= -f2-)"
[ -d "$backup" ] || stop "the install's backup folder is missing ($backup)"

say "1. Try it on a throw-away copy ($SCRATCH)"
rm -rf "$SCRATCH" && mkdir -p "$SCRATCH" || stop "cannot make the scratch folder"
tar -C "$LIVE" --exclude='backend/scripts/_artifacts' --exclude='__pycache__' \
    --exclude='.pytest_cache' -cf - backend | tar -C "$SCRATCH" -xf - || stop "copy failed"
for f in $NEW_FILES $TEST_FILES; do
  cp "$SRC/backend/$f" "$SCRATCH/backend/$f" || stop "cannot copy $f"
done
if [ "$reader_done" = no ]; then
  out="$(cd "$SCRATCH" && patch -p1 --no-backup-if-mismatch < "$PATCH" 2>&1)"; rc=$?
  echo "$out"
  [ $rc -eq 0 ] || stop "the patch did not apply on the copy"
  echo "$out" | grep -qi 'fuzz\|FAILED\|reject' && stop "the patch applied only loosely on the copy"
fi
[ "$(sha "$SCRATCH/$READER")" = "$READER_REUSE" ] || stop "the changed reader on the copy is not the tested one"
(cd "$SCRATCH" && python3 -m py_compile "$READER" $(for f in $NEW_FILES; do echo "backend/$f"; done)) \
  || stop "compile error on the copy"
t="$(cd "$SCRATCH/backend" && python3 -m pytest $TEST_FILES -q -p no:cacheprovider 2>&1)"; rc=$?
echo "$t" | tail -2
[ $rc -eq 0 ] || { echo "$t" | tail -40; stop "tests failed on the copy; nothing was installed"; }
tests_copy="$(echo "$t" | grep -o '[0-9]* passed' | tail -1)"
o="$(cd "$SCRATCH" && env -u EVIDENCE_GATE EVIDENCE_DIR="$EVID" YT_SHARE_DIR="$OPS" \
     python3 backend/scripts/evidence_preflight.py --reader "$READER" --need-share 2>&1)" \
  || stop "the launcher check refuses the changed reader: $(echo "$o" | tail -1)"
echo "$o" | tail -1
# The kept files on this PC must give back their own text (read only).
real="$(cd "$SCRATCH/backend" && EVIDENCE_DIR="$EVID" python3 -c "
import os
from pathlib import Path
from jobs import evidence_files as ef
ids = sorted(p.name.split('.')[0] for p in (Path(os.environ['EVIDENCE_DIR']) / 'segments').glob('*/*.json.gz')
             if p.name.count('.') == 2)
good = sum(1 for v in ids if ef.load_rich(v) is not None)
print(len(ids), good)" 2>&1 | tail -1)"
echo "kept times files on this PC: ${real% *}; rebuilt to exactly their fetched text: ${real#* }"
[ "${real% *}" = "${real#* }" ] || stop "a kept file does not give back its own text; nothing was installed"

say "2. Keep what is about to be replaced"
replaced="$backup/replaced_$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$replaced" || stop "cannot make $replaced"
cp "$LIVE/$READER" "$replaced/" || stop "backup failed"
for f in $NEW_FILES $TEST_FILES; do
  [ -f "$LIVE/backend/$f" ] && cp "$LIVE/backend/$f" "$replaced/"
done
cp "$OPS/evidence_hourly.sh" "$replaced/" 2>/dev/null
echo "kept in: $replaced"

say "3. Install"
changed=0
for f in $NEW_FILES $TEST_FILES; do
  cmp -s "$SRC/backend/$f" "$LIVE/backend/$f" && continue
  put "$SRC/backend/$f" "$LIVE/backend/$f" || stop "cannot install $f (way back: copy the files from $replaced)"
  echo "installed: backend/$f"; changed=$((changed + 1))
done
put "$SRC/ops/pc/evidence_hourly.sh" "$OPS/evidence_hourly.sh" || stop "cannot install the hourly wrapper"
if [ "$reader_done" = no ]; then
  put "$SCRATCH/$READER" "$LIVE/$READER" || stop "cannot install the reader (way back: copy it from $replaced)"
  echo "installed: $READER"; changed=$((changed + 1))
fi
[ "$(sha "$LIVE/$READER")" = "$READER_REUSE" ] || stop "the installed reader is not the tested one (way back: copy it from $replaced)"
echo "$changed file(s) installed"
{
  echo "updated_at=$(date -u +'%F %T')"
  echo "code=$(git -C "$SRC" log -1 --format=%H 2>/dev/null)"
  echo "reader_after=$READER_REUSE"
  echo "replaced=$replaced"
  echo "tests_copy_update=$tests_copy"
} >> "$MARKER"

say "4. The hourly check, once, by hand (files only)"
if [ -x "$OPS/evidence_hourly_run.sh" ] || [ -f "$OPS/evidence_hourly_run.sh" ]; then
  bash "$OPS/evidence_hourly_run.sh"; echo "hourly check exit code: $?"
  tail -3 "$OPS/logs/evidence_hourly.log" 2>/dev/null | cut -c1-400
else
  echo "NOT RUN: $OPS/evidence_hourly_run.sh is missing"
fi

say "RESULT: PASS. Nothing was stopped or started."
echo "tests on the copy: $tests_copy"
echo "the reader uses the new file from its next start; the hourly check uses it from now"
echo "way back: copy the files in $replaced over the installed ones"

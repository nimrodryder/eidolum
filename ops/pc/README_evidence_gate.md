# Caption-time gate on the collection PC (2026-12-25)

The owner's rule: video collection must not be able to run without keeping
the time of every caption line. Three layers, all in this branch:

1. Launcher. Before the reader starts, `backend/scripts/evidence_preflight.py`
   checks that `EVIDENCE_DIR` is set and writable and that the reader code
   carries the gate. Exit 78 = the launcher does not start the reader. Lines for
   the PC's launcher (after it has changed into the checkout):

       export EVIDENCE_DIR="$HOME/eidolum-ops/evidence"
       export YT_SHARE_DIR="$HOME/eidolum-ops"
       unset EVIDENCE_GATE
       if ! python3 backend/scripts/evidence_preflight.py \
            --reader backend/scripts/cc_recover_classifier_errors.py --need-share; then
         sleep 300   # the watchdog relaunches at once; do not spin
         exit 78
       fi

2. Reader start. `cc_recover_classifier_errors.py` calls
   `evidence_files.require_ready()` first and returns 78 when it refuses.
3. Every video. `evidence_files.times_kept()` runs on each fetched transcript,
   in the reader script and again in `_process_one_video`. A video whose times
   are not on disk is not read and not recorded; it stays queued (6 h cooldown
   in the reader script) and is tried again. `held_no_times.jsonl` lists them.

`ops/pc/live_gate_2026_12_25.patch` is the same change fitted to the PC's
checkout (an older local tree with its own edits); apply with `patch -p1` from
the checkout root, after copying `jobs/evidence_files.py`, `jobs/yt_share.py`,
`scripts/evidence_preflight.py` and `scripts/evidence_hourly.py` into it.

`jobs/yt_share.py` is the shared YouTube allowance for one address: stop file
`YT_BLOCKED`, a request log per UTC day, a one-minute gap, 150 requests a day
for everyone, and room kept for the priority caption fetch while
`YT_PRIORITY_LEFT` is above zero.

`ops/pc/evidence_hourly.sh` is the hourly check, export and second copy.

Way back (needs the owner's word): remove the launcher lines above and start
the reader with `EVIDENCE_GATE=off`, or reverse the patch with `patch -R -p1`.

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

## Installing on the PC: two commands

The install is two scripts, so the owner approves two readable commands and
not a long list of small ones. Each prints what it does and stops at the
first thing that is not as expected.

1. `bash ops/pc/gate_1_install_and_prove.sh SECOND_COPY_FOLDER` while the
   reader is off. Tries the change on a throw-away copy, backs up, installs,
   and proves the gate (launcher check and the reader itself must exit 78 with
   the time-keeping off; the tests must pass in the installed code). Starts
   nothing, touches no database, sends nothing to YouTube.
2. `bash ops/pc/gate_2_reader_back.sh` brings the reader back: removes the two
   off switches, starts the keeper, waits for the launcher check's "ok" line
   (on a refusal it puts the off switches back), re-enables the restart task,
   brings back the two extra-channels schedule lines and adds the hourly check.

Both were tried on a rebuilt stand-in of the PC's folders (pass case, re-run,
and a refusing launcher).

Stopping the reader: `bash ops/pc/reader_stop.sh` (step 2 copies it to
`~/eidolum-ops/youtube_reader_stop.sh`). The two off-switch files stop only
the reader's keepers; a reader that is already running goes on until it gets
the stop signal, which this script sends by process id. Step 2 uses the same
script when the gate refuses. Step 2 was tried against a stand-in keeper that
empties the reader's log at launch and leaves a reader running (ok, refusal,
reader without the evidence folder, and an old "ok" line in an old log).

## Step 3 (optional, the reader may be running): `bash ops/pc/gate_3_update.sh`

Adds two things on top of steps 1 and 2 and stops or starts nothing:

- **No second request for a video already fetched.** The reader looks for the
  video's kept times file first (`evidence_files.load_rich`). The file is used
  only when its caption lines rebuild exactly the text that was fetched (same
  sha256 and length); otherwise the reader fetches as before. Before this, a
  restart between the fetch and the reading cost one request of the shared
  150 a day per video. Switch: `EVIDENCE_REUSE=off`.
- **The hourly check says when the reader is down.** It looks for the reader
  among the running programs (script name only, nothing of a command line is
  kept), remembers when it last saw it (`reader_seen.json` in the evidence
  folder), and reports a fault when the reader has been gone for more than two
  hours and was not stopped on purpose (`recovery.disabled`). The shared
  YouTube stop file (`YT_BLOCKED`) is reported the same way. A fault goes to
  CHECK_STATUS.txt and the alert file, as a video without times does.

The script tries the change on a throw-away copy (tests, launcher check, and
every kept file on the PC must rebuild its own text), keeps the replaced files
under the install's backup folder, installs the gate's own files first and the
reader last, and runs the hourly check once. A running reader keeps its code
until its next start. Tried on the stand-in: first run, re-run, reader
running, reader gone for 1 h and 3 h, stop file, PAUSED.

## Who reads the hourly check: the daily health email

Two lines of defence, both in `backend/jobs/evidence_health.py`, shown in the
daily health email (`jobs/health_alert.py`):

1. From the database alone: when a YouTube video was last read. Red after 24
   hours (`HEALTH_YT_SILENT_HOURS`). Works from the merge on, needs nothing
   from the PC, and also catches a PC that is off.
2. From one row the PC writes each hour (config key `evidence_hourly_last`,
   `backend/scripts/evidence_report.py`): videos read without caption times,
   a reader down for more than two hours, the stop file, and a check that
   stopped reporting (red after 4 hours). **Off** until the PC's hourly run
   script sets `EVIDENCE_REPORT_TO_DB=on` and `EVIDENCE_REPORT_RUNNER` (the
   command that provides the database address in the environment). It is one
   small upsert an hour into the production database, so it needs the owner's
   own approval; until then the email shows only line 1.

   The runner must provide `DATABASE_PUBLIC_URL`. On the hosting side that
   variable belongs to the database's own service (`railway run -s Postgres`),
   not to the worker's service, whose only address works inside the hosting
   network. The script refuses such an address, and its `--dry-run` opens the
   connection (read only, `SELECT 1`), so the wrong runner fails in the dry
   run. Before switching on: check by variable name that the runner provides
   the public address, run the dry run under it, then one real run and read
   the row back. The wrapper also needs the hosting CLI on its PATH under
   cron. On since 2026-12-25 on the collection PC.

## The server (no evidence folder)

The server worker runs the channel monitor every 30 minutes and the history
backfill every hour (`backend/worker.py`). Checked 2026-12-25 (read only, the
database and the server's log): every transcript fetch there fails at the
proxy, the video is recorded with its ProxyError status, nothing is read and
no call is inserted; those rows are the queue the collection PC's reader
works through. The gate does not touch that path.

If a fetch on the server ever succeeds, the server still may not read the
video, because it has nowhere to keep the caption times. It records the video
as `queued_pc` (`evidence_files.held_status()`), which the PC's reader takes
first, and stores nothing else. The history backfill has its own copy of the
per-video function; it carries the same gate, and a test fails if any reader
in `jobs/` fetches and classifies without it. Reading videos on the server
again needs a durable place for the times first (not the container's disk).

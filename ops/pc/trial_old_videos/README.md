# Old videos of trial channels (PC reader)

Found 2026-12-27. The PC reader's queue has no publish-date limit. When a
trial channel is added, the server's history job can record the channel's
oldest uploads (three years back) as proxy errors in the minutes before the
seed sync switches the channel off, and those rows are part of the PC queue.
They would be read with the home address's daily requests, far outside the
trial's window.

The change: a trial channel's video whose fetch died on the server's proxy is
taken only when it was published in the last N days
(`RECOVERY_EXTRA_PROXY_MAX_AGE_DAYS=N` in the launcher). Videos the PC queued
itself (`queued_pc`), `classifier_error` rows and best channels are untouched.
Unset or 0 = no limit, exactly as before. A value that is not a whole number
stops the worker at start with a plain message.

The reader on the PC is not the repo's reader (it has local edits), so the
change ships as a guarded apply script, like the other `live_*.patch` files.

## Files

- `apply_trial_old_videos.py`: `--check` writes nothing; `--write` writes
  `PATH.new` beside the reader and the launcher. The reader is changed only
  when its sha256 is `9e257b44...9668`; the result is `933c7ac1...5cbb`.
- `live_trial_old_videos_2026_12_27.patch`: the same reader change as a diff,
  for reading.
- `test_live_trial_old_videos.py`: 13 tests on a real Postgres, run against a
  named reader file. Before the change 6 fail, after it all pass.
- `../argv_address_scan.py`: says whether any running process holds a database
  address in its arguments, without printing arguments. Must print 0 after
  every worker start.

## Install on the PC (the owner's word is needed: it restarts the worker)

1. `python3 apply_trial_old_videos.py --reader ~/quantanalytics/backend/scripts/cc_recover_classifier_errors.py --launcher ~/eidolum-ops/launch_worker.sh --check`
   must end with `RESULT: ready, nothing written`. Anything else: stop.
2. `bash ~/eidolum-ops/youtube_reader_stop.sh`
3. Copy both files to `~/eidolum-ops/backup_trial_old_videos_<UTC stamp>/`.
4. Run the same command with `--write`, copy each `.new` over its file,
   check the two sha256 values it printed, remove the `.new` files.
5. Append `launcher_after=<sha256 of the launcher>` to
   `~/eidolum-ops/evidence/GATE_INSTALLED.txt`.
6. Start: remove `~/eidolum-ops/recovery.disabled` and
   `~/eidolum-ops/recovery_watchdog.stop`, then `bash ~/eidolum-ops/ensure.sh`.
7. In `/tmp/full_recovery.out` look for `[evidence-preflight] ok` and
   `trial channels: N | their proxy-failed videos: only if published in the last 30 days`.
   Run `python3 argv_address_scan.py` as a file: it must print 0.

Undo: stop script, copy the two backup files back, start as in step 6.

## Tests

    READER_FILE=/path/to/cc_recover_classifier_errors.py \
    TEST_PG_URL=postgresql+psycopg2://user@/db?host=/tmp/sock&port=55432 \
    python -m pytest ops/pc/trial_old_videos/test_live_trial_old_videos.py -q

They need a throw-away Postgres and are skipped without the two settings, so
the repo's CI does not run them.

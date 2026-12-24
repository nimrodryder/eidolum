"""Patch the live PC worker tree so YouTube calls without a stated time are
stored unscored (same change as PR 210, for the PC's own copy of the code).

A call whose period was guessed from the topic (category_default), mapped
from a vague phrase (inferred) or missing gets evaluation_deferred=TRUE with
reason 'no_date'. The evaluator skips it and the site shows "No date given,
not scored". Long-horizon deferrals keep their reason. Setting
YT_SCORE_ONLY_STATED_TIME=0 in the worker's environment turns it off.

One file, two spots, with a backup:
  backend/jobs/youtube_classifier.py

  python3 patch_pc_no_stated_time_2026_12_24.py ~/quantanalytics            # dry run
  python3 patch_pc_no_stated_time_2026_12_24.py ~/quantanalytics --apply    # backup + write + compile
  python3 patch_pc_no_stated_time_2026_12_24.py ~/quantanalytics --undo BACKUP_DIR

The running worker keeps the old code until it restarts.
"""
from __future__ import annotations

import argparse
import difflib
import os
import py_compile
import shutil
import sys
from datetime import datetime, timezone

REL = "backend/jobs/youtube_classifier.py"
MARK = "SCORE_ONLY_STATED_TIME"

OLD_A = '_VALID_TIMEFRAME_SOURCES = {"explicit", "category_default", "inferred"}\n'
NEW_A = OLD_A + '''
# Calls whose time the speaker did not state are stored unscored
# (evaluation_deferred, reason 'no_date'). Set YT_SCORE_ONLY_STATED_TIME=0
# to go back to scoring guessed periods.
SCORE_ONLY_STATED_TIME = os.getenv("YT_SCORE_ONLY_STATED_TIME", "1") != "0"
'''

OLD_B = ('        return fields, window_days, eval_date\n'
         '    except Exception as _e:\n'
         '        log.info("[YT-CLF] _resolve_metadata_enrichment failed: %s", _e)\n')
NEW_B = '''        # Owner rule (2026-12-23): a YouTube call is scored only when the
        # speaker stated the time. A guessed, vague-phrase or default period
        # keeps the call on the site as "No date given, not scored".
        if (
            SCORE_ONLY_STATED_TIME
            and fields.get("timeframe_source") != "explicit"
            and not fields.get("evaluation_deferred")
        ):
            fields["evaluation_deferred"] = True
            fields["evaluation_deferred_reason"] = "no_date"
            if stats is not None:
                stats["no_stated_time_unscored"] = int(
                    stats.get("no_stated_time_unscored", 0)) + 1

''' + OLD_B


def patched(text: str) -> tuple[str, int, list[str]]:
    if MARK in text:
        return text, 0, []
    missing = []
    if text.count(OLD_A) != 1:
        missing.append("timeframe-sources line")
    if text.count(OLD_B) != 1:
        missing.append("end of _resolve_metadata_enrichment")
    if "\nimport os\n" not in text:
        missing.append("import os")
    if missing:
        return text, 0, missing
    return text.replace(OLD_A, NEW_A).replace(OLD_B, NEW_B), 2, []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--undo", metavar="BACKUP_DIR")
    a = ap.parse_args()
    path = os.path.join(os.path.expanduser(a.tree), REL)

    if a.undo:
        src = os.path.join(os.path.expanduser(a.undo), REL)
        if not os.path.exists(src):
            print(f"no backup of {REL} in {a.undo}")
            return 1
        shutil.copy2(src, path)
        print(f"restored {REL} from {a.undo}")
        return 0

    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    new, n, missing = patched(text)
    if missing:
        print(f"{REL}: missing {', '.join(missing)}; nothing changed")
        return 1
    print(f"{REL}: {n} change(s)" if n else f"{REL}: 0 change(s) (already patched)")
    if not n:
        return 0
    if not a.apply:
        sys.stdout.writelines(difflib.unified_diff(
            text.splitlines(True), new.splitlines(True), REL, REL + " (patched)"))
        print("dry run: nothing written. Add --apply to write.")
        return 0

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.expanduser(f"~/eidolum-ops/backup_no_stated_time_{stamp}")
    os.makedirs(os.path.join(backup, os.path.dirname(REL)), exist_ok=True)
    shutil.copy2(path, os.path.join(backup, REL))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(new)
    try:
        py_compile.compile(path, doraise=True)
    except py_compile.PyCompileError as e:
        shutil.copy2(os.path.join(backup, REL), path)
        print(f"compile failed, restored: {e}")
        return 1
    print(f"applied; backup {backup}")
    print(f"undo: python3 {os.path.abspath(__file__)} {a.tree} --undo {backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

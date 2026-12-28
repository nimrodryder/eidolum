#!/usr/bin/env python3
"""Hourly housekeeping for the caption-time files. Files only: no database,
no network (the optional report to the database is a separate script,
evidence_report.py, fed by --report-json).

1. CHECK. Reads the video reader's own log and, for every video it finished
   reading in the last --hours, looks for that video's times file. A video
   that was read with no times on disk means the gate was bypassed: the
   script writes the alert file and exits 1. The result line always goes to
   the status file, with the time, so a stale status is visible too.
   READER (--ops-dir). Also says whether the video reader is running. A
   reader that has been gone for more than --down-hours (default 2), while
   nobody stopped it on purpose (the recovery.disabled file) is a fault too,
   and so is the shared YouTube stop file (YT_BLOCKED), which only a person
   removes. The moment the reader was last seen is kept in
   <EVIDENCE_DIR>/reader_seen.json.
   ADDRESS (--address-scan FILE). Also counts the running processes that
   hold a database address in their ARGUMENTS, where any program on the
   machine can read it. Only the count and the programs' names are kept;
   no part of any argument is printed, stored or written. A variable's
   name alone is not an address and is not counted. FILE is where the
   every-minute sampler (--address-sample FILE, a mode of its own that
   does nothing else) notes each minute in which it saw one, so a job
   that ran for a minute between two hourly checks is reported too. A
   count above zero now, or any sample in the last --hours, is a fault.
2. EXPORT (--export-dir). Writes each kept video once as <id>.json in the
   shape the timed-caption fetch uses ({segments: [{text, start, duration}],
   text}, seconds), so a page that needs the second of a quote does not ask
   YouTube again. A file that is already there is never replaced.

  python3 backend/scripts/evidence_hourly.py --worker-log PATH \
      --not-before "2026-12-25 16:00:00" \
      --status-file PATH --alert-file PATH --export-dir DIR
"""
import argparse
import gzip
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from jobs import evidence_files  # noqa: E402

# "2026-12-24 17:03:11 [recover] video=abc -> ok_inserted, 2 preds (attempt 1)"
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \[recover\] video=(\S+) -> ([^,\s]+)")
# Statuses that mean the video's words were read by the reader.
READ_STATUSES = {"ok_inserted", "ok_no_predictions", "classifier_error"}


def check(worker_log: Path, hours: float, now: datetime | None = None,
          not_before: datetime | None = None) -> dict:
    """``not_before``: ignore reads older than this (the moment the gate was
    switched on; videos read before it have no times and are not a fault)."""
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(hours=hours)
    if not_before is not None and not_before > since:
        since = not_before
    out = {"at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "hours": hours, "read": 0,
           "with_times": 0, "missing": [], "held": 0, "problem": None}
    base = evidence_files.evidence_dir()
    if base is None:
        out["problem"] = "EVIDENCE_DIR is not set"
        return out
    try:
        lines = worker_log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as e:
        out["problem"] = f"cannot read the reader log: {type(e).__name__}"
        return out
    seen = set()
    for raw in lines:
        m = LINE.match(raw)
        if not m or m.group(3) not in READ_STATUSES:
            continue
        at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        vid = m.group(2)
        if at < since or vid in seen:
            continue
        seen.add(vid)
        out["read"] += 1
        if evidence_files.has_times(vid):
            out["with_times"] += 1
        else:
            out["missing"].append(vid)
    try:
        with open(base / evidence_files.HELD_LOG_NAME, encoding="utf-8") as fh:
            for raw in fh:
                try:
                    at = datetime.strptime(json.loads(raw)["at"], "%Y-%m-%dT%H:%M:%SZ")
                    if at.replace(tzinfo=timezone.utc) >= since:
                        out["held"] += 1
                except Exception:
                    continue
    except FileNotFoundError:
        pass
    return out


READER_PATTERN = "cc_recover_classifier_errors.py"
SEEN_NAME = "reader_seen.json"
FMT = "%Y-%m-%dT%H:%M:%SZ"


def reader_alive(proc_root: Path = Path("/proc"), pattern: str = READER_PATTERN) -> bool | None:
    """True when a python process runs the reader script. Looks at the name
    of the program and of its script only; nothing of a command line is
    printed or kept. None when the process list cannot be read."""
    try:
        entries = [p for p in proc_root.iterdir() if p.name.isdigit()]
    except OSError:
        return None
    for entry in entries:
        try:
            parts = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if not parts or b"python" not in os.path.basename(parts[0]):
            continue
        if any(os.path.basename(a).decode("utf-8", "replace") == pattern for a in parts[1:4]):
            return True
    return False


def reader_state(ops_dir: Path, now: datetime | None = None, down_hours: float = 2.0,
                 alive: bool | None = None, proc_root: Path = Path("/proc")) -> dict:
    """Is the video reader running, and if not, for how long and why.

    ``fault`` is a short English reason or None. Not a fault: a reader that
    was stopped on purpose (recovery.disabled), and a reader gone for less
    than ``down_hours``."""
    now = now or datetime.now(timezone.utc)
    if alive is None:
        alive = reader_alive(proc_root)
    out = {"alive": alive, "stopped_on_purpose": (ops_dir / "recovery.disabled").exists(),
           "last_seen": None, "down_hours": None, "yt_blocked_since": None, "fault": None}
    try:
        blocked = ops_dir / "YT_BLOCKED"
        if blocked.exists():
            out["yt_blocked_since"] = datetime.fromtimestamp(
                blocked.stat().st_mtime, timezone.utc).strftime(FMT)
    except OSError:
        pass
    base = evidence_files.evidence_dir()
    seen = {}
    if base is not None:
        try:
            seen = json.loads((base / SEEN_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            seen = {}
    if alive:
        seen["last_seen"] = now.strftime(FMT)
    seen.setdefault("first_checked", now.strftime(FMT))
    if base is not None:
        try:
            base.mkdir(parents=True, exist_ok=True)
            tmp = base / (SEEN_NAME + f".tmp{os.getpid()}")
            tmp.write_text(json.dumps(seen), encoding="utf-8")
            os.replace(tmp, base / SEEN_NAME)
        except OSError:
            pass
    out["last_seen"] = seen.get("last_seen")
    if alive is False:
        try:
            since = datetime.strptime(seen.get("last_seen") or seen["first_checked"], FMT)
            out["down_hours"] = round(
                (now - since.replace(tzinfo=timezone.utc)).total_seconds() / 3600, 1)
        except (KeyError, ValueError):
            out["down_hours"] = None
    faults = []
    if alive is None:
        faults.append("cannot read the process list")
    elif (alive is False and not out["stopped_on_purpose"]
          and (out["down_hours"] is None or out["down_hours"] > down_hours)):
        faults.append(f"the video reader has not been running for {out['down_hours']} h")
    if out["yt_blocked_since"]:
        faults.append(f"YouTube stop file present since {out['yt_blocked_since']}: every "
                      f"YouTube request from this machine waits until a person removes it")
    out["fault"] = "; ".join(faults) or None
    return out


# The same two patterns as ops/pc/argv_address_scan.py (a test keeps them
# equal). An address is the text of the address itself; a variable's NAME
# (DATABASE_URL="$OTHER" before the shell expands it) is not one.
ADDRESS = re.compile(rb"postgres(?:ql)?(?:\+\w+)?://[^\s\0'\"$]")
ADDRESS_WITH_PASSWORD = re.compile(rb"postgres(?:ql)?(?:\+\w+)?://[^\s\0/@:]+:[^\s\0/@]+@")
MAX_PROGRAMS = 8


def address_in_arguments(proc_root: Path = Path("/proc"), me: int | None = None) -> dict:
    """How many running processes hold a database address in their arguments.

    Returns {"count", "with_password", "programs"}; count is None when the
    process list cannot be read. ``programs`` are the kernel's short program
    names (/proc/PID/comm), never arguments. The arguments are looked at in
    memory for the two patterns only and are not returned, printed or
    written anywhere."""
    me = os.getpid() if me is None else me
    try:
        entries = [p for p in proc_root.iterdir() if p.name.isdigit()]
    except OSError:
        return {"count": None, "with_password": None, "programs": []}
    count = with_password = 0
    programs = set()
    for entry in entries:
        if int(entry.name) == me:
            continue
        try:
            data = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if not ADDRESS.search(data):
            continue
        count += 1
        if ADDRESS_WITH_PASSWORD.search(data):
            with_password += 1
        try:
            name = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            name = "?"
        programs.add(re.sub(r"[^A-Za-z0-9._+-]", "?", name)[:20] or "?")
    return {"count": count, "with_password": with_password,
            "programs": sorted(programs)[:MAX_PROGRAMS]}


def address_sample(samples_file: Path, now: datetime | None = None,
                   proc_root: Path = Path("/proc")) -> dict:
    """The every-minute sampler: one scan; a line is added to
    ``samples_file`` only when something was found. Never raises."""
    now = now or datetime.now(timezone.utc)
    found = address_in_arguments(proc_root)
    if found["count"]:
        try:
            samples_file.parent.mkdir(parents=True, exist_ok=True)
            with open(samples_file, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"at": now.strftime(FMT), **found}) + "\n")
        except OSError:
            pass
    return found


def address_state(samples_file: Path | None, hours: float, now: datetime | None = None,
                  proc_root: Path = Path("/proc")) -> dict:
    """The scan now plus what the sampler saw in the last ``hours``."""
    now = now or datetime.now(timezone.utc)
    found = address_in_arguments(proc_root)
    out = {"now": found["count"], "with_password_now": found["with_password"],
           "programs_now": found["programs"], "hours": hours, "samples": 0,
           "samples_with_password": 0, "last_seen": None, "programs_seen": [],
           "unreadable_lines": 0, "fault": None}
    since = now - timedelta(hours=hours)
    seen = set()
    if samples_file is not None:
        try:
            with open(samples_file, encoding="utf-8") as fh:
                for raw in fh:
                    if not raw.strip():
                        continue
                    try:
                        rec = json.loads(raw)
                        at = datetime.strptime(rec["at"], FMT).replace(tzinfo=timezone.utc)
                        n = int(rec["count"])
                    except Exception:
                        out["unreadable_lines"] += 1
                        continue
                    if at < since or n <= 0:
                        continue
                    out["samples"] += 1
                    if int(rec.get("with_password") or 0) > 0:
                        out["samples_with_password"] += 1
                    if out["last_seen"] is None or rec["at"] > out["last_seen"]:
                        out["last_seen"] = rec["at"]
                    seen.update(re.sub(r"[^A-Za-z0-9._+-]", "?", str(x))[:20]
                                for x in (rec.get("programs") or [])[:MAX_PROGRAMS])
        except FileNotFoundError:
            pass
        except OSError:
            out["unreadable_lines"] += 1
    out["programs_seen"] = sorted(seen)[:MAX_PROGRAMS]
    faults = []
    if out["now"] is None:
        faults.append("cannot read the process list")
    elif out["now"] > 0:
        faults.append(f"{out['now']} running process(es) hold a database address in their "
                      f"arguments ({out['with_password_now']} with a password; programs: "
                      f"{', '.join(out['programs_now']) or '?'})")
    if out["samples"]:
        faults.append(f"seen in {out['samples']} minute sample(s) in the last {hours:g} h, "
                      f"last {out['last_seen']} ({out['samples_with_password']} with a "
                      f"password; programs: {', '.join(out['programs_seen']) or '?'})")
    if out["unreadable_lines"]:
        faults.append(f"{out['unreadable_lines']} line(s) of the sample file cannot be read")
    out["fault"] = "; ".join(faults) or None
    return out


def status_line(r: dict) -> str:
    if r["problem"]:
        return f"{r['at']} CANNOT CHECK: {r['problem']}"
    rd = r.get("reader") or {}
    ad = r.get("arguments") or {}
    head = "ALERT" if (r["missing"] or rd.get("fault") or ad.get("fault")) else "ok"
    line = (f"{r['at']} {head}: last {r['hours']:g} h the reader read {r['read']} videos, "
            f"{r['with_times']} have their caption times on disk, {len(r['missing'])} do not; "
            f"{r['held']} held back by the gate")
    if r["missing"]:
        line += " | read without times: " + " ".join(r["missing"][:40])
    if rd:
        if rd.get("fault"):
            line += " | READER: " + rd["fault"]
        elif rd.get("alive"):
            line += " | reader running"
        elif rd.get("stopped_on_purpose"):
            line += " | reader stopped on purpose (recovery.disabled)"
        else:
            line += f" | reader not running for {rd.get('down_hours')} h"
    if ad:
        line += (" | ADDRESS IN ARGUMENTS: " + ad["fault"] if ad.get("fault")
                 else " | no database address in any process's arguments")
    return line


def export(export_dir: Path) -> int:
    """Write kept videos in the timed-caption shape; returns how many."""
    base = evidence_files.evidence_dir()
    if base is None:
        return 0
    export_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    for path in sorted((base / "segments").glob("*/*.json.gz")):
        vid = path.name[:-len(".json.gz")]
        if "." in vid:            # a later capture with changed captions
            continue
        target = export_dir / f"{vid}.json"
        if target.exists():
            continue
        try:
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                rec = json.load(fh)
            segs = [{"text": t, "start": s / 1000.0, "duration": d / 1000.0}
                    for s, d, t in rec["segments"]]
            doc = {"video_id": vid, "lang": rec.get("lang"), "segments": segs,
                   "text": " ".join(s["text"] for s in segs),
                   "fetched_at": rec.get("captured_at"),
                   "source": "eidolum video reader (evidence_files)"}
            tmp = target.with_name(target.name + f".tmp{os.getpid()}")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, ensure_ascii=False)
            os.replace(tmp, target)
            n += 1
        except Exception as e:
            print(f"[evidence-hourly] export failed for {vid}: {type(e).__name__}: {e}", flush=True)
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker-log")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--not-before", help='UTC, "YYYY-MM-DD HH:MM:SS": ignore older reads')
    ap.add_argument("--status-file")
    ap.add_argument("--alert-file")
    ap.add_argument("--export-dir")
    ap.add_argument("--ops-dir", help="folder with recovery.disabled and YT_BLOCKED; "
                                      "switches the reader check on")
    ap.add_argument("--down-hours", type=float, default=2.0)
    ap.add_argument("--report-json", help="write the whole result here as JSON")
    ap.add_argument("--address-scan", metavar="FILE",
                    help="count processes with a database address in their arguments, "
                         "now and in the sampler's FILE; switches that check on")
    ap.add_argument("--address-sample", metavar="FILE",
                    help="every-minute mode: one scan, a line in FILE only when one is "
                         "found, nothing else is done")
    a = ap.parse_args(argv)

    if a.address_sample:
        found = address_sample(Path(a.address_sample).expanduser())
        if found["count"]:
            print(f"database address in the arguments of {found['count']} process(es)",
                  flush=True)
        return 0
    if not a.worker_log:
        ap.error("--worker-log is required")

    nb = None
    if a.not_before:
        nb = datetime.strptime(a.not_before, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    r = check(Path(a.worker_log).expanduser(), a.hours, not_before=nb)
    if a.ops_dir:
        r["reader"] = reader_state(Path(a.ops_dir).expanduser(), down_hours=a.down_hours)
    if a.address_scan:
        r["arguments"] = address_state(Path(a.address_scan).expanduser(), a.hours)
    line = status_line(r)
    print(line, flush=True)
    for name in filter(None, [a.status_file]):
        p = Path(name).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(line + "\n", encoding="utf-8")
    bad = (bool(r["missing"]) or bool(r["problem"])
           or bool((r.get("reader") or {}).get("fault"))
           or bool((r.get("arguments") or {}).get("fault")))
    if a.report_json:
        p = Path(a.report_json).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + f".tmp{os.getpid()}")
        tmp.write_text(json.dumps({**r, "missing": r["missing"][:40],
                                   "missing_n": len(r["missing"])}), encoding="utf-8")
        os.replace(tmp, p)
    if a.alert_file:
        p = Path(a.alert_file).expanduser()
        if bad:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    if a.export_dir:
        n = export(Path(a.export_dir).expanduser())
        print(f"[evidence-hourly] exported {n} new caption files", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

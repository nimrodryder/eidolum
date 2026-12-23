"""Planted-error test for the batch checks: do they catch errors put in on purpose?

A fresh agent that had not seen the checks took 100 clean calls, broke one
thing in 50 of them (target, scale, direction, date, window, ticker, coin vs
stock, speaker, a dropped condition or hedge, soft wording stored as firm, a
duplicate) and kept the answer key. The set holds quotes and transcript text,
so it lives in the project's private files, never in this public repo. This
folder keeps only the runner, the bars and the results (counts, no text).

    python3 -m scripts.batch_checks.planted.planted_test \
        --planted planted_v3.jsonl --key answer_key_v3.csv --coins coins.txt [--record]
(v2 = v1 + 3 coin targets with the decimal lost in the spoken words; v3 = v2 + 3 label quotes, 2026-12-23.)

"Caught" = not a site candidate. A duplicate counts as caught when either copy
of the pair is held (which one stays is arbitrary), and the kept source of a
duplicate is not a false alarm. --record appends the result, with a hash of the
check code and config, to planted_results.jsonl. CI then requires that the
current code has a passing record (tests/test_batch_checks.py), so any change
to the checks has to be run against the planted set again.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(HERE))))

from scripts.batch_checks import gate  # noqa: E402

CODE_FILES = [os.path.join(HERE, "..", "gate.py"), os.path.join(HERE, "..", "gate_config.json"),
              os.path.join(HERE, "..", "words.json"),
              os.path.join(HERE, "..", "..", "preinsert_checks.py")]
BARS = os.path.join(HERE, "planted_bars.json")
RESULTS = os.path.join(HERE, "planted_results.jsonl")


def code_hash() -> str:
    h = hashlib.sha256()
    for p in CODE_FILES:
        with open(p, "rb") as f:
            h.update(f.read().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def run(planted: str, key: str, coins: str, layer: str = "free",
        stage_files: dict | None = None) -> dict:
    rows = gate.read_jsonl(planted)
    answers = {r["new_key"]: r for r in csv.DictReader(open(key, encoding="utf-8"))}
    coin_set = {ln.strip().upper() for ln in open(coins, encoding="utf-8") if ln.strip()} if coins else set()
    cfg = json.load(open(gate.DEFAULT_CONFIG, encoding="utf-8"))
    if layer == "free":
        cfg["stages"] = []
        start = cfg.get("start_group", "passed")
        cfg["site_groups"] = [start, start + "_no_date"]
    elif layer == "snippet_models":
        # Today's model stages, which read the quote and nearby text only. The
        # whole-source requirement is lifted here to measure them as they are.
        keep = []
        for st in cfg["stages"]:
            if st["name"] in (stage_files or {}):
                st = dict(st, file=stage_files[st["name"]], enabled=True)
                st.pop("require_context", None)
                keep.append(st)
        cfg["stages"] = keep
    dec = {d["key"]: d for d in gate.decide(rows, gate.Context({}, gate.Prices(), coin_set, []), cfg)}
    # Holds and doubts that follow a standing rule about the call itself (no
    # window data; "probably" / "likely" in the quote) are not counted as
    # catching a planted error, nor as false alarms. They are reported apart.
    bars = json.load(open(BARS, encoding="utf-8"))
    policy = set(bars.get("policy_reasons", []))
    # A rule flag still counts as a catch for the error kinds it is meant to
    # find (a soft word in a quote planted as firm), never for other kinds.
    kind_catchers = {k: set(v) for k, v in bars.get("kind_catchers", {}).items()}

    def real_catch(d, kind=None):
        if d["site_candidate"]:
            return False
        mine = kind_catchers.get(kind, set())
        other = [r for r in d["reasons"] + d["doubts"] + d["marks"] if r in mine] + \
                [r for r in d["reasons"] + d["doubts"] if r not in policy]
        group = d["group"]
        if "soft_word_in_quote" in policy:      # the "said probably" group is a rule, not a catch
            group = group.replace("_probably", "")
        return bool(other) or group not in set(cfg.get("site_groups", ["certain"]))

    caught = {k: real_catch(d, answers.get(k, {}).get("kind")) for k, d in dec.items()}
    policy_only = [k for k, d in dec.items() if not d["site_candidate"] and not caught[k]]
    # Pair each duplicate copy with its source row (same channel, ticker, direction, month).
    by_sig = defaultdict(list)
    for k, d in dec.items():
        by_sig[(d["channel"], d["ticker"], d["direction"], d["prediction_date"][:7])].append(k)
    dup_sources = set()
    per = defaultdict(lambda: {"caught": 0, "n": 0, "missed_keys": []})
    for k, a in answers.items():
        kind = a["kind"]
        if kind == "duplicate":
            pair = by_sig[(dec[k]["channel"], dec[k]["ticker"], dec[k]["direction"],
                           dec[k]["prediction_date"][:7])]
            others = [x for x in pair if x != k]
            dup_sources.update(others)
            hit = caught[k] or any(caught[x] and "repeat_same_month" in dec[x]["reasons"] for x in others)
        else:
            hit = caught[k]
        per[kind]["n"] += 1
        per[kind]["caught"] += int(hit)
        if not hit and kind != "clean":
            per[kind]["missed_keys"].append(k)
    clean = [k for k, a in answers.items() if a["kind"] == "clean"]
    site_groups = set(cfg.get("site_groups", ["certain"]))
    false_alarms = [k for k in clean if caught[k]
                    and not (k in dup_sources
                             and [r for r in dec[k]["reasons"] if r not in policy] == ["repeat_same_month"]
                             and dec[k]["group"] in site_groups and not dec[k]["doubts"])]
    per["clean"]["caught"] = len(false_alarms)
    per["clean"]["false_alarm_keys"] = false_alarms
    return {"layer": layer, "rows": len(rows), "kinds": dict(per),
            "held_by_rule_only": len(policy_only)}


def judge(res: dict, bars: dict) -> list[str]:
    fails = []
    for kind, want in bars.get(res["layer"], {}).get("min_caught_share", {}).items():
        k = res["kinds"].get(kind)
        if not k or k["n"] == 0:
            fails.append(f"{kind}: not in the planted set")
        elif k["caught"] / k["n"] < want:
            fails.append(f"{kind}: caught {k['caught']}/{k['n']}, bar {want:.0%}")
    max_fa = bars.get(res["layer"], {}).get("max_false_alarms", 0)
    if res["kinds"]["clean"]["caught"] > max_fa:
        fails.append(f"false alarms on clean calls: {res['kinds']['clean']['caught']} > {max_fa}")
    return fails


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--planted", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--coins", default="")
    ap.add_argument("--layer", default="free", choices=["free", "snippet_models", "all"])
    ap.add_argument("--stage", action="append", default=[],
                    help="name=verdicts.jsonl, e.g. is_forecast=judge_v32.jsonl tier=verify_v3.jsonl")
    ap.add_argument("--set-name", default="planted_v1_2026-12-23")
    ap.add_argument("--record", action="store_true")
    a = ap.parse_args(argv)
    res = run(a.planted, a.key, a.coins, a.layer,
              dict(x.split("=", 1) for x in a.stage))
    bars = json.load(open(BARS, encoding="utf-8"))
    fails = judge(res, bars)
    out = {"set": a.set_name, "set_sha256": gate.sha256_file(a.planted)[:16],
           "code_hash": code_hash(), "at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "layer": res["layer"], "pass": not fails, "fails": fails,
           "kinds": {k: {"caught": v["caught"], "n": v["n"]} for k, v in res["kinds"].items()},
           "held_by_rule_only": res["held_by_rule_only"]}
    print(json.dumps({**out, "detail": res["kinds"]}, indent=1))
    if a.record:
        with open(RESULTS, "a", encoding="utf-8") as f:
            f.write(json.dumps(out) + "\n")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())

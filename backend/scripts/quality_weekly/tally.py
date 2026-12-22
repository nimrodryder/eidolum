"""Weekly quality check: turn the label file into the numbers for the report.

Input: a CSV with one row per labelled call:
    end,id,group,kind,labeller,note
  end      the sample's end date (YYYY-MM-DD), one value per week
  group    kept | hidden_by_judge   (from ?part=key, filled in AFTER labelling)
  kind     forecast | conditional_forecast | soft | opinion | business |
           other_speaker | wrong_direction | unclear
  labeller who read it, e.g. "claude-opus-5.5" or "nimrod"

"Real" = forecast + conditional_forecast. Soft wording ("I wouldn't be
surprised if...") is NOT real (Nimrod's rulings 2026-06-17 and 2026-12-22).
"unclear" rows are left out of both the top and the bottom of the share.

Output: per week and pooled (last 4 weeks, all weeks) for kept calls, with a
95% Wilson range, plus how many real forecasts the judge hid. Every number
is a count read by the labeller named in the file (manual count, not a filter).

    python tally.py labels.csv            # text
    python tally.py labels.csv --json     # for scripts
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict

REAL = {"forecast", "conditional_forecast"}
KINDS = {"forecast", "conditional_forecast", "soft", "opinion", "business",
         "other_speaker", "wrong_direction", "unclear"}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def share(rows: list[dict]) -> dict:
    rated = [r for r in rows if r["kind"] != "unclear"]
    k, n = sum(r["kind"] in REAL for r in rated), len(rated)
    lo, hi = wilson(k, n)
    kinds = defaultdict(int)
    for r in rows:
        kinds[r["kind"]] += 1
    return {"real": k, "n": n, "unclear": len(rows) - n,
            "pct": round(100 * k / n, 1) if n else None,
            "low": round(100 * lo, 1), "high": round(100 * hi, 1), "kinds": dict(kinds)}


def load(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = [dict(r) for r in csv.DictReader(f)]
    bad = [r for r in rows if r.get("kind") not in KINDS or r.get("group") not in ("kept", "hidden_by_judge")]
    if bad:
        raise SystemExit(f"{len(bad)} rows with an unknown kind or group, first: {bad[0]}")
    seen = set()
    for r in rows:
        key = (r["end"], r["id"], r.get("labeller", ""))
        if key in seen:
            raise SystemExit(f"duplicate label: {key}")
        seen.add(key)
    return rows


def report(rows: list[dict], labeller_prefix: str = "claude") -> dict:
    rows = [r for r in rows if r.get("labeller", "").startswith(labeller_prefix)]
    weeks = sorted({r["end"] for r in rows})
    kept = [r for r in rows if r["group"] == "kept"]
    hidden = [r for r in rows if r["group"] == "hidden_by_judge"]
    out = {"weeks": [], "labeller": labeller_prefix}
    for w in weeks:
        out["weeks"].append({"end": w,
                             "kept": share([r for r in kept if r["end"] == w]),
                             "hidden_by_judge": share([r for r in hidden if r["end"] == w])})
    last4 = set(weeks[-4:])
    out["kept_last_4_weeks"] = share([r for r in kept if r["end"] in last4])
    out["kept_all_weeks"] = share(kept)
    out["hidden_all_weeks"] = share(hidden)
    return out


def agreement(rows: list[dict]) -> dict | None:
    """Where Nimrod labelled the same call as Claude: how often real/not-real agree."""
    by = defaultdict(dict)
    for r in rows:
        who = "nimrod" if r.get("labeller", "").startswith("nimrod") else "claude"
        by[(r["end"], r["id"])][who] = r["kind"]
    pairs = [v for v in by.values() if "nimrod" in v and "claude" in v]
    if not pairs:
        return None
    same = sum((p["nimrod"] in REAL) == (p["claude"] in REAL) for p in pairs)
    return {"pairs": len(pairs), "agree": same}


def text(rep: dict, agr: dict | None) -> str:
    def line(s):
        if not s["n"]:
            return "no rated calls"
        return f'{s["real"]} of {s["n"]} real ({s["pct"]}%, range {s["low"]}-{s["high"]}%)'
    lines = []
    for w in rep["weeks"]:
        lines.append(f'week ending {w["end"]}: kept {line(w["kept"])}; hidden by judge {line(w["hidden_by_judge"])}')
    lines.append(f'last 4 weeks, kept: {line(rep["kept_last_4_weeks"])}')
    lines.append(f'all weeks, kept: {line(rep["kept_all_weeks"])}')
    lines.append(f'all weeks, hidden by judge: {line(rep["hidden_all_weeks"])}')
    if agr:
        lines.append(f'Nimrod vs Claude on the same calls: agree on {agr["agree"]} of {agr["pairs"]}')
    lines.append("(manual count: read one by one by " + rep["labeller"] + ", not a filter count)")
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    all_rows = load(sys.argv[1])
    rep, agr = report(all_rows), agreement(all_rows)
    print(json.dumps({"report": rep, "agreement": agr}, indent=1) if "--json" in sys.argv else text(rep, agr))

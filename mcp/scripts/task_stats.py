"""Part E: compare variants on the same questions (red team CR5).

    python scripts/task_stats.py results.json [more.json ...]

Reads task_check.py results (the .json, or the .jsonl written row by row)
and prints, per model:

- n per variant: questions, runs, and how many runs ended other than with
  an answer (max_turns, refusal) or were run twice (re-runs), counted from
  the files, never from memory;
- share right per variant and group, per run and per question (a question
  counts as right when it was right in most of its repeats);
- every pair of variants: an exact McNemar test on the per-question results
  (paired: the same questions), with Holm-corrected p-values for the number
  of pairs compared;
- the gap this sample can detect: the smallest difference in share right
  that the McNemar test finds 80% of the time at the corrected level, by
  simulation from the observed share of questions where two variants differ.

Nothing here calls a model or costs money. The method is fixed before any
run (REPORT.md, "Part E method"); this file only applies it.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import pathlib
import random
from collections import defaultdict
from typing import Any


def load(paths: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for p in paths:
        text = pathlib.Path(p).read_text()
        if p.endswith(".jsonl"):
            rows.extend(json.loads(line) for line in text.splitlines() if line.strip())
        else:
            rows.extend(json.loads(text).get("rows", []))
    return rows


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from the discordant counts."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def holm(pvals: dict[str, float]) -> dict[str, float]:
    order = sorted(pvals, key=pvals.get)
    m = len(order)
    out: dict[str, float] = {}
    running = 0.0
    for i, k in enumerate(order):
        running = max(running, min(1.0, (m - i) * pvals[k]))
        out[k] = running
    return out


def detectable_gap(n: int, discordant_share: float, alpha: float, power: float = 0.8,
                   sims: int = 2000, seed: int = 7) -> float | None:
    """Smallest gap in share right (0-1) found with the given power."""
    rng = random.Random(seed)
    d = max(discordant_share, 0.02)
    for gap_pts in range(1, 101):
        gap = gap_pts / 100
        if gap > d:
            return None
        # Of the discordant questions, the better variant wins (d + gap) / 2d.
        p_win = (d + gap) / (2 * d)
        hits = 0
        for _ in range(sims):
            disc = sum(rng.random() < d for _ in range(n))
            b = sum(rng.random() < p_win for _ in range(disc))
            if mcnemar_exact(b, disc - b) < alpha:
                hits += 1
        if hits / sims >= power:
            return gap
    return None


def per_question(rows: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, bool]]:
    """(model, variant) -> question id -> right in most of its repeats."""
    runs: dict[tuple[str, str, str], list[bool]] = defaultdict(list)
    for r in rows:
        runs[(r["model"], r.get("variant", "full"), r["id"])].append(bool(r["right"]))
    out: dict[tuple[str, str], dict[str, bool]] = defaultdict(dict)
    for (model, variant, qid), rs in runs.items():
        out[(model, variant)][qid] = sum(rs) * 2 > len(rs)
    return out


def report(rows: list[dict[str, Any]]) -> str:
    lines = []
    seen: dict[tuple, int] = defaultdict(int)
    for r in rows:
        seen[(r["model"], r.get("variant", "full"), r["id"], r.get("repeat", 1))] += 1
    pq = per_question(rows)
    for model in sorted({r["model"] for r in rows}):
        variants = sorted({v for m, v in pq if m == model})
        lines.append(f"## {model}")
        lines.append("| variant | questions | runs | right (runs) | right (questions, most repeats) "
                     "| ended without answer | re-runs |")
        lines.append("|---|---|---|---|---|---|---|")
        for v in variants:
            rs = [r for r in rows if r["model"] == model and r.get("variant", "full") == v]
            q = pq[(model, v)]
            no_answer = sum(1 for r in rs if r.get("ended") not in ("end_turn", "stop_sequence"))
            reruns = sum(n - 1 for k, n in seen.items() if k[0] == model and k[1] == v and n > 1)
            lines.append(
                f"| {v} | {len(q)} | {len(rs)} | {sum(r['right'] for r in rs)}/{len(rs)} "
                f"({100 * sum(r['right'] for r in rs) / len(rs):.1f}%) | {sum(q.values())}/{len(q)} "
                f"({100 * sum(q.values()) / len(q):.1f}%) | {no_answer} | {reruns} |")
        groups = sorted({r["group"] for r in rows if r["model"] == model})
        lines.append("")
        lines.append("| variant | " + " | ".join(groups) + " |")
        lines.append("|---|" + "---|" * len(groups))
        for v in variants:
            cells = []
            for g in groups:
                rs = [r for r in rows if r["model"] == model and r.get("variant", "full") == v and r["group"] == g]
                cells.append(f"{sum(r['right'] for r in rs)}/{len(rs)}" if rs else "-")
            lines.append(f"| {v} | " + " | ".join(cells) + " |")
        pairs = list(itertools.combinations(variants, 2))
        if pairs:
            raw: dict[str, float] = {}
            info: dict[str, tuple[int, int, int]] = {}
            for a, b in pairs:
                qa, qb = pq[(model, a)], pq[(model, b)]
                common = sorted(set(qa) & set(qb))
                only_a = sum(1 for q in common if qa[q] and not qb[q])
                only_b = sum(1 for q in common if qb[q] and not qa[q])
                key = f"{a} vs {b}"
                raw[key] = mcnemar_exact(only_a, only_b)
                info[key] = (len(common), only_a, only_b)
            corrected = holm(raw)
            alpha = 0.05 / len(pairs)
            lines.append("")
            lines.append(f"Paired, exact McNemar per question; Holm-corrected for {len(pairs)} comparisons.")
            lines.append("| pair | questions | right only in first | right only in second | p | p (Holm) "
                         "| gap detectable 80% of the time |")
            lines.append("|---|---|---|---|---|---|---|")
            for key in raw:
                n, oa, ob = info[key]
                gap = detectable_gap(n, (oa + ob) / n if n else 0, alpha)
                lines.append(f"| {key} | {n} | {oa} | {ob} | {raw[key]:.3f} | {corrected[key]:.3f} | "
                             + (f"{100 * gap:.0f} points" if gap else "none at this n") + " |")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    args = ap.parse_args()
    print(report(load(args.files)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

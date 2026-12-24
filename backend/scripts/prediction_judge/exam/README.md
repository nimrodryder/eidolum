# Fixed exam for the forecast filters

Every change to what decides "is this a forecast" has to take the same exam
before it is used: a judge guideline, the reader prompt, the model behind
either, or the number of filter stages. The exam is a frozen set of
hand-labelled statements, a frozen copy of the text the filter sees, and a pass
rule written before any run.

Why: on 22 Dec 2026 we found that only about 30% of stored YouTube calls in a
hand-read sample were real forecasts. The filters were tuned the same day on
689 hand-labelled calls. Without a fixed exam, the next prompt edit or model
switch can quietly undo that, and nobody would know until the next audit.

Nothing here writes to the database. `snapshot` and `draw` use a read-only
session; every other command works from files.

## What is in the exam

`exam_set.csv`: one row per labelled statement. Ids and labels only; no quote
text, because this repo is public and the words belong to the speakers.

| column | meaning |
|---|---|
| exam_id | prediction id, or 900000001+ for a held call that has no prediction id |
| ref | prediction id, or the held-call key `video#rREV#idx` |
| section | `tune`, `holdout` or `sealed` (below) |
| origin | where the row came from: `labels_689:proven3`, `labels_689:sample160`, `held_sample150`, `old_random`, `x_random`, `held_random` |
| label | P forecast, C conditional forecast, S soft-worded call (not a forecast), O opinion, B business / not the share price, R someone else's call, W real call stored with the opposite direction |
| labeller | who labelled it; the session that tuned a filter is named as such |
| label_rev | commit or date of the label |

Real forecasts are P and C. S, O, B and R must be dropped. W must be dropped or
flipped to the right direction.

### Sections: what each one can and cannot tell you

- **tune** (even ids of the 689): the v3, v3.1 and v3.2 guidelines were written
  while reading these rows. Scores here are always too kind. Reported, never a
  gate. Row-level misses may be listed (`misses --section tune`).
- **holdout** (odd ids of the 689): each variant was run here once and v3 was
  chosen on it, so it is no longer untouched. It is a gate, with that caveat.
- **sealed**: rows no filter was tuned or chosen on, labelled blind by a
  session that did not build the filters. Only totals are ever printed; `misses`
  refuses this section. If anyone tuning a filter reads a sealed row, that row
  moves to holdout and a fresh row is drawn in its place.

The gate uses holdout and sealed together. Results are also shown per section
and per origin, so a filter that only works on one channel group is visible.

Known gaps in the labels (22 Dec 2026):
- The 689 were labelled by the same session that tuned the filters. A second
  set is needed: 20 rows labelled by Nimrod (blind sheet, below) and the sealed
  rows labelled by a different session. Agreement between the sets is reported.
- In the 689, explicit conditional calls were labelled O, while the filters
  count them as conditional forecasts. A filter that keeps conditionals loses
  points on those rows. Sealed rows use C.
- All 689 are YouTube calls. X rows come only from the sealed draw.
- `held_sample150` (tune since 2026-12-22 21:48 UTC, when it was used to tune the verify_v1 pass): 150 held calls that judge v3 had already kept,
  drawn blind (seed 20261222) and labelled before any second-filter test, by
  the session that tuned the filters. Only v3-kept calls, so it says nothing
  about what v3 drops; it measures second stages.

### Labels changed after seeing a filter

`relabelled_after_filter.csv` lists the rows whose label changed after the
labeller saw a filter's verdict on that row, with the filter and the commit.
On 2026-12-22 that was 21 rows of labels_689: 14 P -> S after the judge v3.2
soft-wording rejects (dd3cf21), 4 O -> C after the v3.2 run (afd5583) and
3 O -> P after verify_v1 kept them (3923619). Each re-read may well be right,
but such a label leans toward the filter that prompted it. So `score` also
reports `gate_without_relabelled`, the gate rows without these. Add a row here
whenever a label changes because of a verdict. The sealed labels were written
before any verdict on them was opened.

### Frozen text

`snapshot` copies, for each exam row, exactly what the filter is shown: ticker,
stored direction, quote and surrounding text (from the predictions row, or for a
held call the transcript window `judge_held_calls` uses). It writes the copy to
a private folder on the PC (`~/eidolum-ops/filter-exam/snapshot/`), never to the
repo. The repo keeps one hash per row in `snapshot_manifest.json`; `run` refuses
a snapshot whose rows changed, so a later edit to a predictions row cannot
change the exam.

With `--transcripts` it also freezes the stored transcripts of the exam's
videos, for the reader exam.

## Running it

From `backend/` on the PC (it calls `claude -p` on the Max login, like the
judge, and reads the DB only for `snapshot` and `draw`):

```
X=scripts/prediction_judge/exam
SNAP=~/eidolum-ops/filter-exam/snapshot
# a filter (judge guideline + model, one or more stages)
python3 -m scripts.prediction_judge.exam.exam run $SNAP $X/pipelines/held_v3_haiku_then_v3_2_sonnet.json ~/eidolum-ops/filter-exam/runs/NEW
python3 -m scripts.prediction_judge.exam.exam score ~/eidolum-ops/filter-exam/runs/NEW \
    --baseline ~/eidolum-ops/filter-exam/runs/APPROVED --baseline-name APPROVED --record
# the reader prompt (prompt and model from the same env vars as production)
STORED_READER_PROMPT=labelled STORED_READER_MODEL=haiku \
python3 -m scripts.prediction_judge.exam.exam reader $SNAP ~/eidolum-ops/filter-exam/runs/READER_NEW \
    --same-as ~/eidolum-ops/filter-exam/runs/READER_APPROVED
python3 -m scripts.prediction_judge.exam.exam score ~/eidolum-ops/filter-exam/runs/READER_NEW \
    --baseline ~/eidolum-ops/filter-exam/runs/READER_APPROVED --record
```

A reader run reads a sample of videos and is scored only on their rows. The
sample is drawn over labelled rows, so after a label change the same seed picks
other videos: use `--same-as` to read exactly the rows of the run you compare
with. `score --baseline` refuses two runs that cover different rows.

A pipeline file (`pipelines/*.json`) lists the stages. A later stage only sees
what the earlier stages kept in the stored direction, as in production. `call`
picks the same `claude -p` call the filter uses in production: `judge`
(judge.py, run_variant) or `held` (judge_held_calls, lean).

Cost, from runs on 22 Dec 2026 (API-equivalent, tool-run in other threads):
Haiku about $0.001 per row, Sonnet about $0.014 per row, so roughly $1 for a
Haiku stage and $10 for a Sonnet stage over about 700 rows. The reader costs
about $0.01 (Haiku) to $0.07 (Sonnet) per video. On the Max plan this is plan
usage, not money.

## The pass rule (written before any run)

In `bars.json`. A new filter passes when:

1. every gate row got a verdict (`max_missing` 0);
2. it is not under a floor, when Nimrod has set one (`floor_*`, null until he
   does; the first measured run of the approved filter will be offered to him
   as the floor);
3. row by row against the approved filter on the same gate rows, it loses at
   most max(2, 3% of the real forecasts) more real forecasts than it wins back,
   and lets in at most max(2, 3% of the non-forecasts) more non-forecasts than
   it stops.

The report also gives both shares with 95% ranges (of what it keeps, how much
is real; of what is real, how much it keeps), an exact McNemar p for each
paired comparison, cost, and the env model names. With about 100 real forecasts
in the gate rows, gaps under about 10 points cannot be told from noise, so
"passed" means "not measurably worse", not "as good as".

Status (2026-12-23): this rule is in use but Nimrod has not approved it, and he
can change it at any time (for example to weigh one lost real forecast against
two wrong rows let in). Under it the held-call filter (judge v3 then v3.2) does
not pass against the live judge v2: it loses 6 more real forecasts net than
it wins back, while 5 are allowed, though it lets in 22 fewer wrong rows. The
fix for that is planned on the tune rows only (see "Recall plan").

### Run-to-run noise (to do before any bar is approved)

The same prompt and model do not give the same answers on every run. The
reader thread ran labelled rev 4 twice on the same 40 videos and the counts
moved by about 3 non-forecasts let in and 1 real forecast kept (tool-run,
2026-12-23 05:29 UTC). That is as large as the paired allowance above. So,
before Nimrod approves a bar: run the approved filter and the approved reader
twice each on the same rows (`reader --same-as`), score the second run with
`--baseline` the first, and write the spread per measure into the results log.
Set the paired allowance wider than that spread, or score each candidate as the
mean of two runs. Until then, a "pass" or "fail" within that spread is not a
finding. The two runs use plan time, so they wait until the weekly plan has
room.

### Recall plan (tune rows only)

1. List the real forecasts that v3 + v3.2 dropped in the tune section
   (`exam.py misses RUN SNAP --section tune`; no model calls).
2. Group them by drop reason, and change the guideline for the biggest groups
   only, without looking at holdout or sealed rows.
3. Re-run the changed stage over the whole exam once, when the weekly plan has
   room, and score it against both the live judge and v3 + v3.2.

Report numbers through the `eval-results-check` skill. A filter count is
"passed the filter", never "forecasts".

## The guard in CI

`backend/tests/test_filter_exam.py::test_every_filter_in_use_has_an_exam_record`
hashes every guarded filter text (`exam.py fingerprint`): the live judge
guideline, judge v3 and v3.2, and the reader prompt as built by
`read_stored_transcripts.build_prompt` (labelled and live). If any of them
changes, CI fails until `results_log.jsonl` has a `pass` record for the new
hash, written by `exam.py score --record`.

The filters already in use when the exam was built are listed as
`grandfathered`. That is not a pass; each one's first exam run replaces it.

What the guard cannot see: a model chosen by an env var on the PC
(`PREDICTION_JUDGE_MODEL`, `HELD_JUDGE_MODEL`, `STORED_READER_MODEL`). Rule:
before switching a model there, run the exam with that model and record it.
`run` stores the env model names in each run's `meta.json`.

## Keeping it honest over time

- Labels change only with a written reason in the commit message, and every
  change bumps `label_rev` on the changed rows.
- Sealed rows that someone reads while tuning move to holdout; refill sealed
  with `draw` (new seed, rows not already in the exam).
- When a filter's job changes (a new kind of statement, a new source), add rows
  for it before changing the filter.
- Every run's folder keeps `meta.json`, the per-stage verdicts, `usage.jsonl`
  and `report.json`, so any recorded result can be re-scored.

## Reader misses as exam rows (2026-12-23)

Passages that a blind hand read found and the reader missed can join the reader
exam as tune rows: origin `reader_miss`, ref `manual:VIDEO#N`, labelled by the
hand reader. Their text goes into the snapshot with
`exam.py add-manual SNAP rows.jsonl --transcripts T.jsonl` (kept in
SNAP/manual_rows.jsonl, outside the repo), then the new manifest is copied here.
A range call over days has no up/down direction: store `stored_direction` null,
and any reader item on that ticker in that video counts as found.
First two: 910000001 (AVGO two-day range, P) and 910000002 (AVGO remark on a
gap, labelled S: a second blind reader and a tie-break read both said soft
wording, "going to be tough"; the first read had C). The tie-break came after
the reader output had been opened.

Origin `hand_read_video` (2026-12-23): every price forecast (P/C) that the two-pass
blind hand read of whole videos found in the miss checks, whether the reader found
it or not, so a new reader prompt is scored on both. The same add-manual route applies.

## Whole hand-read videos, item by item (2026-12-23)

`hand_videos.py` freezes the videos that were read by hand from start to end (the two
miss checks: 55 videos) with their full hand lists, into SNAP/hand_videos/ on the PC.
The repo keeps only `hand_read_videos.csv` (video id, group, hash of the text, hash of
the hand list). `exam.py reader SNAP RUN --hand-videos` reads exactly those videos and
writes `hand_report.json`: a hand-found price forecast (manual row) counts as found only
when an insert candidate on the same ticker quotes text within 300 characters of it, and
every other candidate is counted as an extra, sorted by what the hand list has at that
spot. Ticker matching (the rest of the reader exam) cannot see a missed second call on
the same ticker, which is how many misses look.

A prompt test can add rules without touching the reader: `EXAM_READER_EXTRA_RULES=FILE`
puts the file's text in front of the videos and the run's meta records its sha256.
Candidate rule files live in `reader_variants/`. The live reader never reads that variable.

## Labels changed by the owner's rules of 2026-12-23

`relabelled_by_rule.csv` lists rows whose label changed because a rule changed,
not because a filter prompted a re-read: "probably"/"likely" are soft (S), a
call needs a number or a time (else O), and a fair value against today's price
is its own label FV (not real). Only the 77 non-sealed P/C rows flagged by a
word/number scan were read. A row is changed only where a blind re-read and a
separate rule-only check both applied one of these rules (29 rows). Rows where
the reads differ, or a change rests on a point the owner has not settled yet
(what counts as a condition, a target, a period), keep their label. Sealed rows
are re-read once, later, when those points are settled.

## Relabel on the owner's definition v1.16 (2026-12-23)

All 1,112 rows were labelled again, and 250 X rows were added (origin x_sample250_old/new/hid, ids
920000001 up, section holdout; the X sample of the "which X posts are real forecasts" check).
Guide: label_guide_v3.md (definition v1.16 plus the owner's rulings C23-C25, word list v15).
Two blind Opus passes that saw neither old labels nor filter output, a third read on the 103
disagreements, and a targeted re-read for C23-C25. YouTube rows were read on 1,200 characters of
real transcript on each side of the quote plus the video opening (the snapshot "context" of most
YouTube rows is a stored summary, not speech); 73 rows had no transcript (no_transcript=yes).
New columns: old_label (the label before this relabel), rests_on_proposed, unsure, no_transcript.
Groups: P dated firm call, ND no date, C conditional, SP said probably, S soft, SM sometime,
LIM floor/ceiling, CMP comparison, SCN scenarios, FV fair value, HU held undecided, O, B, R.
Labels are by Claude, not by the owner; the passes agreed on 92.4%. P is rare (9 holdout, 10
sealed), so a bar on P alone is noise: score P + ND + C together, with the group matrix beside it.
Before a filter is examined on these labels it must get the same speech the readers saw.
Speech text (pinned in exam.py SPEECH_PINS): `exam.py run SNAP PIPELINE OUT --speech` reads
SNAP/speech_v3.jsonl (1,362 blocks, the exact text the readers got, quoted place in [[ ]]) and
SNAP/x_sample250_rows.jsonl (the 250 new X rows), refuses either file if its sha256 differs,
sends each block whole (no 1,200-character cut; the longest is about 6,100) and puts the
readers' note above the candidates: the text is only part of the video, a time, "if" or speaker
not in it counts as not said, and the speech wins over a tidied quote.

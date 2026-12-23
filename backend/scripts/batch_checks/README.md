# Fixed checks for every new batch of calls

One command runs the same checks on every batch: daily new videos, X posts, or a
big re-read. Files in, files out. It never writes to the database or the site,
and a held call is kept with its reasons, never deleted.

## Rules every stage and every hand read follows

- A call is judged with the **whole video** (X: the whole post and its thread).
  The frame can be said far from the quote ("10 stocks that will win next year"
  at the start, "Apple will grow" at the end). A verdict made on a snippet is
  held. The words that gave the date or the frame, and where they were said, are
  kept on the call.
- **Any doubt keeps it out.** A call with a doubt mark keeps its group but is not
  a site candidate.
- Counts made by a filter are "passed the filter"; only a hand-read sample says
  how many are real forecasts, and it names who read.

## What runs

Per call, free (no model):

| check | default |
|---|---|
| quote found word for word in the source text | hold |
| call date is the source's publish date | hold |
| coin priced as the stock with the same ticker | hold |
| target scale (lost decimal point, index level as ETF) | hold |
| target within 3% of the price, or already passed | hold |
| close price exists on the date | hold |
| target on the other side of the price | mark |
| window not said by the speaker / at the 2,000-day cap | mark / doubt |

Per call, model stages (read from verdict files; each can be switched on or off
in `gate_config.json`): is it a forecast, which group (only `certain` is a site
candidate), full-context field check, rescue of the review group (own group,
never merged), and a second model from another company that must agree.

Across the batch: one call per person, stock, direction and month (the repeat is
held and linked to the one that stays, with a mark when the target changed);
already on the site; share of the biggest channel; a jump in the pass rate
against earlier batches (stops the run).

## Sample rounds: zero errors

1. `run` draws a blind sample of 100 site candidates and 30 held calls (seed
   recorded, at most 10% from one channel) and writes an empty label sheet.
2. A reader fills `kind_ok`, `fields_ok`, `error_kind`, `frame_words`,
   `frame_pos`, reading each call against the whole video.
3. `score` records the round. Any error: name its kind.
4. `sweep` records what was searched for across the **whole** batch for each
   kind, how many were found and fixed.
5. `resample` draws a fresh sample of rows not read before. It refuses while any
   error kind is unswept.
6. The batch passes only on a round of 100 with no error, after every earlier
   kind was swept. That is reported as "no error found in 100 (up to about 3.6%
   possible)", never as 100%.

## Commands

```
python3 -m scripts.batch_checks.prepare from-typed --typed T.csv --details D.csv --out IN
DATABASE_URL=... python3 -m scripts.batch_checks.prepare db-context --calls IN/calls.jsonl --out IN
python3 -m scripts.batch_checks.gate run --calls IN/calls.jsonl --sources IN/sources.csv \
    --prices IN/prices.csv --coins IN/coins.txt --on-site IN/on_site.csv \
    --stage-dir IN --history batches.jsonl --out OUT
python3 -m scripts.batch_checks.gate score --out OUT
python3 -m scripts.batch_checks.gate sweep --out OUT --kind date_default \
    --searched "window equal to the reader default" --found 41 --fixed 41
python3 -m scripts.batch_checks.gate resample --out OUT --decisions OUT2/decisions.jsonl
```

`db-context` opens a read-only session. `run` exits 2 when a batch check stops
the run.

Outputs in `OUT`: `decisions.jsonl`, `held.csv`, `manifest.json`,
`sample_kept.csv`, `sample_held.csv`, `sample_labels.csv`, `report.md`, and,
after scoring, `rounds.jsonl` and `sweeps.jsonl`.

The bars and the block-or-mark choices in `gate_config.json` are proposals
until the owner approves them.

## Planted-error test (permanent)

`planted/planted_test.py` runs the checks on a private set of 100 calls in which
a fresh agent, that had not seen this code, planted 50 errors and kept the key.
The set holds quotes, so it stays in the project's private files; this repo keeps
only the runner, `planted_bars.json` and `planted_results.jsonl` (counts only).
A CI test fails unless the current `gate.py`, `gate_config.json` and
`preinsert_checks.py` have a passing record, so every change to the checks has
to be run against the planted set again (`--record`).

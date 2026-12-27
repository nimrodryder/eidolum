# Weekly quality check

Once a week, a reader labels a fixed random sample of the calls added that
week and reports how many are real forecasts. Started 2026-12-22, after a hand
read found only ~30% of stored YouTube calls were real forecasts.

## The sample (server, read only)

`GET /api/quality/weekly-sample?end=YYYY-MM-DD&part=items|key|all`
(also through the public edge proxy: `https://www.eidolum.com/api/edge/quality/weekly-sample`,
so it works from the cloud with the PC off).

- Window: the 7 days before `end` (UTC). Default `end` = the most recent Sunday.
- Frame: calls created in the window from YouTube, X, Reddit, StockTwits,
  newsletters and Bluesky. Wall St analyst ratings are left out.
- 30 calls a regular user can see ("kept"), at most 3 per forecaster, and
  10 calls the prediction judge hid ("hidden_by_judge"), at most 2 per forecaster.
- Seeded by `end`: the same date always draws the same calls.
- `part=items` has no verdict. Label those first, then read `part=key`.
- Each YouTube item carries ~600 characters of the stored transcript on each
  side of the quote, and whether the quote was found in the transcript.

Code: `services/quality_sample.py`, `routers/quality_sample.py`, tests in
`tests/test_quality_sample.py`.

## Labelling

One kind per call (same kinds as the `eidolum-forecast-quality-check` skill):
`forecast`, `conditional_forecast`, `soft`, `opinion`, `business`,
`other_speaker`, `wrong_direction`, `unclear`.

Real = `forecast` + `conditional_forecast`. `soft` ("I wouldn't be surprised
if...") is not real (Nimrod's rulings, 2026-06-17 and 2026-12-22).

Labels go to a CSV: `end,id,group,kind,labeller,note`. The project keeps it in
the project files folder `weekly-quality/labels.csv`.

## Numbers

`python tally.py labels.csv` gives, for kept calls, the week's share and the
pooled share over the last 4 weeks and over all weeks, each with a 95% range,
plus the share of real forecasts among the calls the judge hid. 30 calls a
week is a small sample (about +-17 points), so read the pooled line first.

Every number is a manual count by the named labeller, not a filter count.
Once a month Nimrod labels 10 of the week's calls himself; `tally.py` reports
how often his labels and Claude's agree.

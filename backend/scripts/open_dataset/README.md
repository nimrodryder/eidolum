# Open dataset export

Builds the public "Eidolum stock-call scores" files: per-forecaster summary
scores only. What may be published and why: `docs/open-dataset/PROVENANCE.md`.

- `build.py`: the aggregation and the column allowlist / guard (no DB).
- `export.py`: reads prod read-only, writes the CSVs, `VERSION.json`,
  `SHA256SUMS`, the dataset card `README.md` (from `CARD_TEMPLATE.md`) and a
  `CORRECTIONS.md` stub.
- Tests: `backend/tests/test_open_dataset.py` (Postgres part runs when
  `TEST_PG_URL` is set).

## Run (WSL on the PC, where `railway` is logged in)

```bash
git clone --depth 1 -b open-dataset https://github.com/nimrodryder/eidolum /tmp/eidolum-od
cd /tmp/eidolum-od/backend
uv venv -p 3.11 .venv && uv pip install --python .venv/bin/python sqlalchemy psycopg2-binary
railway run -s Postgres bash -c \
  'EXPORT_DB_URL="$DATABASE_PUBLIC_URL" .venv/bin/python -m scripts.open_dataset.export \
     --out "$HOME/open-dataset-out/v2026.12.15" --sources wallst'
```

The URL is expanded inside `railway run` and never printed. The session is
`READ ONLY`. `--sources wallst,youtube,x` adds the other sources (see the
provenance file before publishing them).

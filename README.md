# Eidolum

[![Tests](https://github.com/nimrodryder/eidolum/actions/workflows/tests.yml/badge.svg)](https://github.com/nimrodryder/eidolum/actions/workflows/tests.yml) ![Python](https://img.shields.io/badge/Python-3.11-3776AB) ![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688) ![React](https://img.shields.io/badge/React-frontend-61DAFB) ![PostgreSQL](https://img.shields.io/badge/PostgreSQL-database-4169E1)

Who should you actually listen to?

Markets are full of confident stock calls, from Wall Street analysts to finance YouTubers and X accounts, but almost nobody keeps score. Eidolum collects those calls, checks each one against what the stock really did when its time is up, and ranks everyone by the same rules: a YouTuber and a bank analyst sit on the same list.

![Eidolum home page](docs/img/site-home-2026-12.png)

![Top experts on the home page: how much the stocks they said would rise went up 3 months later, next to the S&P 500 over the same days](docs/img/site-top-experts-2026-12.png)

## Live site

https://www.eidolum.com

575,000+ calls tracked, 475,000+ of them checked, from 5,700+ analysts, YouTube channels and X accounts (December 2026; the live counts are on the site).

## Use it from an AI assistant

Eidolum also runs as an [MCP server](mcp/) with 14 read-only tools, so Claude, Cursor or any MCP client can ask "is this person usually right?" and get the checked record with links back to the evidence. Hosted connector, no account or key: `https://eidolum-mcp.vercel.app/mcp`. Setup for each app and what every tool returns: [mcp/README.md](mcp/README.md).

## Where the calls come from

- Wall Street: analyst rating changes and price targets from market-data feeds.
- YouTube: an LLM reads video transcripts and pulls out clear stock calls with the speaker's own words; each call links back to the video. The call's date is the day the video was published.
- X: posts from tracked accounts, read the same way, linked to the post.
- Prices: daily closing prices from market-data APIs, stored locally so every check can be re-run.

## How a call is checked

When a call's time window ends, Eidolum compares it with the real closing price and marks it right, close or wrong: right (reached the target, or came within a tolerance of it; a call with no target only has to move the right way; 1 point), close (right direction but short of the target, half a point), wrong (the other way, or barely moved; 0). A hold call is right if the stock stayed within 5%. Longer calls get more room: the tolerance grows from 2% for a 1-day call to 10% for a 1-year call, across 7 windows (1 day, 1 week, 2 weeks, 1 month, 3 months, 6 months, 1 year).

Right % = (right calls + half of the close calls) / all checked calls.

Experts are ranked by a second, plainer yardstick: for every call that a stock would rise, how much that stock actually went up in the 3 months after the call, next to the S&P 500 over the same days. Longer records come first when two leads are similar, so one lucky call cannot top the list. The full list starts at 10 such calls; the home page's top list needs 30.

## The seven rules for a real call

Every call must pass 7 rules before it counts. Vague talk, general comments about the economy and questions are thrown out when calls come in.

1. A specific stock, coin or fund (a real symbol, not "tech stocks").
2. A clear direction: a rating, a price target, or plain up or down words.
3. One thing with a market price, not a basket or "the market".
4. A source you can check: the video, the post, or an archived copy of the article.
5. A fixed time window, from 1 day to 1 year.
6. A machine-readable date: the publish date of the video or post, the report date for analysts. Nobody types a date by hand.
7. A locked record: once saved, a call is sealed (below), and every later fix is listed in public.

## Locked record

Since 9 December 2026 every call is turned into a fingerprint and sealed in groups; each seal is stamped with [OpenTimestamps](https://opentimestamps.org) in the Bitcoin blockchain, so a sealed call cannot be changed or back-dated without it showing, including by Eidolum. A daily job compares every sealed call with what the site shows, and fixes made after sealing (merged duplicate profiles, misread symbols, corrected video dates) are listed with counts on [eidolum.com/record](https://www.eidolum.com/record). Anyone can check one call at `https://api.eidolum.com/api/record/check/<id>`. The seal does not prove when calls saved before 9 December were first stored; for those, each call links to its original source.

## What is on the site

- Experts: the ranked list, filterable by source (Wall St, YouTube, X), industry, number of checked calls and call length.
- Expert pages: every call with its result and a link to its source, and the industries where the person does best.
- Stocks: who said what about a stock, and who was usually right on it.
- Consensus and Top Calls: how the calls on each stock split, and what the people with the strongest records are calling now.
- A weekly email.

## Related public work

- [llm-classifier-eval](https://github.com/nimrodryder/llm-classifier-eval): how often the LLM that decides "is this a real call?" is right, on 200 hand-labelled examples with a held-out test split.
- [eidolum-sql-analysis](https://github.com/nimrodryder/eidolum-sql-analysis) and [stock-prediction-accuracy-powerbi](https://github.com/nimrodryder/stock-prediction-accuracy-powerbi): SQL and Power BI on a 25,000-call sample.
- [n8n-eod-prices-etl](https://github.com/nimrodryder/n8n-eod-prices-etl): the nightly price job rebuilt in n8n and checked row by row against the Python version.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        A["Market-data feeds<br/>(analyst ratings, price targets)"]
        B["YouTube transcripts and X posts<br/>(LLM extraction)"]
        C["RSS and news feeds"]
    end
    subgraph Worker["Background worker (APScheduler, 40+ scheduled jobs)"]
        D["Scrapers and ingestion"]
        E["Validation<br/>(seven rules + LLM check)"]
        F["Evaluator<br/>(price lookup at window expiry)"]
    end
    G[("PostgreSQL<br/>sealed call records")]
    H["FastAPI backend"]
    I["React frontend"]
    A --> D
    B --> D
    C --> D
    D --> E --> G
    G --> F
    F -->|"right / close / wrong"| G
    G --> H --> I
    H --> J["MCP server<br/>(AI assistants)"]
    G --> K["Seals every few hours<br/>(OpenTimestamps)"]
```

The API server and the worker run as separate services, so deploying the API never restarts the scheduled jobs.

## Tech stack

Frontend: React plus Vite.

Backend: Python 3.11, FastAPI, SQLAlchemy.

Database: PostgreSQL.

Backend hosting: Railway (API and worker as separate services).

Frontend hosting: Vercel.

## Running locally

Backend (needs Python 3.11 and a PostgreSQL database):

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # set DATABASE_URL and the API keys you need
python setup_db.py          # create tables
uvicorn main:app --reload   # API on http://localhost:8000
python worker.py            # scheduled jobs, in a second terminal
```

Frontend:

```bash
cd frontend
npm install
VITE_API_BASE=http://localhost:8000 npm run dev
```

Production deployment is described in [DEPLOYMENT.md](DEPLOYMENT.md).

## Tests

```bash
cd backend
pip install pytest
python -m pytest tests jobs/tests
```

The tests cover scoring, direction and sector rules, classifier validation, leaderboard filters and timestamp anchoring. CI runs them on every push, together with the MCP server's own tests (`cd mcp && pip install -e ".[test]" && python -m pytest`).

## Status

Actively developed and in production since early 2026, built and operated solo end-to-end: architecture, backend, frontend, deployment, and ongoing monitoring.

## Data validation

The seven rules above run without manual review, which meant designing them with the same discipline as a formal test suite: every rule had to be an unambiguous, automatable pass/fail check before it could be trusted to run unsupervised in production. See [docs/TESTING.md](docs/TESTING.md) for the full validation pipeline, test-style assertions, and edge cases handled.

**Validation pipeline:** Ingestion filtering rejects malformed calls at the point of entry against all 7 rules. When a call's window ends, the evaluator marks it right, close or wrong against stored daily closing prices. An LLM step handles the cases the fixed rules cannot decide (is this sentence a real call?), still bound by the same 7 rules; how often it is right is measured in [llm-classifier-eval](https://github.com/nimrodryder/llm-classifier-eval).

## License

Copyright (c) 2026 Nimrod Ryder. All rights reserved. The code is published for reference and review; see [LICENSE](LICENSE).

"""Read stored-but-never-read YouTube transcripts with Claude (Max plan, $0).

~19k videos have a transcript in video_transcripts but were never classified
(transcript_status 'classifier_error' etc.). This script sends those stored
texts to `claude -p --model sonnet` with the SAME live prompt the PC worker
uses (build_cc_prompt, conditional + long_horizon_rule + target_hygiene),
best channels first, newest first.

It makes NO database writes. Every batch's calls and Claude token usage go to
a holding JSONL file (one line per video). Inserting the calls is a separate,
later step, because stored transcripts carry no timing and the production
timestamp gate needs a second for every YouTube call.

Quota safety: on a usage/rate-limit answer it STOPS (never waits it out), so
it can't sit on the plan and crowd out the regular worker or the owner's own
Claude use. --max-videos / --max-minutes cap each run; --pace adds a pause
between batches.

Usage (WSL, in the repo's backend folder, DATABASE_URL set):
  python3 scripts/read_stored_transcripts.py count
  python3 scripts/read_stored_transcripts.py run OUT.jsonl --max-videos 40
  python3 scripts/read_stored_transcripts.py usage OUT.jsonl
  python3 scripts/read_stored_transcripts.py insert OUT.jsonl [--limit N]          # dry run
  python3 scripts/read_stored_transcripts.py insert OUT.jsonl --apply [--limit N]  # writes

insert: runs every held call through the production write path
(_process_one_video: validator, dedup, guards, insert, youtube_videos status).
Stored transcripts have no timing, so the transcript is served with
timing='none_stored_text': a call goes in only when its quote is found
word-for-word in the stored text, with method 'stored_text' and no second
(the site links to the video). Upload date = youtube_videos.publish_date.
Dry run (default) does every step inside one transaction and rolls back.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import cc_recover_classifier_errors as cc  # noqa: E402

UNREAD_STATUSES = ("classifier_error",)
MAX_BATCH_VIDEOS = cc.MAX_BATCH_VIDEOS
MAX_BATCH_CHARS = cc.MAX_BATCH_CHARS
MODEL = os.environ.get("STORED_READER_MODEL", "sonnet")
# Lean mode (default on): no Claude Code tools and a one-line system prompt
# instead of the full Claude Code one. The classification prompt is fully
# self-contained, and on 2026-12-21 the default system prompt + tool
# definitions were ~2/3 of the tokens per video. STORED_READER_LEAN=0 = old.
LEAN = os.environ.get("STORED_READER_LEAN", "1").strip() != "0"
LEAN_SYSTEM = ("You extract stock-market predictions from video transcripts. "
               "Follow the user's instructions exactly and answer with the JSON "
               "they ask for, nothing else.")


def _engine():
    from sqlalchemy import create_engine
    url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
    if not url:
        raise SystemExit("DATABASE_URL is not set")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return create_engine(url, pool_pre_ping=True)


def _session(engine):
    from sqlalchemy.orm import sessionmaker
    db = sessionmaker(bind=engine)()
    # Read-only: any accidental write fails at the server.
    from sqlalchemy import text as sql_text
    db.execute(sql_text("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY"))
    return db


QUEUE_SQL = """
SELECT v.youtube_video_id, v.channel_name, v.title, v.publish_date,
       length(t.transcript_text) AS chars
FROM youtube_videos v
JOIN video_transcripts t ON t.video_id = v.youtube_video_id
WHERE v.transcript_status = ANY(:statuses)
  AND coalesce(v.title, '') NOT ILIKE :shortpat
  AND length(t.transcript_text) >= 200
ORDER BY (v.channel_name = ANY(:best)) DESC, v.publish_date DESC NULLS LAST
"""


def best_channels(db) -> list:
    """The worker's best channels plus RECOVERY_EXTRA_CHANNELS, the same set
    the running PC worker reads first. The worker's value is ';'-separated
    (names can contain commas); a plain comma list is accepted when no ';'."""
    best = list(cc._best_channels(db))
    extra = os.environ.get("RECOVERY_EXTRA_CHANNELS", "")
    sep = ";" if ";" in extra else ","
    for name in (x.strip() for x in extra.split(sep)):
        if name and name not in best:
            best.append(name)
    return best


def load_done(path: str) -> set:
    done = set()
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["video_id"])
                except Exception:
                    pass
    return done


def in_shard(video_id: str, shard: str | None) -> bool:
    """shard "i/n": keep the videos whose crc32(id) % n == i, so n parallel
    readers never read the same video."""
    if not shard:
        return True
    import zlib
    i, n = (int(x) for x in shard.split("/"))
    return zlib.crc32(video_id.encode()) % n == i


REREAD_SQL = QUEUE_SQL.replace(
    "WHERE v.transcript_status = ANY(:statuses)",
    "WHERE v.transcript_status IS NOT NULL AND NOT (v.transcript_status = ANY(:statuses))")


def queue(db, best: list, done: set, limit: int, shard: str | None = None,
          reread: bool = False) -> list:
    """Unread videos with a stored transcript; with reread=True, the videos
    with a stored transcript that WERE read before (older prompt), for a
    re-read into holding files only (the insert step skips them)."""
    from sqlalchemy import text as sql_text
    rows = db.execute(sql_text(REREAD_SQL if reread else QUEUE_SQL), {
        "statuses": list(UNREAD_STATUSES), "best": best, "shortpat": "%#short%",
    }).fetchall()
    out = []
    for r in rows:
        if r[0] in done or not in_shard(r[0], shard):
            continue
        out.append({"video_id": r[0], "channel_name": r[1], "title": r[2],
                    "publish_date": r[3].isoformat() if r[3] else None,
                    "chars": int(r[4] or 0), "best": r[1] in best})
        if len(out) >= limit:
            break
    return out


def batches(videos: list) -> list:
    out, cur, size = [], [], 0
    for v in videos:
        if cur and (len(cur) >= MAX_BATCH_VIDEOS or size + v["chars"] > MAX_BATCH_CHARS):
            out.append(cur)
            cur, size = [], 0
        cur.append(v)
        size += v["chars"]
    if cur:
        out.append(cur)
    return out


# ── Labelled prompt (2026-12-22) ─────────────────────────────────────────────
# Reading 19k transcripts twice would cost another week of the plan, so this
# prompt keeps every stock-specific remark WITH A LABEL instead of dropping
# what is not a forecast. Only kind forecast/conditional are insert
# candidates; the rest stays in the holding file (judge training, later
# features). Rules follow the stricter judge draft (branch judge-v3-tuning,
# judge_v3_guideline.md): share price only, the speaker's own call, a forward
# anchor, direction = the speaker's view. Added fields: kind, speaker,
# sponsored, fair_value, explicit_timeframe (cheap: a few tokens per item).
PROMPT_VERSION = os.environ.get("STORED_READER_PROMPT", "labelled").strip().lower()
# rev 2 (2026-12-22): ad reads kept as a per-video "sponsors" list
# rev 3: soft wording is its own kind. rev 4 (opt-in via STORED_READER_REV=4
# until it passes the label test): extra fields owns/basis/source/price_now per
# item, video_type/guests/market_calls per video.
PROMPT_REV = int(os.environ.get("STORED_READER_REV", "3") or 3)
VIDEO_KEYS = ("sponsors", "video_type", "guests", "market_calls")
INSERT_KINDS = ("forecast", "conditional")

_LABELLED_RULES = """

LABEL EVERY ITEM — read this carefully, it changes the rules above:
Do NOT silently drop stock-specific remarks that fail the test below. Emit them too, with a "kind" label, so nothing has to be re-read later. Still drop: pronoun-only remarks, made-up tickers, broad market/sector talk that names no specific ticker, and passing mentions with no view at all.
Ad reads / sponsor segments are NOT items: instead add a "sponsors" list to that video's entry (next to "predictions"), one object per sponsor: {"name": "<sponsor>", "ticker": "<ticker if it is a listed company, else null>", "verbatim_quote": "<exact words naming the sponsor>"}. Use [] when the video has no sponsor.

THE TEST for a real forecast: could someone check later, from the share price alone and without guessing, whether the speaker was right?

"kind" — exactly one of:
- "forecast": the speaker's OWN forward call on the SHARE PRICE of the named ticker (or its return / performance vs the market / a valuation gap), with a clear direction AND a forward anchor: a target, price level, percentage, multiple, a fair/intrinsic value that differs from today's price, or an explicit timeframe ("by June", "next couple of months", "in 5 years"). The speaker must adopt the outcome: "I think it goes to $400 next year", "I expect", "it will", "it should".
- "soft": would be a forecast, but the speaker does not commit to it — "could", "might", "maybe", "possibly", "there's a chance", "wouldn't be surprised if", "it's possible it gets to $X" — even when a number or date is given ("could easily be $8-9 within a year").
- "conditional": "if <trigger> then <call>" with an explicit outcome (use the conditional fields above).
- "opinion": a stance or pick with no forward anchor — "I'm bullish on X", "top pick", "buy today", "looks cheap", "undervalued" with no number, "great long-term holding", "I'd buy at $X" (a buy price is not a forecast), "it's a short", a bare "it's going higher".
- "reported": someone else's call relayed (analysts, a firm, a CEO, a model, "Wall Street sees $165") with no own call from the speaker.
- "holding": an ownership/trade disclosure with no forecast ("I own it", "I added today", "I sold", "we trimmed").
- "business": about revenue, earnings, guidance, margins, users, products or the industry — not about the share price.
- "past": past-tense reporting or bragging about an earlier call.
A remark with a number that only describes the PRESENT (today's P/E, today's price, last quarter's revenue) has no forward anchor.

"direction": the speaker's OWN view on the share price — "bullish" or "bearish" — taken from what they actually said, never from the topic. Negative or cautious words ("frothy", "overvalued", "not a buyer", "time to trim or sell", "could fall 10-20%", "will struggle") are bearish. Use null only when the speaker has no view of their own (e.g. pure "reported" or "business" items). For an inverse/short ETF (SH, SQQQ, SOXS, TBT) a "market falls" view is bullish on the ETF; for bond ETFs (TLT) "yields rise" is bearish.

"speaker": "host" for the channel's own presenter(s); the guest's name when a named guest/interviewee says it ("Ron Baron"); "unknown" if unclear.
"sponsored": true when the remark is part of a paid promotion, or the speaker says they are paid by / work for / run the company; else false.
"fair_value": a fair/intrinsic value per share the speaker gives for this stock, else null (keep price_target for the speaker's own forward target).
"explicit_timeframe": true if the speaker stated the horizon, false if you inferred timeframe_days.

Every item still carries ticker, verbatim_quote (exact substring), timeframe_days, timeframe_category, conviction_level and price_target as described above; for non-forecast kinds fill them as best you can (they are not scored).
Example item: {"ticker": "NVDA", "kind": "opinion", "direction": "bearish", "speaker": "host", "sponsored": false, "price_target": null, "fair_value": null, "explicit_timeframe": false, "timeframe_days": 90, "timeframe_category": "fundamental_quarterly", "conviction_level": "moderate", "verbatim_quote": "<exact transcript words>"}
"""


_REV4_FIELDS = """
EXTRA FIELDS (rev 4). These are small additions and change none of the rules above.
On every item also give:
"owns": "long" if the speaker says anywhere in this video that they own, are buying or hold calls on this ticker; "short" if they say they are short it or hold puts; "none" if they say they do not own it; null if they never say.
"basis": the main reason the speaker gives for this remark, exactly one of "valuation", "fundamentals", "chart", "news", "macro", "other_person", "none".
"source": only for kind "reported": the firm or person whose call is relayed ("Goldman Sachs", "Wall Street consensus", "Morningstar", "the CEO"); otherwise null.
"price_now": the current share price the speaker states for this ticker, as a number; otherwise null.
On every video entry also give, next to "predictions" and "sponsors":
"video_type": exactly one of "market_update", "single_stock", "stock_list", "portfolio_update", "interview", "earnings", "education", "other".
"guests": named guests or interviewees: [{"name": "<name>", "firm": "<firm or null>"}]. Use [] when there are none.
"market_calls": forward calls that name NO ticker and so are not items: the overall market or an index, a sector, the economy (rates, inflation, recession), a commodity or a currency. Give at most the 5 clearest per video: {"subject": "<S&P 500 | semiconductors | Fed funds rate | gold | US dollar ...>", "direction": "up" or "down", "target": <number or null>, "by": "<the stated date or horizon, or null>", "kind": "forecast", "soft", "conditional" or "opinion" (same meaning as for items), "speaker": "host" or "<guest name>", "verbatim_quote": "<exact transcript words>"}. Use [] when there are none. Never move a ticker item into this list.
"""


# rev 5 (opt-in until its tests pass): the market_calls paragraph and the owns line
# (owns_quote required, own positions only) change; nothing else.
_REV4_MARKET_CALLS = _REV4_FIELDS[_REV4_FIELDS.index('"market_calls":'):]
_REV4_OWNS = '"owns": "long" if the speaker says anywhere in this video that they own, are buying or hold calls on this ticker; "short" if they say they are short it or hold puts; "none" if they say they do not own it; null if they never say.\n'
_REV5_OWNS = '"owns": the speaker\'s OWN position in this ticker, as stated anywhere in the video. One of: "long" (holds the shares, or bought calls), "short" (the speaker\'s own short sale or bought puts, nothing else), "options_income" (sold puts or covered calls), "none" (says they do not own it, or sold all of it), or null when the speaker does not say. These are NOT a position, use null: a bearish or bullish view, a price scenario, a hypothetical ("if I owned it", "you could short this"), a practice or paper trade, a watch list, "my thesis", and anyone else\'s position (a guest\'s, a fund\'s, another investor\'s).\n"owns_quote": the exact transcript words in which the speaker states that position. Required whenever owns is not null. If you cannot quote such words, set owns to null.\n'
_REV5_FIELDS = _REV4_FIELDS.replace(_REV4_OWNS, _REV5_OWNS).replace(_REV4_MARKET_CALLS, """"market_calls": statements about where a MARKET is going that name NO ticker and so are not items. A market here is one of: a stock index or the stock market as a whole, a sector, interest rates, inflation, recession or the economy, gold, oil, another commodity, the dollar or another currency, bitcoin or the crypto market as a whole, house prices. Give at most the 5 clearest per video, each as:
{"subject": "<free text, e.g. S&P 500>", "subject_class": "index" | "sector" | "rates" | "inflation" | "economy" | "gold" | "oil" | "commodity" | "currency" | "crypto_market" | "housing" | "other", "direction": "up" or "down", "target": <number or null>, "by": "<the stated date or horizon, or null>", "kind": ..., "speaker": "host" or "<guest name>", "source": "<who is relayed, or null>", "verbatim_quote": "<exact transcript words>"}
Kind, decided from the quote itself:
- "forecast": the speaker's own firm call WITH a number, a level or a stated time ("the S&P ends the year above 8,000", "two cuts by June"). Firm words with no number, level or time ("it's going to tank", "gold is going higher") are "opinion", not "forecast".
- "soft": the same with could, might, maybe, would not be surprised.
- "conditional": an explicit if-then.
- "opinion": a direction with no number, level or time.
- "reported": someone else's call that the speaker relays; put who in "source". Use it only when a person or firm is named.
Leave OUT of this list: what unnamed others think ("investors who believe...", "the bulls say..."); explanations of how to read a data release; descriptions of today or of the past; predictions about government policy or about how big an industry will become; anything about one company. Use [] when there are none. Never move a ticker item into this list.
""")


# rev 6 (opt-in until tested): rev 4 plus remarks whose stock is clear only from
# context. Such items carry "ticker_named": false and are never insert candidates,
# so the forecast path is unchanged by construction.
_DROP_LINE = 'Still drop: pronoun-only remarks, made-up tickers, broad market/sector talk that names no specific ticker, and passing mentions with no view at all.'
_REV6_DROP_LINE = (
    "A remark about a stock that does not repeat its name (\"it\", \"they\", \"the stock\", "
    "\"this company\") is still an item when the video makes clear which ticker is meant: the "
    "video is about that one stock, or the ticker was named just before and no other stock came "
    "up in between. This replaces the \"Pronoun-only context\" reject above for labelled items. "
    "Give such an item the ticker it refers to and \"ticker_named\": false; every other item "
    "gets \"ticker_named\": true. If you would have to guess which stock is meant, drop it. "
    "Keep every distinct remark, even when the same view on the same stock comes up again later "
    "with new words, a new number, a new date or a new reason; skip only a word-for-word restatement. "
    "Still drop: made-up tickers, broad market/sector talk that names no specific ticker, and "
    "passing mentions with no view at all.")


# rev 7 (opt-in until tested): rev 4 plus the stated time as said (rev 6's context
# rule lost real calls on the label gate, 4-5/8 vs 6-7/8, so it is not carried over). "time_words" keeps
# the speaker's own words (or "none said"), "time_kind" says whether it is a point/end
# or "sometime" inside a period, so a default horizon is never stored as if said.
_TIME_LINE = '"explicit_timeframe": true if the speaker stated the horizon, false if you inferred timeframe_days.'
_REV7_TIME_LINE = (
    "\"time_words\": the speaker's exact words for WHEN, copied from the transcript (\"by the end of "
    "the year\", \"a year or two from now\", \"sometime this year\", \"next quarter\"), or \"none said\". "
    "Take them only from the item's own sentence or from a firm restatement of the same call; never from a "
    "softer sentence nearby (\"it can reach 130 by year end\" does not date a firm \"it will reach 130\"), "
    "from the video title, or from your own default.\n"
    "\"time_kind\": \"point\" when the time is a date or the end of a period (\"by June\", \"at the end of "
    "the year\", \"a year from now\", \"in 5 years\"); \"sometime\" when the speaker says it happens at "
    "some point inside a period (\"sometime this year\", \"at some point next year\", \"at one point in "
    "2027\"); \"none\" when time_words is \"none said\".\n"
    "\"explicit_timeframe\": true exactly when time_kind is not \"none\". timeframe_days is still filled "
    "for the schema, but when time_kind is \"none\" it is only a guess and is never treated as said.")


def labelled_rules(rev: int | None = None) -> str:
    rev = PROMPT_REV if rev is None else rev
    if rev < 4:
        return _LABELLED_RULES
    base = _LABELLED_RULES.replace(_DROP_LINE, _REV6_DROP_LINE) if rev == 6 else _LABELLED_RULES
    if rev >= 7:
        base = base.replace(_TIME_LINE, _REV7_TIME_LINE).replace(
            '"explicit_timeframe": false, "timeframe_days": 90',
            '"time_words": "none said", "time_kind": "none", "explicit_timeframe": false, "timeframe_days": 90')
    fields = _REV5_FIELDS if rev == 5 else _REV4_FIELDS
    head, sep, example = base.rpartition("Example item:")
    return head + fields.lstrip("\n") + sep + example


def video_fields(entries: list) -> dict:
    """Per-video keys (sponsors and, from rev 4, video_type/guests/market_calls)
    taken from the model's video entries, merged when a video shows up twice."""
    out: dict = {}
    for ent in entries or []:
        if not (isinstance(ent, dict) and ent.get("video_id")):
            continue
        d = out.setdefault(ent["video_id"], {})
        for k in VIDEO_KEYS:
            val = ent.get(k)
            if isinstance(val, list):
                d.setdefault(k, []).extend(val)
            elif val is not None and k not in d:
                d[k] = val
    return out


def build_prompt(transcripts: dict) -> str:
    base = cc.build_cc_prompt(transcripts, conditional=True, long_horizon_rule=True,
                              target_hygiene=True)
    if PROMPT_VERSION != "labelled":
        return base
    marker = "\nVIDEOS TO CLASSIFY:"
    i = base.rfind(marker)
    if i < 0:
        return base + labelled_rules()
    return base[:i] + labelled_rules() + base[i:]


def insert_candidates(preds: list) -> list:
    """Held items that may go on the site: real forecasts and conditionals
    with a direction. Items from the older prompt carry no kind: all kept."""
    out = []
    for p in preds or []:
        if not isinstance(p, dict):
            continue
        kind = (p.get("kind") or "").strip().lower()
        if kind and kind not in INSERT_KINDS:
            continue
        if kind and (p.get("direction") or "").lower() not in ("bullish", "bearish"):
            continue
        # Stock only clear from context (rev 6): kept as a labelled remark, never inserted.
        if p.get("ticker_named") is False:
            continue
        # A named guest's call would be filed under the channel's host: hold it.
        spk = (p.get("speaker") or "").strip().lower()
        if kind and spk not in ("", "host", "unknown"):
            continue
        out.append(p)
    return out


class UsageLimit(Exception):
    pass


def run_claude(prompt: str) -> tuple[list, dict]:
    """One `claude -p` call on the subscription. Returns (entries, envelope
    usage). Raises UsageLimit on any limit answer, RuntimeError otherwise."""
    cmd = [cc._claude_bin(), "-p", "--output-format", "json", "--model", MODEL,
           "--strict-mcp-config", "--no-session-persistence"]
    if LEAN:
        cmd += ["--tools", "", "--disable-slash-commands",
                "--system-prompt", LEAN_SYSTEM]
    os.makedirs(cc.CC_CWD, exist_ok=True)
    t0 = time.time()
    proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                          cwd=cc.CC_CWD, env=cc._subprocess_env(),
                          timeout=cc.CLAUDE_TIMEOUT)
    blob = ((proc.stdout or "") + "\n" + (proc.stderr or "")).lower()
    # Limit words count only on a failed call: a successful answer can
    # itself say "limit" (limit orders, "hit your target").
    failed = proc.returncode != 0 or '"is_error":true' in blob or '"is_error": true' in blob
    if failed and ("usage limit" in blob or "rate limit" in blob or "limit reached" in blob
            or "limit will reset" in blob or '"api_error_status":429' in blob
            or '"api_error_status": 429' in blob
            or ("hit your" in blob and "limit" in blob)):
        raise UsageLimit((proc.stdout or proc.stderr or "")[:300])
    if proc.returncode != 0:
        raise RuntimeError(f"claude_exit_{proc.returncode}: {(proc.stderr or '')[:200]}")
    env = json.loads(proc.stdout)
    if env.get("is_error"):
        raise RuntimeError(f"claude_is_error: {str(env.get('result'))[:200]}")
    entries = cc._extract_json_array(env.get("result") or "")
    if entries is None:
        run_claude.last_raw = env.get("result") or ""  # type: ignore[attr-defined]
        raise RuntimeError(f"unparseable: {(env.get('result') or '')[:200]}")
    u = env.get("usage") or {}
    usage = {
        "input_tokens": u.get("input_tokens", 0),
        "cache_creation_input_tokens": u.get("cache_creation_input_tokens", 0),
        "cache_read_input_tokens": u.get("cache_read_input_tokens", 0),
        "output_tokens": u.get("output_tokens", 0),
        "total_cost_usd": env.get("total_cost_usd"),
        "duration_ms": int((time.time() - t0) * 1000),
    }
    return entries, usage


def fetch_texts(db, ids: list) -> dict:
    from sqlalchemy import text as sql_text
    rows = db.execute(sql_text(
        "SELECT video_id, transcript_text FROM video_transcripts "
        "WHERE video_id = ANY(:ids)"), {"ids": ids}).fetchall()
    return {r[0]: r[1] for r in rows}


def cmd_count(args) -> int:
    engine = _engine()
    db = _session(engine)
    best = best_channels(db)
    rows = queue(db, best, set(), 10 ** 9, reread=args.reread)
    nb = sum(1 for r in rows if r["best"])
    chars = sum(r["chars"] for r in rows)
    label = "read_before_with_transcript" if args.reread else "unread_with_transcript"
    print(json.dumps({label: len(rows), "best_channels": nb,
                      "avg_chars": round(chars / max(1, len(rows))),
                      "total_chars": chars}, indent=1))
    db.rollback()
    return 0


def cmd_run(args) -> int:
    engine = _engine()
    db = _session(engine)
    best = best_channels(db)
    done = load_done(args.out)
    for extra in args.skip_from or []:
        done |= load_done(extra)
    todo = queue(db, best, done, args.max_videos, args.shard, reread=args.reread)
    db.rollback()
    t_end = time.time() + args.max_minutes * 60
    n_vid = n_calls = 0
    with open(args.out, "a", encoding="utf-8") as f:
        for b in batches(todo):
            if time.time() > t_end:
                print("time cap reached", flush=True)
                break
            texts = fetch_texts(db, [v["video_id"] for v in b])
            db.rollback()
            prompt = build_prompt({v["video_id"]: texts.get(v["video_id"], "") for v in b})
            entries = usage = None
            for attempt in (1, 2):
                try:
                    entries, usage = run_claude(prompt)
                    break
                except UsageLimit as e:
                    print(f"USAGE LIMIT - stopping: {e}", flush=True)
                    entries = "limit"
                    break
                except Exception as e:
                    print(f"batch error (try {attempt}) {[v['video_id'] for v in b]}: {e}", flush=True)
                    raw = getattr(run_claude, "last_raw", None)
                    if raw:
                        with open(args.out + ".errors.jsonl", "a", encoding="utf-8") as ef:
                            ef.write(json.dumps({"video_ids": [v["video_id"] for v in b],
                                                 "error": str(e)[:300], "raw": raw},
                                                ensure_ascii=False) + "\n")
                        run_claude.last_raw = None  # type: ignore[attr-defined]
            if entries == "limit":
                break
            if usage is None:
                continue
            by_vid = {}
            for ent in entries or []:
                if isinstance(ent, dict) and ent.get("video_id"):
                    by_vid.setdefault(ent["video_id"], []).extend(ent.get("predictions") or [])
            vf = video_fields(entries)
            stamp = datetime.now(timezone.utc).isoformat()
            total_chars = sum(v["chars"] for v in b) or 1
            for v in b:
                preds = by_vid.get(v["video_id"], [])
                share = v["chars"] / total_chars
                f.write(json.dumps({
                    **v, "predictions": preds, "sponsors": [],
                    **vf.get(v["video_id"], {}),
                    "read_at": stamp, "model": MODEL,
                    "lean": LEAN, "prompt": PROMPT_VERSION, "prompt_rev": PROMPT_REV,
                    "batch_size": len(b),
                    "usage_share": {k: (round(val * share, 6) if isinstance(val, (int, float)) else val)
                                    for k, val in usage.items()},
                    "batch_usage": usage,
                }, ensure_ascii=False) + "\n")
                n_calls += len(preds)
            f.flush()
            n_vid += len(b)
            print(f"{n_vid} videos, {n_calls} calls, batch tokens in={usage['input_tokens']}"
                  f"+cc={usage['cache_creation_input_tokens']}+cr={usage['cache_read_input_tokens']}"
                  f" out={usage['output_tokens']} ${usage['total_cost_usd']}", flush=True)
            time.sleep(args.pace)
    print(json.dumps({"videos_read": n_vid, "calls_found": n_calls}), flush=True)
    return 0


GENERATING_MODEL_PREFIX = "stored_reader_v1"


def _load_holding(path: str) -> list:
    by_vid = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                by_vid[r["video_id"]] = r
    return list(by_vid.values())


def cmd_insert(args) -> int:
    from collections import Counter, defaultdict
    from sqlalchemy import text as sql_text
    from sqlalchemy.orm import Session, sessionmaker
    import jobs.youtube_channel_monitor as ycm
    from jobs import youtube_classifier as yc

    rows = _load_holding(args.holding)
    if args.limit:
        rows = rows[:args.limit]
    real_commit = Session.commit
    if not args.apply:
        # Dry run: every commit anywhere in this process only flushes; the
        # single transaction is rolled back at the end. Nothing persists.
        Session.commit = Session.flush  # type: ignore[assignment]
    try:
        return _insert_rows(args, rows)
    finally:
        Session.commit = real_commit  # type: ignore[assignment]


def _insert_rows(args, rows) -> int:
    from collections import Counter, defaultdict
    from sqlalchemy import text as sql_text
    from sqlalchemy.orm import sessionmaker
    import jobs.youtube_channel_monitor as ycm
    from jobs import youtube_classifier as yc
    engine = _engine()
    db = sessionmaker(bind=engine)()
    cc.install_monkeypatches()
    totals = Counter()
    per_status = Counter()
    stats_all = Counter()
    for r in rows:
        vid = r["video_id"]
        meta = db.execute(sql_text(
            "SELECT v.transcript_status, v.channel_name, v.title, v.description, "
            "v.publish_date, c.youtube_channel_id, t.transcript_text "
            "FROM youtube_videos v "
            "LEFT JOIN youtube_channels c ON c.channel_name = v.channel_name "
            "JOIN video_transcripts t ON t.video_id = v.youtube_video_id "
            "WHERE v.youtube_video_id = :v LIMIT 1"), {"v": vid}).fetchone()
        if not meta:
            totals["skip_missing"] += 1
            continue
        status0, chan, title, desc, pub, chan_id, text = meta
        if status0 not in UNREAD_STATUSES:
            totals["skip_already_read"] += 1
            continue
        if not pub:
            totals["skip_no_upload_date"] += 1
            continue
        publish_str = pub.strftime("%Y-%m-%dT%H:%M:%SZ")
        cc._TRANSCRIPT_CACHE[vid] = {
            "text": text, "lang": "en", "status": "ok", "segments": [],
            "words": None, "has_word_level": False, "is_generated": True,
            "fetched_at": datetime.utcnow(), "timing": yc.STORED_TEXT_TIMING,
        }
        cands = insert_candidates(r.get("predictions"))
        totals["held_not_forecast"] += len(r.get("predictions") or []) - len(cands)
        cc._PRED_CACHE[vid] = [dict(p) for p in cands]
        stats = defaultdict(int)
        inserted, tchars, status = ycm._process_one_video(
            db, chan, chan_id, vid, title, publish_str, stats)
        ycm._record_processed_video(db, vid, chan, title, desc, publish_str,
                                    status, tchars, inserted)
        if inserted:
            db.execute(sql_text(
                "UPDATE predictions SET generating_model = :gm "
                "WHERE transcript_video_id = :vid AND generating_model IS NULL"),
                {"gm": f"{GENERATING_MODEL_PREFIX}:{r.get('model') or MODEL}",
                 "vid": vid[:11]})
        db.commit()
        cc._TRANSCRIPT_CACHE.pop(vid, None)
        cc._PRED_CACHE.pop(vid, None)
        totals["videos"] += 1
        totals["held_calls"] += len(r.get("predictions") or [])
        totals["inserted"] += int(inserted or 0)
        per_status[status] += 1
        for k, v in stats.items():
            if isinstance(v, (int, float)):
                stats_all[k] += v
    sample = []
    if totals["inserted"]:
        sample = [dict(x._mapping) for x in db.execute(sql_text(
            "SELECT id, ticker, direction, prediction_date, source_timestamp_method, "
            "source_timestamp_seconds, left(source_verbatim_quote, 90) AS quote, "
            "generating_model FROM predictions "
            "WHERE generating_model LIKE :gm ORDER BY id DESC LIMIT 8"),
            {"gm": GENERATING_MODEL_PREFIX + ":%"}).fetchall()]
    if not args.apply:
        db.rollback()
    db.close()
    print(json.dumps({"mode": "APPLY" if args.apply else "DRY RUN (rolled back)",
                      "totals": dict(totals), "statuses": dict(per_status),
                      "pipeline_counters": dict(stats_all),
                      "sample": sample}, indent=1, default=str))
    return 0


def cmd_usage(args) -> int:
    rows = [json.loads(l) for l in open(args.out, encoding="utf-8") if l.strip()]
    if not rows:
        print("empty")
        return 0
    keys = ["input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
            "output_tokens", "total_cost_usd"]
    tot = {k: sum((r["usage_share"].get(k) or 0) for r in rows) for k in keys}
    n = len(rows)
    print(json.dumps({"videos": n,
                      "with_calls": sum(1 for r in rows if r["predictions"]),
                      "calls": sum(len(r["predictions"]) for r in rows),
                      "totals": tot,
                      "per_video": {k: round(v / n, 4) for k, v in tot.items()}}, indent=1))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("count")
    c.add_argument("--reread", action="store_true",
                   help="count videos with a stored transcript that were read before")
    r = sub.add_parser("run")
    r.add_argument("--reread", action="store_true",
                   help="re-read videos that were read before (older prompt), holding file only")
    r.add_argument("out")
    r.add_argument("--max-videos", type=int, default=40)
    r.add_argument("--max-minutes", type=float, default=50)
    r.add_argument("--pace", type=float, default=15)
    r.add_argument("--skip-from", action="append", default=[],
                   help="also skip videos already in this holding file (repeatable)")
    r.add_argument("--shard", default=None,
                   help='"i/n": read only shard i of n, for parallel readers')
    u = sub.add_parser("usage")
    u.add_argument("out")
    i = sub.add_parser("insert")
    i.add_argument("holding")
    i.add_argument("--apply", action="store_true")
    i.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    return {"count": cmd_count, "run": cmd_run, "usage": cmd_usage,
            "insert": cmd_insert}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())

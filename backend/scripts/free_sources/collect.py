#!/usr/bin/env python3
"""Free prediction sources: investor newsletters / blogs (RSS) and Bluesky.

Both cost nothing to read: public RSS feeds, and Bluesky's open API (no
account, no key). Classification runs through `claude -p` on the Claude
subscription, like the YouTube and X collectors, so there is no API bill.

Every item goes through two model passes (see extract.py): extraction, then
the production prediction judge. Only calls the judge accepts are kept:
the author's own call, with a direction and a target, level, percentage or
date. Only one short quote and the link are stored, never the article.

Three ways to run (from backend/):

  python3 -m scripts.free_sources.collect newsletters --probe
      No database. Reads the feeds, runs both passes and reports how many
      real predictions each feed gives. Use it to prune the seed list.

  python3 -m scripts.free_sources.collect newsletters
      Dry run. Needs DATABASE_PUBLIC_URL to check tickers and duplicates;
      prints what would be inserted. Writes nothing.

  python3 -m scripts.free_sources.collect newsletters --live
      Inserts. Refused unless the switch is on:
      `echo 1 > ~/quantanalytics/.newsletter_scout_enabled`
      (Bluesky: `.bluesky_scout_enabled`). Both are OFF by default.

Same three for `bluesky`; add --discover to look for new accounts.
`forget --forecaster-id N [--commit]` blanks and hides an author's rows
(opt-out). `report` prints the last runs and model usage.

Env: FREE_SOURCES_STATE (state dir, default ~/eidolum-ops/free_sources),
FREE_SOURCES_MODEL (default haiku), FREE_SOURCES_MAX_DOCS (per run, 60),
FREE_SOURCES_MAX_AGE_DAYS (30), FREE_SOURCES_CONTACT (opt-out e-mail shown
in the User-Agent), CLAUDE_BIN.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

if __package__ in (None, ""):                       # run as a plain script
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "scripts.free_sources"

from . import bluesky as bsky                       # noqa: E402
from . import common, extract, feeds, store         # noqa: E402

HERE = Path(__file__).resolve().parent
MAX_DOCS = int(os.environ.get("FREE_SOURCES_MAX_DOCS", "60"))
MAX_AGE_DAYS = int(os.environ.get("FREE_SOURCES_MAX_AGE_DAYS", "30"))
MIN_WORDS = 250                 # shorter = a teaser of a paid post, or a note
SEEN_CAP = 400                  # item keys remembered per feed / account

# Bluesky account bar (the judge is strict, so the bar is lower than X's).
BSKY_FEED_DEPTH = 50
BSKY_INGEST_DEPTH = 30
BSKY_MIN_VALID = int(os.environ.get("BLUESKY_PROMOTE_MIN_VALID", "2"))
BSKY_MIN_PER_WEEK = float(os.environ.get("BLUESKY_PROMOTE_MIN_PER_WEEK", "0.5"))
BSKY_MIN_FOLLOWERS = int(os.environ.get("BLUESKY_MIN_FOLLOWERS", "100"))
BSKY_MAX_PROBES = int(os.environ.get("BLUESKY_MAX_PROBES", "25"))
BSKY_REPROBE_DAYS = 30
BSKY_QUERIES = [
    '"my price target"', '"my target" stock', '"fair value" undervalued stock',
    '$NVDA target', '$TSLA target', '$AAPL target', '$PLTR target', '$MSTR target',
    '$BTC target', '"price target" long', '"by year end" stock target',
    'shorting stock "target"',
]
BSKY_QUERIES_PER_RUN = 6

_ASSET_RE = re.compile(
    r"\$[A-Z]{1,5}\b|\((?:NYSE|NASDAQ|Nasdaq|NYSEARCA|AMEX|OTC)[:\s]|\b(?:NYSE|NASDAQ):\s?[A-Z]"
    r"|[Bb]itcoin|\bBTC\b|[Ee]thereum|\bETH\b|\b[A-Z]{2,5}\b(?= (?:stock|shares))"
    r"|\((?:ticker:\s?)?[A-Z]{2,5}\)|\b(?:shares|stock) of [A-Z]|\b[A-Z][A-Za-z&.]+(?:'s|’s) (?:stock|shares)")
_FORWARD_RE = re.compile(
    r"price target|target price|fair value|intrinsic value|worth|upside|downside|"
    r"undervalued|overvalued|\bwill\b|expect|by (?:20\d\d|year[- ]end|the end of)|"
    r"over the next|next (?:year|12 months|quarter)|\bIRR\b|double|\bshort\b", re.I)
_NUMBER_RE = re.compile(r"\$\s?\d|\d\s?%|\b\d+(?:\.\d+)?x\b")


def article_worth_reading(text: str) -> bool:
    """Cheap screen before the model: the article names an asset, has a
    number, and uses at least one forward-looking word. Loose on purpose."""
    return bool(_ASSET_RE.search(text) and _NUMBER_RE.search(text)
                and _FORWARD_RE.search(text))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def too_old(published: datetime | None, max_age_days: int, now: datetime | None = None) -> bool:
    if published is None:
        return True                      # no date = cannot be graded
    return ((now or utcnow()) - published) > timedelta(days=max_age_days)


def remember(seen: list, keys) -> list:
    out = list(seen)
    for k in keys:
        if k not in out:
            out.append(k)
    return out[-SEEN_CAP:]


# ── newsletters ────────────────────────────────────────────────────────────
def load_newsletter_seeds(path: Path | None = None) -> list[dict]:
    data = json.loads((path or HERE / "seeds_newsletters.json").read_text(encoding="utf-8"))
    out = []
    for s in data["feeds"]:
        if not s.get("enabled", True):
            continue
        host = urllib.parse.urlsplit(s["feed"]).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        out.append({**s, "host": host,
                    "handle": "nl_" + re.sub(r"[^a-z0-9]", "", host)[:36],
                    "channel_id": "nl:" + host})
    return out


def read_feed(fetcher, seed: dict, fstate: dict, *, probe: bool, max_items: int,
              stats: dict, now: datetime | None = None) -> tuple[list[dict], list[str]]:
    """Fetch one feed and return (articles to classify, keys of the items
    that were looked at and need no model). In probe mode nothing is
    skipped as already seen or too old."""
    r = fetcher.get(seed["feed"], etag=None if probe else fstate.get("etag"),
                    modified=None if probe else fstate.get("modified"))
    stats["status"] = r["status"]
    if r["status"] == 304:
        return [], []
    if r["status"] != 200:
        fstate["fails"] = fstate.get("fails", 0) + 1
        return [], []
    try:
        parsed = feeds.parse_feed(r["body"])
    except ValueError as e:
        stats["status"] = f"bad feed: {e}"
        return [], []
    if not probe:
        fstate.update(etag=r.get("etag"), modified=r.get("modified"), fails=0)
    stats["items"] = len(parsed["items"])
    dates = sorted(i["published"] for i in parsed["items"] if i["published"])
    if len(dates) >= 2:
        weeks = max((dates[-1] - dates[0]).days / 7.0, 1 / 7)
        stats["posts_per_week"] = round(len(dates) / weeks, 2)
        stats["newest"] = dates[-1].date().isoformat()
    seen = set(fstate.get("seen") or [])
    docs, keys = [], []
    for it in parsed["items"][:max_items]:
        key = feeds.item_key(it["guid"])
        if not probe and key in seen:
            continue
        if not probe and too_old(it["published"], MAX_AGE_DAYS, now):
            keys.append(key)
            continue
        if it["published"] is None or not it["url"].startswith("http"):
            stats["no_date_or_link"] = stats.get("no_date_or_link", 0) + 1
            keys.append(key)
            continue
        if feeds.word_count(it["text"]) < MIN_WORDS:
            stats["teasers"] = stats.get("teasers", 0) + 1
            keys.append(key)
            continue
        if not article_worth_reading(it["text"]):
            stats["no_call_words"] = stats.get("no_call_words", 0) + 1
            keys.append(key)
            continue
        docs.append({"source": "newsletter", "author": seed["name"], "title": it["title"],
                     "published": it["published"], "text": feeds.clip_long(it["text"]),
                     "url": it["url"], "key": key, "seed": seed["feed"]})
    stats["to_model"] = len(docs)
    return docs, keys


def run_newsletters(args, call=None, fetcher=None, db=None) -> dict:
    live, probe = args.live, args.probe
    seeds = load_newsletter_seeds()
    if args.only:
        seeds = [s for s in seeds if args.only in s["feed"]]
    state_path = common.STATE_DIR / "newsletters_state.json"
    state = common.load_json(state_path, {"feeds": {}})
    fetcher = fetcher or common.Fetcher()
    per_feed, docs, keys_by_feed = {}, [], {}
    for seed in seeds:
        if len(docs) >= MAX_DOCS and not probe:
            break
        fstate = state["feeds"].setdefault(seed["feed"], {})
        st: dict = {}
        fdocs, keys = read_feed(fetcher, seed, fstate, probe=probe,
                                max_items=args.max_items, stats=st)
        per_feed[seed["feed"]] = st
        keys_by_feed[seed["feed"]] = keys
        docs.extend(fdocs)
        common.log(f"[newsletters] {seed['name']}: status={st.get('status')} "
                   f"items={st.get('items', 0)} teasers={st.get('teasers', 0)} "
                   f"no_call_words={st.get('no_call_words', 0)} "
                   f"to_model={st.get('to_model', 0)}")
    held_back = set()
    if not probe and len(docs) > MAX_DOCS:
        # Over the per-run cap: the rest waits for the next run, so its feed
        # must not answer "unchanged" (304) before those items are read.
        held_back = {d["seed"] for d in docs[MAX_DOCS:]}
        docs = docs[:MAX_DOCS]
    for d in docs:
        keys_by_feed[d["seed"]].append(d["key"])
    for i, d in enumerate(docs, 1):
        d["id"] = i
    stats: dict = {}
    preds = extract.find_predictions(docs, call=call, stats=stats)
    by_id = {d["id"]: d for d in docs}
    for p in preds:
        s = per_feed[by_id[p["doc"]]["seed"]]
        s["valid"] = s.get("valid", 0) + 1
    summary = {"source": "newsletter", "mode": "probe" if probe else "live" if live else "dry-run",
               "at": common.now_iso(), "feeds": len(seeds), "docs_to_model": len(docs),
               "valid": len(preds), **stats}
    if probe:
        for url, s in per_feed.items():
            n = s.get("to_model", 0) + s.get("teasers", 0) + s.get("no_call_words", 0)
            if n and s.get("posts_per_week"):
                s["valid_per_week"] = round(s.get("valid", 0) / n * s["posts_per_week"], 2)
        report = {"summary": summary, "feeds": per_feed,
                  "predictions": [public_row(p, by_id[p["doc"]]) for p in preds]}
        out = common.STATE_DIR / f"probe_newsletters_{utcnow():%Y%m%d_%H%M}.json"
        common.save_json(out, report)
        print_probe(report, out)
        return report
    seeds_by_feed = {s["feed"]: s for s in seeds}
    summary.update(write_rows(
        db, "newsletter", preds, by_id, live=live,
        who=lambda d: forecaster_spec_newsletter(seeds_by_feed[d["seed"]])))
    if live:
        for url, keys in keys_by_feed.items():
            fs = state["feeds"].setdefault(url, {})
            fs["seen"] = remember(fs.get("seen") or [], keys)
            fs["last_run"] = common.now_iso()
            if url in held_back:
                fs.update(etag=None, modified=None)
        common.save_json(state_path, state)
    common.append_jsonl(common.STATE_DIR / "runs.jsonl", summary)
    common.log(f"[newsletters] {json.dumps(summary)}")
    return summary


def forecaster_spec_newsletter(seed: dict) -> dict:
    return {"name": seed["name"], "handle": seed["handle"], "channel_id": seed["channel_id"],
            "platform": store.SOURCES["newsletter"][2],
            "channel_url": seed.get("site") or f"https://{seed['host']}",
            "link_id": seed.get("forecaster_id"),
            # Only a seed marked "person": true may be matched to an existing
            # profile by name; a publication name could belong to anyone.
            "person_name": seed["name"] if seed.get("person") else None}


# ── Bluesky ────────────────────────────────────────────────────────────────
def load_bluesky_seeds(path: Path | None = None) -> list[str]:
    data = json.loads((path or HERE / "seeds_bluesky.json").read_text(encoding="utf-8"))
    return [h.lower().lstrip("@") for h in data.get("handles", [])]


def classify_posts(posts: list[dict], call=None, stats: dict | None = None):
    shaped = [p for p in posts if bsky.call_shaped(p["text"])]
    docs = [bsky.to_doc(p, i) for i, p in enumerate(shaped, 1)]
    preds = extract.find_predictions(docs, call=call, stats=stats)
    return docs, preds


def probe_account(fetcher, actor: str, call=None) -> dict:
    """Read one account's recent posts and count real predictions."""
    prof = bsky.profile(fetcher, actor)
    posts = bsky.author_feed(fetcher, prof["did"] or actor, BSKY_FEED_DEPTH)
    m = {"handle": prof["handle"], "did": prof["did"], "display": prof["display"],
         "followers": prof["followers"], "posts_read": len(posts),
         "last_probed": common.now_iso()}
    why = bsky.looks_automated(prof, posts)
    if why:
        return {**m, "would_promote": False, "decision": why, "valid": 0}
    if prof["followers"] < BSKY_MIN_FOLLOWERS:
        return {**m, "would_promote": False, "valid": 0,
                "decision": f"low_followers({prof['followers']})"}
    stats: dict = {}
    docs, preds = classify_posts(posts, call=call, stats=stats)
    dates = sorted(p["published"] for p in posts if p["published"])
    span_weeks = max((dates[-1] - dates[0]).days / 7.0, 1 / 7) if len(dates) >= 2 else None
    per_week = round(len(preds) / span_weeks, 2) if span_weeks else 0.0
    ok = len(preds) >= BSKY_MIN_VALID and per_week >= BSKY_MIN_PER_WEEK
    by_id = {d["id"]: d for d in docs}
    return {**m, "call_shaped": len(docs), "valid": len(preds), "per_week": per_week,
            "would_promote": ok,
            "decision": "clears_bar" if ok else f"few_predictions({len(preds)}, {per_week}/wk)",
            "sample": [public_row(p, by_id[p["doc"]]) for p in preds[:3]]}


def discover(fetcher, state: dict, known: set[str]) -> list[str]:
    """Search call-shaped posts and return authors not looked at lately."""
    day = utcnow().timetuple().tm_yday
    start = (day * BSKY_QUERIES_PER_RUN) % len(BSKY_QUERIES)
    freq: dict[str, int] = {}
    for i in range(BSKY_QUERIES_PER_RUN):
        q = BSKY_QUERIES[(start + i) % len(BSKY_QUERIES)]
        try:
            posts = bsky.search_posts(fetcher, q)
        except Exception as e:
            common.log(f"[bluesky] search {q!r} failed: {e}")
            continue
        for p in posts:
            if bsky.call_shaped(p["text"]):
                freq[p["did"]] = freq.get(p["did"], 0) + 1
    out = []
    for did, _n in sorted(freq.items(), key=lambda kv: -kv[1]):
        rec = state["accounts"].get(did) or {}
        if did in known or rec.get("status") == "promoted":
            continue
        lp = rec.get("last_probed")
        if lp and (utcnow() - datetime.fromisoformat(lp)).days < BSKY_REPROBE_DAYS:
            continue
        out.append(did)
    return out


def run_bluesky(args, call=None, fetcher=None, db=None) -> dict:
    live, probe = args.live, args.probe
    state_path = common.STATE_DIR / "bluesky_state.json"
    state = common.load_json(state_path, {"accounts": {}})
    accounts = state["accounts"]
    fetcher = fetcher or common.Fetcher()
    summary = {"source": "bluesky", "mode": "probe" if probe else "live" if live else "dry-run",
               "at": common.now_iso()}

    # Seed handles are looked at once, like any other candidate.
    todo = []
    seeded = {r.get("handle") for r in accounts.values()}
    for h in load_bluesky_seeds():
        if h not in seeded:
            todo.append(h)
    if args.discover:
        todo += discover(fetcher, state, known=set())
    # A seed is named by handle and search names the same account by DID, so
    # the handle is resolved first and each account is read once per run.
    probed, done = [], set()
    for actor in todo:
        if len(probed) >= BSKY_MAX_PROBES:
            break
        if actor in done:
            continue
        try:
            did = actor if actor.startswith("did:") else bsky.profile(fetcher, actor)["did"]
            if not did or did in done:
                continue
            done.update((actor, did))
            m = probe_account(fetcher, did, call=call)
        except Exception as e:
            common.log(f"[bluesky] probe {actor} failed: {e}")
            continue
        if not m.get("did"):
            continue
        rec = accounts.setdefault(m["did"], {})
        rec.update({k: v for k, v in m.items() if k != "sample"})
        rec.setdefault("status", "candidate")
        if m["would_promote"] and live:
            rec["status"] = "promoted"
        probed.append(m)
        common.log(f"[bluesky] @{m['handle']}: followers={m['followers']} "
                   f"valid={m.get('valid', 0)} -> {m['decision']}")
        common.save_json(state_path, state)          # a crash never re-probes
    summary.update(probed=len(probed),
                   would_promote=sum(1 for m in probed if m["would_promote"]))
    if probe:
        report = {"summary": summary, "accounts": probed}
        out = common.STATE_DIR / f"probe_bluesky_{utcnow():%Y%m%d_%H%M}.json"
        common.save_json(out, report)
        print(json.dumps(report, indent=1, default=str))
        common.log(f"[bluesky] probe report: {out}")
        return report

    # Ingest: promoted accounts (in a dry run, would-promote ones too).
    posts_all, keys_by_did = [], {}
    for did, rec in accounts.items():
        if not (rec.get("status") == "promoted" or (not live and rec.get("would_promote"))):
            continue
        try:
            posts = bsky.author_feed(fetcher, did, BSKY_INGEST_DEPTH)
        except Exception as e:
            common.log(f"[bluesky] feed @{rec.get('handle')} failed: {e}")
            continue
        seen = set(rec.get("seen") or [])
        keys_by_did[did] = [p["rkey"] for p in posts]
        posts_all += [p for p in posts if p["rkey"] not in seen
                      and not too_old(p["published"], MAX_AGE_DAYS)]
    stats: dict = {}
    docs, preds = classify_posts(posts_all, call=call, stats=stats)
    by_id = {d["id"]: d for d in docs}
    summary.update(accounts=len(keys_by_did), posts_new=len(posts_all),
                   docs_to_model=len(docs), valid=len(preds), **stats)
    summary.update(write_rows(
        db, "bluesky", preds, by_id, live=live,
        who=lambda d: {"name": d["author"], "handle": d["handle"], "channel_id": d["did"],
                       "platform": store.SOURCES["bluesky"][2],
                       "channel_url": f"https://bsky.app/profile/{d['did']}",
                       "link_id": (accounts.get(d["did"]) or {}).get("forecaster_id")}))
    if live:
        for did, keys in keys_by_did.items():
            accounts[did]["seen"] = remember(accounts[did].get("seen") or [], keys)
        common.save_json(state_path, state)
    common.append_jsonl(common.STATE_DIR / "runs.jsonl", summary)
    common.log(f"[bluesky] {json.dumps(summary)}")
    return summary


# ── shared: rows ───────────────────────────────────────────────────────────
def public_row(pred: dict, doc: dict) -> dict:
    return {"ticker": pred["ticker"], "direction": pred["direction"],
            "target_price": pred["target_price"], "horizon_days": pred["horizon_days"],
            "quote": pred["quote"], "author": doc.get("author"),
            "published": doc["published"].date().isoformat() if doc.get("published") else None,
            "url": doc.get("url")}


def write_rows(db, source: str, preds: list[dict], docs_by_id: dict, *, live: bool, who) -> dict:
    """Check each accepted prediction against the database and insert it
    (live) or print it (dry run). Commits per document."""
    counts = {"inserted": 0, "would_insert": 0, "duplicates": 0,
              "unknown_ticker": 0, "new_forecasters": 0}
    if not preds:
        return counts
    db = db or store.db_session()
    if live and not store.db_size_ok(db):
        common.log(f"[{source}] database is over the size guard; nothing inserted")
        return {**counts, "stopped": "db_size_guard"}
    last_doc = None
    for p in sorted(preds, key=lambda x: x["doc"]):
        doc = docs_by_id[p["doc"]]
        if last_doc is not None and doc["id"] != last_doc and live:
            db.commit()
        last_doc = doc["id"]
        if not store.ticker_known(db, p["ticker"], extract.CRYPTO):
            counts["unknown_ticker"] += 1
            continue
        spec = who(doc)
        f = store.find_forecaster(db, channel_id=spec["channel_id"], handle=spec["handle"],
                                  link_id=spec.get("link_id"),
                                  person_name=spec.get("person_name"))
        dup = store.exists(db, source, doc["key"], p["ticker"], f.id if f else None,
                           p["direction"], doc["published"])
        if dup:
            counts["duplicates"] += 1
            continue
        row = public_row(p, doc)
        if not live:
            counts["would_insert"] += 1
            print("WOULD INSERT " + json.dumps(row, ensure_ascii=False))
            continue
        if f is None:
            f = store.create_forecaster(db, name=spec["name"], handle=spec["handle"],
                                        channel_id=spec["channel_id"],
                                        platform=spec["platform"],
                                        channel_url=spec["channel_url"])
            counts["new_forecasters"] += 1
        store.insert_prediction(db, source=source, forecaster_id=f.id, pred=p, doc=doc)
        db.flush()
        counts["inserted"] += 1
    if live:
        db.commit()
    return counts


def print_probe(report: dict, path: Path) -> None:
    print(f"\n{'feed':44s} {'posts/wk':>8s} {'read':>5s} {'valid':>5s} {'valid/wk':>8s}  status")
    for url, s in sorted(report["feeds"].items(), key=lambda kv: -kv[1].get("valid", 0)):
        print(f"{url[8:52]:44s} {s.get('posts_per_week', 0):>8} {s.get('to_model', 0):>5} "
              f"{s.get('valid', 0):>5} {s.get('valid_per_week', 0):>8}  {s.get('status')}")
    print("\n" + json.dumps(report["summary"], indent=1))
    for r in report["predictions"]:
        print("  " + json.dumps(r, ensure_ascii=False))
    print(f"\nreport saved: {path}")


def run_report(args) -> None:
    cutoff = (utcnow() - timedelta(days=args.days)).isoformat()
    def recent(name):
        p = common.STATE_DIR / name
        if not p.exists():
            return []
        rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        return [r for r in rows if r.get("at", "") >= cutoff]
    runs, usage = recent("runs.jsonl"), recent("usage.jsonl")
    for src in ("newsletter", "bluesky"):
        rs = [r for r in runs if r.get("source") == src]
        print(f"{src}: {len(rs)} runs, {sum(r.get('docs_to_model', 0) for r in rs)} items read "
              f"by the model, {sum(r.get('valid', 0) for r in rs)} accepted, "
              f"{sum(r.get('inserted', 0) for r in rs)} inserted")
    tok = sum(u.get("input_tokens", 0) + u.get("cache_read_tokens", 0)
              + u.get("cache_write_tokens", 0) + u.get("output_tokens", 0) for u in usage)
    print(f"model calls: {len(usage)}, tokens: {tok:,}, "
          f"API-equivalent ${sum(u.get('api_equiv_usd', 0) for u in usage):.2f} "
          f"(not billed on the subscription)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("newsletters", "bluesky"):
        p = sub.add_parser(name)
        p.add_argument("--probe", action="store_true", help="measure yield, no database")
        p.add_argument("--live", action="store_true", help="insert (needs the switch on)")
        if name == "newsletters":
            p.add_argument("--only", help="only feeds whose URL contains this text")
            p.add_argument("--max-items", type=int, default=8, help="newest items per feed")
        else:
            p.add_argument("--discover", action="store_true", help="look for new accounts")
    f = sub.add_parser("forget")
    f.add_argument("--forecaster-id", type=int, required=True)
    f.add_argument("--commit", action="store_true")
    r = sub.add_parser("report")
    r.add_argument("--days", type=int, default=7)
    args = ap.parse_args(argv)

    if args.cmd == "report":
        run_report(args)
        return 0
    if args.cmd == "forget":
        n = store.forget(store.db_session(), forecaster_id=args.forecaster_id, commit=args.commit)
        print(f"{n} rows {'blanked and hidden' if args.commit else 'would be blanked and hidden (dry run)'}")
        return 0
    if args.probe and args.live:
        ap.error("--probe and --live cannot be combined")
    if not extract.judge_prompt_ok():
        raise SystemExit("judge_v2_guideline.md differs from the evaluated prompt; refusing to run")
    switch = "newsletter_scout" if args.cmd == "newsletters" else "bluesky_scout"
    if args.live and not common.flag_enabled(switch):
        common.log(f"[{args.cmd}] switch is OFF; refusing --live. Turn on with: "
                   f"echo 1 > {common.FLAG_DIR}/.{switch}_enabled")
        return 0
    if args.live and args.cmd == "bluesky" and not os.environ.get("FREE_SOURCES_CONTACT", "").strip():
        # Bluesky's developer guidelines ask for a monitored contact address.
        common.log("[bluesky] FREE_SOURCES_CONTACT is not set; refusing --live")
        return 0
    (run_newsletters if args.cmd == "newsletters" else run_bluesky)(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())

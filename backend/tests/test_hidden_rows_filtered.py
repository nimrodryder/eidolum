"""Guard: hidden prediction rows must not show or count on public endpoints.

2026-12-23: rows hidden by the judge and the quality flags still showed on
the analyst list and search (a fallback count over every row), on stock
page counts, on call detail and evidence pages, in latest-quote and a few
older endpoints. The user-visibility rule lives in one place:

  routers/_prediction_filters.hedged_filter_sql   (every hide flag, plus
                                                   YouTube rows with no
                                                   video second)
  services/prediction_visibility.visible_where_sql / visible_clause /
                                 stock_record_filter_sql

This test scans every SQL string that reads FROM predictions in routers/
and services/. A query passes when its SQL uses one of those helpers
(directly, or through a module-level constant built from one). Queries
that do not are listed in KNOWN_UNFILTERED per file: admin pages, the
sealed-record pages (which show what was sealed on purpose), and sites
that build their WHERE clause in a variable this scan cannot follow.
The count per file may only go DOWN. A new public query without the rule
fails here; if it is truly not public, add it to the list with a reason.
"""
import os
import re
import sys
import pathlib

BACKEND = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

FULL_MARKERS = (
    "hedged_filter_sql",
    "visible_where_sql",
    "visible_clause",
    "stock_record_filter_sql",
    "_visible(",
)
YT_ONLY = ("yt_visible_filter", "YT_VISIBLE_FILTER_SQL")

# file -> (max unfiltered queries, reason). Reviewed 2026-12-23.
KNOWN_UNFILTERED = {
    "routers/admin.py": (6, "admin only, needs every row"),
    "routers/admin_panel.py": (4, "admin only, needs every row"),
    "routers/record_lock.py": (3, "sealed record pages show what was sealed; Nimrod to decide"),
    "services/record_lock.py": (1, "sealing reads every row by design"),
    "routers/community.py": (1, "distinct sector names only, no call shown"),
    "routers/forecasters.py": (4, "WHERE built in base_where/{where} from the helpers"),
    "routers/leaderboard.py": (5, "WHERE built in where_sql/cnt_where/{hedged} from the helpers"),
    "routers/simple_views.py": (4, "uses _VISIBLE built from the helpers on a later line"),
    "routers/themes.py": (1, "uses _VISIBLE_PRED built from the helpers"),
    "services/dormancy.py": (1, "activity date only, follows the stats refresh rule"),
    "services/forecaster_compare.py": (2, "WHERE passed in by the caller"),
    "services/position_matcher.py": (1, "internal matching job"),
    "services/price_bars_check.py": (1, "internal daily health check: every scored call, hidden ones too"),
    "services/wallst_copies.py": (1, "intake copy check must see every row, hidden ones too"),
    "services/sector_filter.py": (1, "distinct sector names only"),
    "services/split_guard.py": (1, "scorer side: re-checks the calls it held itself (pending, deferred)"),
    "services/ticker_ranking.py": (1, "WHERE passed in by the caller"),
    "services/whole_record.py": (1, "WHERE passed in by the caller"),
}


def _helper_names(src, markers):
    names = set()
    for m in re.finditer(r"^\s*(_?[A-Za-z]\w*)\s*=\s*(.+)$", src, re.M):
        if any(k in m.group(2) for k in markers):
            names.add(m.group(1))
    return names


def _segments(src):
    for m in re.finditer(r"FROM\s+predictions\b", src):
        s = src.rfind('"""', 0, m.start())
        e = src.find('"""', m.end())
        if s == -1 or e == -1 or e - s > 6000:
            s, e = max(m.start() - 800, 0), m.end() + 800
        yield src.count("\n", 0, m.start()) + 1, src[max(s - 300, 0):e + 300]


def _filtered(seg, names):
    if any(k in seg for k in FULL_MARKERS):
        return True
    return any(re.search(r"\b" + re.escape(n) + r"\b", seg) for n in names)


def unfiltered_by_file():
    out = {}
    for sub in ("routers", "services"):
        for path in sorted((BACKEND / sub).rglob("*.py")):
            src = path.read_text()
            names = _helper_names(src, FULL_MARKERS)
            rel = str(path.relative_to(BACKEND))
            for line, seg in _segments(src):
                if not _filtered(seg, names):
                    out.setdefault(rel, []).append(line)
    return out


def test_no_new_unfiltered_prediction_queries():
    found = unfiltered_by_file()
    problems = []
    for rel, lines in found.items():
        allowed = KNOWN_UNFILTERED.get(rel, (0, ""))[0]
        if len(lines) > allowed:
            problems.append(f"{rel}: {len(lines)} queries without the visibility rule "
                            f"(allowed {allowed}), lines {lines}")
    assert not problems, "\n".join(problems)


def test_known_list_is_not_stale():
    """When a listed query gets the rule, lower its number so the list keeps biting."""
    found = unfiltered_by_file()
    stale = [f"{rel}: listed {n}, found {len(found.get(rel, []))}"
             for rel, (n, _) in KNOWN_UNFILTERED.items()
             if len(found.get(rel, [])) < n]
    assert not stale, "\n".join(stale)


def test_visibility_rule_covers_every_hide_flag():
    from services.prediction_visibility import visible_where_sql
    sql = visible_where_sql("p")
    for flag in ("is_reported_speech", "is_ambiguous_symbol", "is_weak_basket_call",
                 "is_holding_disclosure", "is_no_claim", "is_no_gradeable_claim",
                 "source_timestamp_seconds IS NULL", "conviction_level"):
        assert flag in sql, flag
    assert "'insider', 'congress'" in sql
    assert "'insider', 'congress'" not in visible_where_sql("p", include_alt_sources=True)


def test_hedged_helper_hides_youtube_rows_without_video_second():
    from routers._prediction_filters import hedged_filter_sql
    assert "p.source_timestamp_seconds IS NULL" in hedged_filter_sql("p")


def _func_source(rel, func_name):
    src = (BACKEND / rel).read_text()
    m = re.search(r"^def " + func_name + r"\(.*?(?=^def |\Z)", src, re.M | re.S)
    assert m, f"{func_name} not found in {rel}"
    return m.group(0)


def test_endpoints_that_leaked_now_use_the_rule():
    cases = [
        ("routers/analysts.py", "list_analysts"),
        ("routers/analysts.py", "analyst_predictions"),
        ("routers/prediction_detail.py", "get_prediction_detail"),
        ("routers/prediction_detail.py", "get_prediction_evidence"),
        ("routers/leaderboard.py", "get_latest_quote"),
        ("routers/contrarian.py", "_build_signals"),
        ("routers/inverse.py", None),
        ("routers/power_rankings.py", None),
    ]
    for rel, fn in cases:
        body = (BACKEND / rel).read_text() if fn is None else _func_source(rel, fn)
        assert any(k in body for k in ("visible_clause", "visible_where_sql", "_VIS")), (rel, fn)


def test_rechecked_calls_get_no_13_week_row():
    """Labelled "being re-checked" rows must count on no board and in no
    "proven" verdict; every board reads the 13-week table, so the refresh
    job is the one place that keeps them out."""
    src = (BACKEND / "jobs/refresh_alpha_13w.py").read_text()
    assert "evaluation_deferred_reason, '') LIKE 'rechecking%'" in src


def test_rechecked_calls_get_no_vote_in_investor_picks():
    src = (BACKEND / "jobs/investor_picks_job.py").read_text()
    assert "not_rechecking_sql('p')" in src
    from services.prediction_visibility import not_rechecking_sql
    assert "LIKE 'rechecking%'" in not_rechecking_sql("p")


# 2026-12-25: ORM chains and jobs the SQL-string scan above does not reach.
# Each one counted or mailed hidden rows: per-forecaster cached stats (run
# after every evaluation, so the nightly filtered refresh was undone until
# the next night), the hot/cold streak and overall stats behind power
# rankings / newsletter / bet-against, the follower alert email, the weekly
# digest's best and worst calls, the newsletter's recent calls, the new-call
# notification, the hourly rank snapshot and the accuracy-history chart.
ORM_AND_JOB_CASES = [
    ("utils/__init__.py", "compute_forecaster_stats"),
    ("utils/__init__.py", "compute_streak"),
    ("utils/__init__.py", "recalculate_forecaster_stats"),
    ("jobs/leaderboard_refresh.py", "run_leaderboard_refresh"),
    ("routers/follows.py", "trigger_alerts"),
    ("routers/power_rankings.py", "_compute_rankings"),
    ("routers/analysts.py", "analyst_accuracy_history"),
    ("jobs/weekly_digest.py", "_gather_site_digest"),
    ("jobs/newsletter.py", "run_newsletter"),
    ("jobs/analyst_notifications.py", "run_analyst_notifications"),
]


def _prediction_query_chains(body):
    """Each db.query(Prediction) chain up to its .all()/.first()/.count()."""
    for m in re.finditer(r"db\.query\(Prediction\)", body):
        end = re.search(r"\.(all|first|count|one|scalar)\(\)", body[m.end():])
        yield body[m.start(): m.end() + (end.end() if end else 600)]


def test_orm_queries_and_jobs_use_the_rule():
    for rel, fn in ORM_AND_JOB_CASES:
        body = _func_source(rel, fn)
        chains = list(_prediction_query_chains(body))
        # Triple-quoted SQL and one-line "SELECT ..." strings alike.
        sqls = [a or b for a, b in re.findall(r'"""(.*?)"""|"(SELECT [^"\n]*)"', body, re.S)]
        sqls = [s for s in sqls if re.search(r"FROM\s+predictions", s, re.I)]
        assert chains or sqls, (rel, fn, "no query on predictions found")
        for c in chains:
            assert "visible_clause(" in c, (rel, fn, c[:120])
        for s in sqls:
            assert "{vis" in s or "visible_where_sql" in s, (rel, fn, s[:120])


def test_cached_stats_keep_the_nightly_rows():
    """The per-forecaster recount must count the same rows as the nightly
    refresh_all_forecaster_stats: every hide flag, the YouTube-second rule
    with stored-transcript calls kept, no insider/congress rows."""
    body = _func_source("utils/__init__.py", "recalculate_forecaster_stats")
    assert "visible_clause()" in body
    assert "youtube_haiku_v1" not in body      # older, stricter YouTube rule: totals flip-flopped
    nightly = _func_source("jobs/historical_evaluator.py", "_refresh_all_forecaster_stats_unlocked")  # body behind the one-at-a-time guard
    assert "alt_source_exclusion_sql" in nightly and "YT_VISIBLE_FILTER_SQL" in nightly


def test_visible_clause_compiles_into_an_orm_query():
    from sqlalchemy import select
    from models import Prediction
    from services.prediction_visibility import visible_clause
    sql = str(select(Prediction.id).where(visible_clause()))
    assert "predictions.is_no_gradeable_claim" in sql
    assert "'insider', 'congress'" in sql

"""Shared filters for prediction queries.

This module exposes THREE filters with very different policies. Mixing
them up was a bug — `not_excluded_filter` and `non_qwen_filter` were
treated as user-visibility filters until 2026-05-27 and quietly hid
hundreds of thousands of legitimate Wall St rating rows from every
user-facing surface. The distinction now:

  yt_visible_filter   — USER VISIBILITY. Hides legacy YouTube rows
                        whose source_timestamp_seconds never got
                        resolved by the backfill worker. Apply on
                        every user-facing query.

  not_excluded_filter — TRAINING-DATA ONLY. The audit that sets
                        excluded_from_training=TRUE (ship_12_audit.py
                        v12.3, sonnet_rules_v2_mis quarantine, etc.)
                        is meant to keep the fine-tune loader from
                        seeing rows with synthetic/blanket-stamped
                        fields. The flagged rows are still real
                        predictions with real outcomes and SHOULD
                        appear in user-facing leaderboards, feeds,
                        and stats. Apply only inside training-data
                        loaders. No such loader currently lives in
                        this repo, so this helper currently has no
                        callers.

  non_qwen_filter     — TRAINING-DATA ONLY. Same rationale: the Qwen
                        LoRA rows from the 2026-04-19 audit phase
                        should be excluded from fine-tune training,
                        not from user views. The 192 scored Qwen
                        predictions are real and should count. Apply
                        only inside training-data loaders.

Historical note: the 2026-04-18 policy block at the top of this file
previously said "every user-facing query" pairs all three filters.
That was the bug — only yt_visible_filter belonged in that bucket.
"""
from __future__ import annotations


# Calls kept on the site but left out of every score: evaluation_deferred=TRUE
# with one of these reasons (the speaker gave no date / the number is a fair
# value). outcome is 'unresolved', so accuracy (hit/near/miss only) skips them;
# the 13-week table drops them in refresh_alpha_13w; the site labels them
# "No date given, not scored" / "Fair value, not scored".
UNSCORED_REASONS = ("no_date", "fair_value")


def unscored_sql(alias: str = "p") -> str:
    reasons = ", ".join(f"'{r}'" for r in UNSCORED_REASONS)
    return (f"({alias}.evaluation_deferred IS TRUE AND "
            f"{alias}.evaluation_deferred_reason IN ({reasons}))")


def yt_visible_filter(alias: str = "p") -> str:
    """Return a SQL fragment that excludes legacy YouTube predictions
    with NULL source_timestamp_seconds. Safe to paste into any WHERE
    clause with a leading ``AND``.

    Shape:
        NOT (<alias>.source_type = 'youtube'
             AND <alias>.source_timestamp_seconds IS NULL)

    Non-YouTube rows pass regardless. YouTube rows with a real
    timestamp pass. YouTube rows with NULL timestamp are excluded, except
    calls read from a stored transcript (source_timestamp_method
    'stored_text': quote checked word-for-word against video_transcripts;
    the site links to the video itself).
    """
    prefix = f"{alias}." if alias else ""
    return (
        f"NOT ({prefix}source_type = 'youtube' "
        f"AND {prefix}source_timestamp_seconds IS NULL "
        f"AND COALESCE({prefix}source_timestamp_method, '') <> 'stored_text')"
    )


def stock_record_filter_sql(alias: str = "p") -> str:
    """The rows that make up one forecaster's record on one stock, as an
    ``AND``-prefixed fragment: user-visible (yt_visible_filter) and not
    hedged / reported speech / ambiguous / weak basket / no gradeable claim
    / insider or congress (hedged_filter_sql).

    The stock page's "who was right most" ranking, each ranked forecaster's
    newest call there, and /forecaster/{id}/on-ticker/{ticker} all use this,
    so a forecaster's count on a stock is the same number everywhere
    (2026-12-20: the PLTR ranking counted 8 Meet Kevin calls with no video
    timestamp that his on-ticker record, rightly, did not).
    """
    from routers._prediction_filters import hedged_filter_sql
    return f" AND {yt_visible_filter(alias)}" + hedged_filter_sql(alias)


def visible_where_sql(alias: str = "p", include_alt_sources: bool = False) -> str:
    """The full user-visibility rule as a standalone WHERE expression (no
    leading ``AND``): yt_visible_filter plus every hide flag in
    hedged_filter_sql. Use it where a query has no other condition, or in
    an ORM ``.filter(text(...))`` with ``alias="predictions"``.

    2026-12-23: several list, count and detail endpoints filtered only some
    of the hide flags (or none), so rows hidden by the judge still showed
    or counted there. Every user-facing query must use this rule, or
    stock_record_filter_sql, which is the same rule with a leading AND.
    """
    from routers._prediction_filters import hedged_filter_sql
    return f"({yt_visible_filter(alias)}{hedged_filter_sql(alias, include_alt_sources)})"


def visible_clause(include_alt_sources: bool = False):
    """ORM form of visible_where_sql for ``db.query(Prediction)`` chains."""
    from sqlalchemy import text as sql_text
    return sql_text(visible_where_sql("predictions", include_alt_sources))


def not_excluded_filter(alias: str = "p") -> str:
    """TRAINING-DATA ONLY. Drop rows flagged `excluded_from_training`.

    Ship #12 (v12.3 invented_timeframe + later sonnet_rules_v2_mis
    quarantine, screencast_cull, etc.) flags rows so the fine-tune
    loader doesn't see synthetic-template or quality-suspect inputs.
    The flagged rows are still real predictions with real outcomes
    and MUST appear on user-facing leaderboards, feeds, and stats —
    do NOT use this filter in user-facing queries.

    Shape:
        COALESCE(<alias>.excluded_from_training, FALSE) = FALSE
    """
    prefix = f"{alias}." if alias else ""
    return f"COALESCE({prefix}excluded_from_training, FALSE) = FALSE"


def non_qwen_filter(alias: str = "p") -> str:
    """TRAINING-DATA ONLY. Drop YouTube rows generated by Qwen LoRA.

    Originated in the 2026-04-19 Haiku-vs-Qwen audit phase: Qwen rows
    were kept out of fine-tune corpora until the per-model accuracy
    audit completed. They are otherwise valid predictions and should
    appear on user surfaces — do NOT use this filter in user-facing
    queries.

    Shape:
        COALESCE(<alias>.generating_model, '') != 'qwen_lora_v1'
    """
    prefix = f"{alias}." if alias else ""
    return f"COALESCE({prefix}generating_model, '') != 'qwen_lora_v1'"


# Bare-table forms for queries that don't use an alias
YT_VISIBLE_FILTER_SQL = yt_visible_filter("")
NON_QWEN_FILTER_SQL = non_qwen_filter("")
NOT_EXCLUDED_FILTER_SQL = not_excluded_filter("")


def not_rechecking_sql(alias: str = "p") -> str:
    """True for rows that may count toward a score or a pick.

    Rows labelled "being re-checked" (evaluation_deferred with a reason that
    starts "rechecking") stay visible with their badge, but count nowhere:
    no 13-week row (jobs/refresh_alpha_13w.py) and no vote in investor picks.
    """
    a = alias
    return (f"NOT (COALESCE({a}.evaluation_deferred, FALSE) "
            f"AND COALESCE({a}.evaluation_deferred_reason, '') LIKE 'rechecking%')")

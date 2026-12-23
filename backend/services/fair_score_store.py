"""Storage side of the fair forecast score (DRAFT, OFF).

The arithmetic lives in services/fair_score.py; this module only checks the
switch + schema and writes rows to prediction_fair_score
(migrations/0029_fair_score_fields.sql). Every function is a no-op that never
raises when the switch is off or the table is missing, so the live evaluator
behaves exactly as before.
"""
from __future__ import annotations

from sqlalchemy import text as sql_text

from services.fair_score import RULE_VERSION, FairScore

FAIR_TABLE = "prediction_fair_score"


def _schema_ready(db) -> bool:
    try:
        n = db.execute(sql_text(
            "SELECT COUNT(*) FROM information_schema.columns "
            "WHERE (table_name IN ('prediction_fair_score', 'prediction_no_date_check') "
            "       AND column_name = 'prediction_id') "
            "   OR (table_name = 'predictions' AND column_name IN ('target_low', 'target_high'))"
        )).scalar()
        return int(n or 0) >= 4
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return False


def fair_store_ready(db) -> bool:
    """True only when FAIR_SCORE_STORE is 'true' AND the migration has run."""
    try:
        from feature_flags import is_fair_score_store_enabled
        if not is_fair_score_store_enabled(db):
            return False
    except Exception:
        return False
    return _schema_ready(db)


def load_fair_inputs(db, ids) -> dict:
    """{prediction_id: (target_low, target_high, timeframe_source)} for the
    calls that carry a range or a timeframe_source (the latter marks calls
    whose window the classifier filled in: the speaker gave no date)."""
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    try:
        rows = db.execute(sql_text(
            "SELECT id, target_low, target_high, timeframe_source FROM predictions "
            "WHERE id = ANY(:ids) AND (target_low IS NOT NULL OR target_high IS NOT NULL "
            "                          OR timeframe_source IS NOT NULL)"
        ), {"ids": ids}).fetchall()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return {}
    return {r[0]: (float(r[1]) if r[1] is not None else None,
                   float(r[2]) if r[2] is not None else None,
                   r[3]) for r in rows}


def write_fair_scores(db, rows) -> int:
    """rows: iterable of (prediction_id, FairScore, touched_target_on or None).
    Upsert into prediction_fair_score. Caller commits."""
    n = 0
    for pid, sc, touched in rows:
        if not isinstance(sc, FairScore):
            continue
        db.execute(sql_text(f"""
            INSERT INTO {FAIR_TABLE}
              (prediction_id, rule_version, kind, on_table, won, share_of_way, bold,
               direction_right, hype, held_reason, touched_target_on, scored_at)
            VALUES (:id, :v, :k, :t, :w, :s, :b, :dr, :h, :hr, :tt, NOW())
            ON CONFLICT (prediction_id) DO UPDATE SET
              rule_version = EXCLUDED.rule_version, kind = EXCLUDED.kind,
              on_table = EXCLUDED.on_table, won = EXCLUDED.won,
              share_of_way = EXCLUDED.share_of_way, bold = EXCLUDED.bold,
              direction_right = EXCLUDED.direction_right, hype = EXCLUDED.hype,
              held_reason = EXCLUDED.held_reason,
              touched_target_on = EXCLUDED.touched_target_on, scored_at = NOW()
        """), {
            "id": int(pid), "v": RULE_VERSION, "k": sc.kind,
            "t": round(sc.on_table, 4), "w": round(sc.won, 4),
            "s": None if sc.share_of_way is None else round(sc.share_of_way, 4),
            "b": round(sc.bold, 4), "dr": sc.direction_right, "h": bool(sc.hype),
            "hr": sc.held_reason, "tt": touched,
        })
        n += 1
    return n


NO_DATE_TABLE = "prediction_no_date_check"


def write_no_date_checks(db, rows) -> int:
    """rows: iterable of (prediction_id, NoDateCheck). Upsert; a row that is
    already 'checked' is final and never rewritten. Caller commits."""
    from services.fair_score import NoDateCheck
    n = 0
    for pid, c in rows:
        if not isinstance(c, NoDateCheck):
            continue
        db.execute(sql_text(f"""
            INSERT INTO {NO_DATE_TABLE}
              (prediction_id, state, checked_on, price_said, price_then, share_of_way,
               reached, moved_away, stock_return_pct, index_return_pct, held_reason, updated_at)
            VALUES (:id, :st, :co, :ps, :pt, :sw, :r, :ma, :sr, :ir, :hr, NOW())
            ON CONFLICT (prediction_id) DO UPDATE SET
              state = EXCLUDED.state, checked_on = EXCLUDED.checked_on,
              price_said = EXCLUDED.price_said, price_then = EXCLUDED.price_then,
              share_of_way = EXCLUDED.share_of_way, reached = EXCLUDED.reached,
              moved_away = EXCLUDED.moved_away, stock_return_pct = EXCLUDED.stock_return_pct,
              index_return_pct = EXCLUDED.index_return_pct, held_reason = EXCLUDED.held_reason,
              updated_at = NOW()
            WHERE {NO_DATE_TABLE}.state <> 'checked'
        """), {
            "id": int(pid), "st": c.state, "co": c.checked_on, "ps": c.price_said,
            "pt": c.price_then,
            "sw": None if c.share_of_way is None else round(c.share_of_way, 4),
            "r": c.reached, "ma": c.moved_away,
            "sr": None if c.stock_return_pct is None else round(c.stock_return_pct, 4),
            "ir": None if c.index_return_pct is None else round(c.index_return_pct, 4),
            "hr": c.held_reason,
        })
        n += 1
    return n


__all__ = ["FAIR_TABLE", "NO_DATE_TABLE", "fair_store_ready", "load_fair_inputs",
           "write_fair_scores", "write_no_date_checks"]

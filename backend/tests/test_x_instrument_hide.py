"""Row rules of scripts/x_instrument_hide_2026_12_26.py (no database)."""
import importlib.util
import os

_P = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                  "scripts", "x_instrument_hide_2026_12_26.py")
_spec = importlib.util.spec_from_file_location("x_instrument_hide", _P)
xh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(xh)


def _row(i, ticker, quote, entry, outcome="hit", target=None, deferred=False, reason=None):
    return {"id": i, "ticker": ticker, "forecaster_id": 1, "forecaster": "a", "prediction_date": None,
            "created_at": None, "target_price": target, "entry_price": entry, "outcome": outcome,
            "is_ambiguous_symbol": False, "evaluation_deferred": deferred,
            "evaluation_deferred_reason": reason, "source_url": "", "quote": quote, "visible": True}


FET = "$FET breaking out, this AI token heads to $0.85 next, crypto season"


def test_scored_coin_row_is_hidden_and_unscored():
    ch, no_price, skipped = xh.classify([_row(1, "FET", FET, 21.5, "miss", target=0.85)])
    assert len(ch) == 1 and not no_price and not skipped
    assert ch[0]["after"] == {"is_ambiguous_symbol": True, "evaluation_deferred": True,
                              "evaluation_deferred_reason": "other_instrument", "outcome": "unresolved"}
    assert ch[0]["before"]["outcome"] == "miss"


def test_pending_row_keeps_its_outcome():
    ch, _, _ = xh.classify([_row(2, "FET", FET, 21.5, "pending", target=0.85)])
    assert ch[0]["after"]["outcome"] == "pending" and ch[0]["after"]["evaluation_deferred"] is True


def test_no_stock_price_is_listed_not_changed():
    ch, no_price, _ = xh.classify([_row(3, "FET", FET, None, "pending", target=0.85)])
    assert not ch and len(no_price) == 1


def test_other_deferral_is_skipped():
    ch, _, skipped = xh.classify([_row(4, "FET", FET, 21.5, "hit", target=0.85,
                                       deferred=True, reason="rechecking_split")])
    assert not ch and len(skipped) == 1


def test_stock_and_coin_list_rows_untouched():
    rows = [_row(5, "NVDA", "$NVDA to $220 by summer, strong data center demand", 180.0, "hit", target=220),
            _row(6, "BTC", "BTC to 150k this cycle, crypto bull", 95000.0, "hit", target=150000)]
    ch, no_price, skipped = xh.classify(rows)
    assert not ch and not no_price and not skipped


def test_hard_max_is_set():
    assert 0 < xh.HARD_MAX <= 300


def test_coin_list_loaded():
    assert len(xh._gate._COIN_LIST) >= 20 and "BTC" in xh._gate._COIN_LIST

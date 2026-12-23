"""One Wall St action, one row: rules of services/wallst_copies.py (2026-12-23)."""
from datetime import date

from services import wallst_copies as wc


def row(i, t="NFLX", d="2015-03-02", feed="fmp_grades", fid=7, direction="bullish",
        ctx="Goldman Sachs: Bullish \u2014 Upgraded to Buy on {t}.", target=None, outcome="hit"):
    return {"id": i, "forecaster_id": fid, "ticker": t, "direction": direction,
            "prediction_date": date.fromisoformat(d), "context": ctx.format(t=t), "target_price": target,
            "verified_by": feed, "outcome": outcome}


def test_action_key_reads_the_words_between_colon_and_on():
    assert wc.action_key("Goldman Sachs: Bullish \u2014 Upgraded to Buy on NFLX. Target: $400.00") == \
        "bullish - upgraded to buy"
    assert wc.action_key(None) == ""


def test_listing_tickers():
    assert wc.is_listing_ticker("NFC.DE") and wc.is_listing_ticker("0R2V.L")
    assert not wc.is_listing_ticker("BRK.B") and not wc.is_listing_ticker("NFLX")


def test_copies_a_few_days_apart_are_one_action_and_benzinga_stays():
    rows = [row(1, d="2015-03-03"), row(2, d="2015-03-02", feed="massive_benzinga"), row(3, d="2015-03-05")]
    cl = wc.find_same_action_clusters(rows)
    assert len(cl) == 1 and [r["id"] for r in cl[0]] == [2, 1, 3]


def test_keeper_never_depends_on_the_verdict():
    a = [row(1, outcome="miss"), row(2, d="2015-03-03", outcome="hit")]
    b = [row(1, outcome="hit"), row(2, d="2015-03-03", outcome="miss")]
    assert wc.plan_copies(a, {}) == wc.plan_copies(b, {}) == {2: {"kept_id": 1, "rule": "same_action"}}


def test_dates_are_chained_but_a_gap_starts_a_new_action():
    rows = [row(1, d="2015-03-02"), row(2, d="2015-03-05"), row(3, d="2015-03-20")]
    assert wc.plan_copies(rows, {}) == {2: {"kept_id": 1, "rule": "same_action"}}


def test_different_target_or_action_is_not_a_copy():
    rows = [row(1, target=400), row(2, target=420),
            row(3, ctx="Goldman Sachs: Bullish \u2014 Maintains Buy rating on {t}.")]
    assert wc.plan_copies(rows, {}) == {}


def test_listing_copy_is_hidden_and_points_to_the_main_ticker():
    rows = []
    for k, d in enumerate(["2015-03-02", "2016-04-04", "2017-05-01"]):
        rows += [row(10 + k, t="NFLX", d=d), row(20 + k, t="NFC.DE", d=d)]
    m, _ = wc.learn_listing_map(rows)
    assert m == {"NFC.DE": "NFLX"}
    hide = wc.plan_copies(rows, m)
    assert hide == {20: {"kept_id": 10, "rule": "other_listing"}, 21: {"kept_id": 11, "rule": "other_listing"},
                    22: {"kept_id": 12, "rule": "other_listing"}}


def test_an_unmapped_home_listing_stays():
    rows = [row(1, t="SAP.DE", fid=9), row(2, t="SAP.DE", fid=9, d="2016-01-04")]
    assert wc.learn_listing_map(rows)[0] == {} and wc.plan_copies(rows) == {}


def test_a_hidden_row_is_never_a_keeper():
    rows = [row(1, t="NFLX", d="2015-03-02", feed="massive_benzinga"), row(2, t="NFLX", d="2015-03-03"),
            row(3, t="NFC.DE", d="2015-03-03")]
    hide = wc.plan_copies(rows, {"NFC.DE": "NFLX"})
    assert set(hide) == {2, 3} and all(h["kept_id"] == 1 for h in hide.values())


class FakeDB:
    def __init__(self, rows):
        self.rows, self.params = rows, None

    def execute(self, _sql, params):
        self.params = params
        return self

    def fetchall(self):
        return self.rows


def test_gate_blocks_same_action_and_listing_copies(monkeypatch):
    monkeypatch.setattr(wc, "_listing_map_cache", {"NFC.DE": "NFLX"})
    ctx = "Goldman Sachs: Bullish \u2014 Upgraded to Buy on NFC.DE."
    db = FakeDB([("NFLX", "Goldman Sachs: Bullish \u2014 Upgraded to Buy on NFLX.", None)])
    assert wc.copy_reason(db, ticker="nfc.de", forecaster_id=7, direction="bullish",
                          prediction_date=date(2015, 3, 3), context=ctx) == "other_listing"
    assert db.params["t"] == ["NFC.DE", "NFLX"]
    db = FakeDB([("NFLX", "Goldman Sachs: Bullish \u2014 Upgraded to Buy on NFLX.", 400.0)])
    assert wc.copy_reason(db, ticker="NFLX", forecaster_id=7, direction="bullish", prediction_date=date(2015, 3, 3),
                          context="Goldman Sachs: Bullish \u2014 Upgraded to Buy on NFLX.", target_price=400) == "same_action"
    assert wc.copy_reason(db, ticker="NFLX", forecaster_id=7, direction="bullish", prediction_date=date(2015, 3, 3),
                          context="Goldman Sachs: Bullish \u2014 Upgraded to Buy on NFLX.", target_price=450) is None


def test_gate_kill_switch(monkeypatch):
    monkeypatch.setenv("WALLST_COPY_GATE", "off")
    assert wc.copy_reason(FakeDB([("X", "", None)]), ticker="X", forecaster_id=1, direction="bullish",
                          prediction_date=date(2015, 1, 1), context="") is None


def test_duplicate_filter_is_off_until_the_migration_runs(monkeypatch):
    import importlib
    import routers._prediction_filters as pf
    monkeypatch.delenv("HIDE_DUPLICATE_COPIES", raising=False)
    importlib.reload(pf)
    assert "is_duplicate_copy" not in pf.hedged_filter_sql("p")
    monkeypatch.setenv("HIDE_DUPLICATE_COPIES", "on")
    importlib.reload(pf)
    monkeypatch.setattr(pf, "_duplicate_column_ready", lambda: True)
    assert "COALESCE(p.is_duplicate_copy, FALSE) = FALSE" in pf.hedged_filter_sql("p")
    # switched on before the migration: no clause, so no query breaks
    monkeypatch.setattr(pf, "_duplicate_column_ready", lambda: False)
    assert "is_duplicate_copy" not in pf.hedged_filter_sql("p")
    monkeypatch.delenv("HIDE_DUPLICATE_COPIES")
    importlib.reload(pf)


def test_duplicate_column_check_rechecks_a_missing_column(monkeypatch):
    import routers._prediction_filters as pf
    calls = []

    class Insp:
        def get_columns(self, table):
            calls.append(table)
            return [{"name": "id"}]
    import sqlalchemy
    monkeypatch.setattr(sqlalchemy, "inspect", lambda engine: Insp())
    monkeypatch.setitem(pf._DUP_COLUMN, "ok", None)
    assert pf._duplicate_column_ready() is False
    assert pf._duplicate_column_ready() is False      # cached for 5 minutes
    assert len(calls) == 1
    monkeypatch.setitem(pf._DUP_COLUMN, "checked", 0.0)
    assert pf._duplicate_column_ready() is False and len(calls) == 2
    monkeypatch.setitem(pf._DUP_COLUMN, "ok", None)


def test_bulk_day_siblings_do_not_teach_a_wrong_listing():
    # KO.BA matched BOLV in the first dry run: one firm repeated the same
    # action on many stocks the same days, so every KO.BA event had many siblings
    rows = []
    i = 100
    for d in ["2015-01-05", "2015-06-01", "2016-01-04", "2016-06-01"]:
        rows.append(row(i, t="KO.BA", d=d, ctx="MS: Bullish \u2014 Maintains Overweight rating on {t}.")); i += 1
        for t in ("BOLV", "AAA", "BBB"):
            rows.append(row(i, t=t, d=d, ctx="MS: Bullish \u2014 Maintains Overweight rating on {t}.")); i += 1
    assert wc.learn_listing_map(rows)[0] == {}


def test_other_exchange_codes_are_listings_but_share_classes_are_not():
    assert wc.is_listing_ticker("MGIC.TA") and wc.is_listing_ticker("OPK.TA")
    assert not wc.is_listing_ticker("RDS.A") and not wc.is_listing_ticker("BRK.B")


def test_direction_read_from_the_text():
    assert wc.text_directions("Leerink: Bullish \u2014 Started coverage with Outperform rating on NTLA.") == {"bullish"}
    assert wc.direction_contradicts_text("bearish", "Leerink: Bullish \u2014 Started coverage with Outperform rating on NTLA.")
    # sentiment and final rating can differ: either one is accepted
    assert not wc.direction_contradicts_text("bearish", "Argus: Bearish \u2014 Downgraded to Hold on X.")
    assert not wc.direction_contradicts_text("neutral", "Argus: Bearish \u2014 Downgraded to Hold on X.")
    assert wc.text_directions("Firm: Underperform \u2192 Sector Weight") == {"neutral"}
    assert not wc.direction_contradicts_text("bullish", "")

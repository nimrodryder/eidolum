"""Owner's rule (2026-12-23): no YouTube call without the exact sentence from
the transcript; a generated label ("<channel>: Bullish on X") is never a quote."""
from jobs import youtube_classifier as yc

TD = {
    "has_word_level": False,
    "segments": [
        {"text": "so here's my view on Alibaba.", "start_ms": 10_000},
        {"text": "I think BABA gets to 200 by the summer, I really do.", "start_ms": 14_000},
    ],
}


def test_exact_sentence_passes_case_punctuation_and_contractions_aside():
    assert yc._quote_is_verbatim("I think BABA gets to 200 by the summer", TD)
    assert yc._quote_is_verbatim("i think baba gets to 200, by the summer!", TD)
    assert yc._quote_is_verbatim("here is my view on Alibaba", TD)   # here's = here is


def test_label_and_paraphrase_are_not_verbatim():
    assert not yc._quote_is_verbatim("Yossi: Bullish on BABA", TD)
    assert not yc._quote_is_verbatim("BABA will reach 200 by summer", TD)
    assert not yc._quote_is_verbatim("I think BABA gets to 200", None)
    assert not yc._quote_is_verbatim("BABA 200", TD)                    # too short to be a sentence


def test_resolve_returns_nothing_for_a_label_so_the_hard_gate_rejects(monkeypatch):
    monkeypatch.delenv("EXACT_QUOTE_GATE", raising=False)
    stats = {}
    out = yc._resolve_source_timestamp({"verbatim_quote": "Yossi: Bullish on BABA"}, TD, stats)
    assert out == {} and stats["skipped_quote_not_verbatim"] == 1
    assert yc._timestamp_hard_gate_fails(out, {"ticker": "BABA"}, video_id="v", channel_name="c")


def test_gate_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("EXACT_QUOTE_GATE", "0")
    stats = {}
    yc._resolve_source_timestamp({"verbatim_quote": "Yossi: Bullish on BABA"}, TD, stats)
    assert "skipped_quote_not_verbatim" not in stats

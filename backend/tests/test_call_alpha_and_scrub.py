import io

from log_filter import _scrub, _ScrubbingStream
from services.call_alpha import call_alpha


def test_bullish_alpha_is_return_minus_spy():
    assert call_alpha("bullish", 12.0, 10.0) == 2.0


def test_bearish_alpha_is_signed_return_plus_spy():
    # Stock flat, SPY +10, bearish call: stock lagged SPY by 10 -> +10 alpha.
    assert call_alpha("bearish", 0.0, 10.0) == 10.0
    # Stock +15, SPY +10: bear call wrong by 5 vs market.
    assert call_alpha("bearish", -15.0, 10.0) == -5.0


def test_missing_inputs_return_none():
    assert call_alpha("bullish", None, 1.0) is None
    assert call_alpha("bearish", 1.0, None) is None


def test_scrub_youtube_key():
    url = "https://www.googleapis.com/youtube/v3/playlistItems?part=snippet&playlistId=UU1&key=AIzaSyFAKE123&maxResults=50"
    out = _scrub(url)
    assert "AIzaSyFAKE123" not in out
    assert "key=<REDACTED>" in out
    assert "playlistId=UU1" in out and "maxResults=50" in out


def test_scrub_leaves_similar_names_alone():
    assert _scrub("sort_key=abc pageKey=def") == "sort_key=abc pageKey=def"


def test_scrub_existing_forms_still_work():
    assert _scrub("x?apikey=SECRET&a=1") == "x?apikey=<REDACTED>&a=1"


def test_stream_scrubber_scrubs_print_output():
    buf = io.StringIO()
    s = _ScrubbingStream(buf)
    print("Client error for url 'https://x/y?key=AIzaSECRET'", file=s)
    assert "AIzaSECRET" not in buf.getvalue()

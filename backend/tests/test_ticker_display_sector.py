"""Displayed sector names are always one of Eidolum's sectors."""
from services.ticker_display import CRYPTO_SECTOR_LABEL, resolve_ticker_display_sector


def test_raw_sec_label_becomes_sector():
    assert resolve_ticker_display_sector("JBL", "PRINTED CIRCUIT BOARDS") == "Technology"
    assert resolve_ticker_display_sector("JPM", "NATIONAL COMMERCIAL BANKS") == "Financial Services"


def test_sector_names_pass_through():
    for name in ("Technology", "Healthcare", "Energy", "Real Estate", "Utilities"):
        assert resolve_ticker_display_sector("ZZZ", name) == name


def test_unplaceable_or_empty_is_left_out():
    for raw in (None, "", "  ", "Other", "Unknown", "some label nobody can place"):
        assert resolve_ticker_display_sector("ZZZ", raw) is None


def test_crypto():
    assert resolve_ticker_display_sector("BTC", "Technology") == CRYPTO_SECTOR_LABEL
    assert resolve_ticker_display_sector("ZZZ", "Crypto") == CRYPTO_SECTOR_LABEL
    assert resolve_ticker_display_sector("ZZZ", "Cryptocurrency") == CRYPTO_SECTOR_LABEL

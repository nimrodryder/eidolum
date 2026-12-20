"""Shared test settings."""

import pytest


@pytest.fixture(autouse=True)
def _no_example_refresh(monkeypatch):
    """The first page refreshes its examples from the live API in the
    background (try_page.py). Tests never reach the network: off here, and
    the tests that need examples fill them explicitly."""
    monkeypatch.setenv("EIDOLUM_TRY_WARM", "off")

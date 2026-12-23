"""The start-up alias merge moves calls but never deletes a forecaster row
(2026-12-23: it deleted alias rows on every API start).

Run with:
    cd backend
    python -m pytest tests/test_forecaster_merge_no_delete.py -q
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite://")

from jobs import news_scraper  # noqa: E402


class _Q:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *a, **k):
        return self

    def first(self):
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows


class _Res:
    def __init__(self, ids):
        self.ids = ids

    def fetchall(self):
        return [(i,) for i in self.ids]


class _DB:
    def __init__(self, moved):
        self.moved = list(moved)
        self.deleted = []
        self.commits = 0
        self.calls = 0

    def query(self, model):
        self.calls += 1
        # first query per canonical name = the main row, then one per alias
        return _Q([SimpleNamespace(id=1, name="Fundstrat")]) if self.calls % 2 else _Q([SimpleNamespace(id=2, name="Fundstrat Global")])

    def execute(self, *a, **k):
        return _Res(self.moved.pop(0) if self.moved else [])

    def delete(self, obj):
        self.deleted.append(obj)

    def commit(self):
        self.commits += 1


def test_moves_calls_and_never_deletes(monkeypatch):
    monkeypatch.setattr(news_scraper, "FORECASTER_ALIASES", {"Fundstrat": ["fundstrat global"]})
    db = _DB([[11, 12]])
    assert news_scraper.merge_duplicate_forecasters(db) == 1
    assert db.deleted == []
    assert db.commits == 1


def test_alias_row_with_no_calls_is_left_alone(monkeypatch):
    monkeypatch.setattr(news_scraper, "FORECASTER_ALIASES", {"Fundstrat": ["fundstrat global"]})
    db = _DB([[]])
    assert news_scraper.merge_duplicate_forecasters(db) == 0
    assert db.deleted == [] and db.commits == 0

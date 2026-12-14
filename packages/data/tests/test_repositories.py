"""SQLAlchemy repository behaviour against a temporary SQLite database."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy.orm import Session, sessionmaker
from support import make_bar

from data.db.base import create_all, create_engine_for, create_session_factory, session_scope
from data.db.repositories import SqlIndexRepository


@pytest.fixture
def factory(tmp_path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine_for(f"sqlite:///{tmp_path / 'test.db'}")
    create_all(engine)
    yield create_session_factory(engine)
    engine.dispose()


def test_index_repository_roundtrip(factory: sessionmaker[Session]) -> None:
    bar = make_bar(date(2024, 1, 2), 1000.0, source="tcbs")
    with session_scope(factory) as session:
        repo = SqlIndexRepository(session)
        assert repo.upsert_many("VNINDEX", [bar]) == 1
        assert repo.upsert_many("VNINDEX", [bar]) == 1  # idempotent
        assert repo.latest_date("VNINDEX") == date(2024, 1, 2)
        assert repo.earliest_date("VNINDEX") == date(2024, 1, 2)
        assert repo.count("VNINDEX") == 1
        rows = repo.get_range("VNINDEX", date(2024, 1, 1), date(2024, 1, 3))
        assert rows[0].close == 1000.0

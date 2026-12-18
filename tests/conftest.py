"""Shared test isolation: every test gets its own throwaway SQLite DB."""

import pytest

from app.features import clear_runtime_overrides


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setenv("QA_AGENT_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    clear_runtime_overrides()
    yield
    clear_runtime_overrides()

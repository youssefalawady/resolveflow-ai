"""Shared fixtures. Database tests run against a throw-away ``*_test`` PostgreSQL database.

The database is chosen so tests can never touch development data:

* ``TEST_DATABASE_URL`` if set;
* otherwise ``DATABASE_URL`` when its database name already ends in ``_test`` (CI);
* otherwise ``DATABASE_URL`` with ``_test`` appended (created on demand).

The schema is rebuilt once per test session by running ``alembic upgrade head`` from zero,
so every run also proves the migrations work.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from resolveflow_api.config import get_settings
from resolveflow_api.main import app
from resolveflow_api.routes.complaints import complaint_clock
from resolveflow_api.seed import SCENARIO_NOW, ScenarioIds, load_scenarios

API_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def synthetic_demo_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Explicit opt-in for fictional seed identities in API tests."""
    monkeypatch.setattr(get_settings(), "allow_unsigned_demo", True)


@pytest.fixture(autouse=True)
def complaints_happen_on_the_scenario_date() -> Iterator[None]:
    """The scenarios have fixed dates, so on the real clock their policy windows would run out."""
    app.dependency_overrides[complaint_clock] = lambda: SCENARIO_NOW
    yield
    app.dependency_overrides.pop(complaint_clock, None)


def _test_database_url() -> str:
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit
    url = make_url(get_settings().database_url)
    database = url.database or "resolveflow"
    if not database.endswith("_test"):
        url = url.set(database=f"{database}_test")
    return url.render_as_string(hide_password=False)


def _require_disposable(url: str) -> None:
    """The schema is dropped, so only a ``*_test`` database is ever acceptable."""
    database = make_url(url).database or ""
    if not database.endswith("_test"):
        raise RuntimeError(f"Refusing to wipe {database!r}: test database names must end in _test.")


async def _recreate_schema(url: str) -> None:
    _require_disposable(url)
    parsed = make_url(url)
    plain = {
        "user": parsed.username,
        "password": parsed.password,
        "host": parsed.host,
        "port": parsed.port or 5432,
    }
    database = parsed.database
    admin = await asyncpg.connect(database="postgres", **plain)
    try:
        exists = await admin.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", database)
        if not exists:
            await admin.execute(f'CREATE DATABASE "{database}"')
    finally:
        await admin.close()
    connection = await asyncpg.connect(database=database, **plain)
    try:
        await connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    finally:
        await connection.close()


@pytest.fixture(scope="session")
def test_database_url() -> Iterator[str]:
    url = _test_database_url()
    try:
        asyncio.run(_recreate_schema(url))
    except (OSError, asyncpg.PostgresError) as error:
        message = f"PostgreSQL test database unavailable: {error}"
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(message)
    environment = {**os.environ, "DATABASE_URL": url}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=API_ROOT,
        env=environment,
        check=True,
        capture_output=True,
    )
    yield url


@pytest_asyncio.fixture
async def db_engine(test_database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(test_database_url, poolclass=NullPool)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def scenarios(db_engine: AsyncEngine) -> dict[str, ScenarioIds]:
    """Reset the test database and load every named scenario."""
    return await load_scenarios(db_engine, "test")

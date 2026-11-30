"""Integration fixtures: a throwaway database on the compose Postgres (NMOS_TEST_ADMIN_URL)."""

from __future__ import annotations

from contextlib import contextmanager

import os
import re
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from nmos_sidecar.api import create_app
from nmos_sidecar.config import Settings
from nmos_sidecar.migrate import apply_migrations

ADMIN_URL = os.environ.get("NMOS_TEST_ADMIN_URL", "postgresql://nmos:nmos@127.0.0.1:5436/postgres")
# CI sets this: an unreachable Postgres there fails the run instead of skipping every database test.
REQUIRE_DB = os.environ.get("NMOS_TEST_REQUIRE_DB") == "1"
TOKEN = "test-token"


def _db_url(name: str) -> str:
    base, _, _ = ADMIN_URL.rpartition("/")
    return f"{base}/{name}"


def connect_admin() -> psycopg.Connection:
    """The admin connection; without Postgres the test skips, or fails when NMOS_TEST_REQUIRE_DB=1."""
    try:
        return psycopg.connect(ADMIN_URL, autocommit=True)
    except psycopg.OperationalError as exc:  # pragma: no cover
        message = f"Postgres not reachable at {ADMIN_URL}: {exc}"
        if REQUIRE_DB:
            pytest.fail(message, pytrace=False)
        pytest.skip(message)


@pytest.fixture(autouse=True)
def _reset_default_normalizer() -> Iterator[None]:
    """Keep process-global normalizer isolated across tests."""
    from nmos_sidecar import normtext

    normtext.use(normtext.DEFAULT_NORMALIZER)
    try:
        yield
    finally:
        normtext.use(normtext.DEFAULT_NORMALIZER)


@pytest.fixture(autouse=True)
def _test_keyword_slice_budget(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Separate recall semantics from shared CI runner CPU scheduling jitter (same pattern as test_age76_scenarios.py).

    Production 25 ms slice cancellation and remainder-budget contracts keep the real KEYWORD_SLICE_MS in
    test_keyword_particles.py, and test_normalized_text.py passes its own explicit lexical_timeout_ms=50.
    """
    if request.path.name != "test_keyword_particles.py":
        from nmos_sidecar import retrieval

        monkeypatch.setattr(retrieval, "KEYWORD_SLICE_MS", 2000)
        if request.path.name != "test_normalized_text.py":
            monkeypatch.setenv("NMOS_LEXICAL_TIMEOUT_MS", "2000")


@pytest.fixture(scope="session")
def _migrated_template() -> Iterator[str]:
    """One migrated template database per test session/worker (Phase 73 W1-4).

    Cloned via PG16 default WAL_LOG template copy (~56 ms vs ~790 ms for 45 SQL migrations).
    A unique name per session keeps parallel workers isolated without template-lock contention.
    """
    name = f"nmos_test_tpl_{uuid.uuid4().hex[:12]}"
    with connect_admin() as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    try:
        apply_migrations(_db_url(name))
        yield name
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def database_url() -> Iterator[str]:
    name = f"nmos_test_{uuid.uuid4().hex[:12]}"
    with connect_admin() as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    url = _db_url(name)
    try:
        yield url
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def database_url_factory(_migrated_template: str) -> Iterator:
    """Create any number of migrated throwaway databases; all dropped afterwards."""
    names: list[str] = []

    def make() -> str:
        name = f"nmos_test_{uuid.uuid4().hex[:12]}"
        with connect_admin() as admin:
            admin.execute(f'CREATE DATABASE "{name}" TEMPLATE "{_migrated_template}"')
        names.append(name)
        return _db_url(name)

    yield make
    if names:
        with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
            for name in names:
                admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def migrated(_migrated_template: str) -> Iterator[str]:
    name = f"nmos_test_{uuid.uuid4().hex[:12]}"
    with connect_admin() as admin:
        admin.execute(f'CREATE DATABASE "{name}" TEMPLATE "{_migrated_template}"')
    url = _db_url(name)
    try:
        yield url
    finally:
        with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@contextmanager
def switched_client(url: str, model: str, **overrides) -> Iterator[TestClient]:
    """A client on another extraction model whose change redid the latest `extract_backfill` turns (PHASE-57 A3: a
    model change found at startup carries on, so a test that wants the new model's reading asks for it)."""
    with make_client(url, **overrides) as c:
        res = c.put("/v1/config", json={"llm_model": model, "on_model_change": {"mode": "recent"}})
        assert res.status_code == 200, res.text
        yield c


def make_client(url: str, embedder=None, **overrides) -> TestClient:
    overrides.setdefault("auth_token", TOKEN)
    settings = Settings(database_url=url, cors_origins=("http://localhost:6101",), **overrides)
    client = TestClient(create_app(settings, embedder=embedder))
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    return client


@pytest.fixture
def client(migrated: str) -> Iterator[TestClient]:
    with make_client(migrated) as c:
        yield c


@pytest.fixture
def db(migrated: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(migrated, row_factory=dict_row, autocommit=True) as conn:
        yield conn


def active_generation(conn: psycopg.Connection, kind: str):
    """The generation the sidecar activated for `kind` (tests run jobs with the matching handler)."""
    from nmos_sidecar.generations import Generation

    row = conn.execute("SELECT * FROM projection_generation WHERE kind = %s ORDER BY activated_at DESC LIMIT 1",
                       (kind,)).fetchone()
    return Generation(kind=row["kind"], model=row["model"], endpoint=row["endpoint"], spec=row["spec"], key=row["key"])


def alias_yes(user):
    """A stand-in alias confirmation (PHASE-29) that says yes, quoting the TARGET sentence with NAME_B."""
    name = user.split("NAME_B: ", 1)[1].split("\n", 1)[0]
    target = user.split("\nTARGET:\n", 1)[1]
    sentence = next(s for s in re.split(r"(?<=[.!?\"])\s+|\n", target) if name in s)
    return {"same": "yes", "evidence": sentence.split(": ", 1)[-1]}, "{}"

"""Shared fixtures.

The suite runs against a real PostgreSQL with pgvector, because search and the
graph are SQL and a stand-in database would test something else. The language
model and the embedding model are replaced by deterministic doubles.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

import make_samples
from docintake.api.context import AppContext, build_context
from docintake.config import Settings
from docintake.embeddings import HashEmbedder
from docintake.main import create_app
from fakes import FakeLLM
from helpers import ingest

# One line per request is noise when a test fails.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)

BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_TEST_DATABASE = "postgresql+psycopg://docintake:docintake@localhost:5544/docintake_test"


@pytest.fixture(scope="session")
def database_url() -> str:
    """A migrated test database, created on first use."""
    url = make_url(os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE))
    # Tests empty every table. Refuse to do that to anything but a test database.
    assert url.database and url.database.endswith("_test"), (
        f"TEST_DATABASE_URL must name a database ending in _test, not {url.database!r}"
    )
    rendered = url.render_as_string(hide_password=False)

    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        exists = connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
        )
        if not exists:
            connection.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()

    command.upgrade(alembic_config(rendered), "head")
    return rendered


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    config.attributes["configure_logging"] = False
    return config


@pytest.fixture(scope="session")
def samples(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The sample library, by file extension."""
    paths = make_samples.build_all(tmp_path_factory.mktemp("samples"))
    return {path.suffix.lstrip("."): path for path in paths}


def make_context(database_url: str, data_dir: Path, llm: FakeLLM | None) -> AppContext:
    """An application wired to the test database, starting from empty tables."""
    settings = Settings(
        _env_file=None,
        database_url=database_url,
        data_dir=data_dir,
        embedding_model="hash",
        # With no fake supplied the app must run without a model, never call a real one.
        llm_enabled=False,
    )
    context = build_context(settings, embedder=HashEmbedder(), llm=llm)
    with context.db.session() as session:
        session.execute(text("TRUNCATE documents, entities CASCADE"))
    return context


def close_context(context: AppContext) -> None:
    # Wait for background ingestion, so nothing writes into the next test's tables.
    context.ingestion.shutdown(wait=True)
    context.db.dispose()


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def context(database_url: str, tmp_path: Path, llm: FakeLLM) -> Iterator[AppContext]:
    context = make_context(database_url, tmp_path / "data", llm)
    yield context
    close_context(context)


@pytest.fixture
def client(context: AppContext) -> Iterator[TestClient]:
    with TestClient(create_app(context)) as client:
        yield client


@pytest.fixture
def client_without_model(database_url: str, tmp_path: Path) -> Iterator[TestClient]:
    context = make_context(database_url, tmp_path / "data", None)
    with TestClient(create_app(context)) as client:
        yield client
    close_context(context)


class Library:
    """A client whose library already holds every sample document."""

    def __init__(self, client: TestClient, llm: FakeLLM, documents: dict[str, dict]) -> None:
        self.client = client
        self.llm = llm
        # Document details by source format: documents["docx"]["id"], and so on.
        self.documents = documents


@pytest.fixture(scope="module")
def library(
    database_url: str, samples: dict[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> Iterator[Library]:
    """Ingest the samples once for a module of read-only tests."""
    llm = FakeLLM()
    context = make_context(database_url, tmp_path_factory.mktemp("library"), llm)
    with TestClient(create_app(context)) as client:
        documents = {fmt: ingest(client, path) for fmt, path in samples.items()}
        failed = {fmt: d["error"] for fmt, d in documents.items() if d["status"] != "ready"}
        assert not failed, failed
        yield Library(client, llm, documents)
    close_context(context)

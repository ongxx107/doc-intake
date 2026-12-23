"""The application's long-lived objects, built once at startup."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Request

from docintake.config import Settings
from docintake.conversion import ConverterRegistry, default_registry
from docintake.db import Database
from docintake.embeddings import Embedder, create_embedder
from docintake.llm import KnowledgeLLM, create_llm
from docintake.services.ingestion import IngestionService
from docintake.workflows.ask import AskDeps, build_ask_graph
from docintake.workflows.ingest import IngestDeps


@dataclass
class AppContext:
    settings: Settings
    db: Database
    registry: ConverterRegistry
    embedder: Embedder
    llm: KnowledgeLLM | None
    ingestion: IngestionService
    # None when no model is configured: there is nothing to answer with.
    ask_graph: Any | None

    def close(self) -> None:
        self.ingestion.shutdown()
        self.db.dispose()


def build_context(
    settings: Settings,
    *,
    db: Database | None = None,
    registry: ConverterRegistry | None = None,
    embedder: Embedder | None = None,
    llm: KnowledgeLLM | None = None,
) -> AppContext:
    """Wire the application together. Tests pass their own doubles in."""
    db = db or Database(settings.database_url)
    registry = registry or default_registry()
    embedder = embedder or create_embedder(settings.embedding_model)
    llm = llm if llm is not None else create_llm(settings)
    ingestion = IngestionService(
        IngestDeps(settings=settings, db=db, registry=registry, embedder=embedder, llm=llm)
    )
    ask_graph = (
        build_ask_graph(AskDeps(settings=settings, db=db, embedder=embedder, llm=llm))
        if llm is not None
        else None
    )
    return AppContext(
        settings=settings,
        db=db,
        registry=registry,
        embedder=embedder,
        llm=llm,
        ingestion=ingestion,
        ask_graph=ask_graph,
    )


def get_context(request: Request) -> AppContext:
    return request.app.state.context

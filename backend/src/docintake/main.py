"""The FastAPI application."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from docintake import __version__
from docintake.api.context import AppContext, build_context
from docintake.api.routes import router
from docintake.config import get_settings

logger = logging.getLogger(__name__)


def create_app(context: AppContext | None = None) -> FastAPI:
    """Build the app. Tests hand in a ready-made context; production builds its own."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        owned = context is None
        app.state.context = context or build_context(get_settings())
        if owned:
            ctx = app.state.context
            resumed = ctx.ingestion.resume_unfinished()
            logger.info(
                "doc-intake %s ready: model=%s, embeddings=%s, resumed %d ingestion(s)",
                __version__,
                ctx.settings.llm_model if ctx.llm else "none",
                ctx.embedder.name,
                resumed,
            )
        yield
        if owned:
            app.state.context.close()

    app = FastAPI(
        title="doc-intake",
        version=__version__,
        description="Documents in; searchable markdown, vectors and a knowledge graph out.",
        lifespan=lifespan,
        # Under /api, so the one proxy rule that reaches the API reaches its docs too.
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router, prefix="/api")
    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()

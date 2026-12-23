"""HTTP endpoints. Handlers stay thin; the work is in `services` and `workflows`."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Iterator
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

from docintake import __version__
from docintake.api import schemas
from docintake.api.context import AppContext, get_context
from docintake.llm import LLMError
from docintake.models import STATUS_PROCESSING, STATUS_QUEUED, Document
from docintake.services import graph as graph_service
from docintake.services import library
from docintake.services.ingestion import PIPELINE_STEPS
from docintake.services.search import search_chunks, search_entities

logger = logging.getLogger(__name__)
router = APIRouter()

NO_MODEL = (
    "No language model is configured. Set ANTHROPIC_API_KEY to enable answers "
    "and knowledge-graph extraction; search works without it."
)


# --- Service information --------------------------------------------------------


@router.get("/health", response_model=schemas.HealthResponse)
def health(ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    with ctx.db.session() as session:
        counts = library.library_counts(session)
    enabled = ctx.llm is not None
    return {
        "status": "ok",
        "version": __version__,
        "llm": enabled,
        "llm_model": ctx.settings.llm_model if enabled else None,
        "extraction_model": ctx.settings.resolved_extraction_model if enabled else None,
        "embedding_model": ctx.embedder.name,
        "pipeline_steps": PIPELINE_STEPS,
        "counts": counts,
    }


@router.get("/formats", response_model=schemas.FormatsResponse)
def formats(ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    """What the router can read, straight from the converter registry."""
    return {"formats": [asdict(capability) for capability in ctx.registry.capabilities()]}


@router.get("/workflows", response_model=schemas.WorkflowDiagrams)
def workflows(ctx: AppContext = Depends(get_context)) -> dict[str, str]:
    """Mermaid diagrams of the two LangGraph workflows, drawn from the compiled graphs."""
    ask = ctx.ask_graph.get_graph().draw_mermaid() if ctx.ask_graph is not None else ""
    return {"ingest": ctx.ingestion.graph.get_graph().draw_mermaid(), "ask": ask}


# --- Documents ------------------------------------------------------------------


@router.get("/documents", response_model=list[schemas.DocumentSummary])
def list_documents(ctx: AppContext = Depends(get_context)) -> list[dict[str, Any]]:
    with ctx.db.session() as session:
        return library.list_documents(session)


@router.post("/documents", response_model=schemas.UploadResponse)
def upload_documents(
    files: list[UploadFile] = File(...), ctx: AppContext = Depends(get_context)
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    new_ids: list[uuid.UUID] = []
    with ctx.db.session() as session:
        for upload in files:
            data = upload.file.read()
            try:
                document, created = library.add_document(
                    session, ctx.settings, upload.filename or "untitled", data
                )
            except library.UploadTooLarge as exc:
                raise HTTPException(status_code=413, detail=str(exc)) from exc
            if created:
                new_ids.append(document.id)
            results.append(
                {"document": library.document_summary(document, 0, 0), "created": created}
            )
    # Queued only after the transaction commits, so workers can see the rows.
    for document_id in new_ids:
        ctx.ingestion.submit(document_id)
    return {"results": results}


@router.get("/documents/{document_id}", response_model=schemas.DocumentDetail)
def get_document(document_id: uuid.UUID, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    with ctx.db.session() as session:
        detail = library.document_detail(session, document_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return detail


@router.get("/documents/{document_id}/markdown", response_model=schemas.MarkdownResponse)
def get_markdown(document_id: uuid.UUID, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    """The converted document: exactly what the model and the index see."""
    with ctx.db.session() as session:
        document = session.get(Document, document_id)
        if document is None or document.markdown is None:
            raise HTTPException(status_code=404, detail="No markdown for this document.")
        return {
            "id": document.id,
            "title": document.title or document.filename,
            "markdown": document.markdown,
        }


@router.post("/documents/{document_id}/retry", response_model=schemas.DocumentSummary)
def retry_document(
    document_id: uuid.UUID, ctx: AppContext = Depends(get_context)
) -> dict[str, Any]:
    with ctx.db.session() as session:
        document = session.get(Document, document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Document not found.")
        if document.status in (STATUS_QUEUED, STATUS_PROCESSING):
            raise HTTPException(status_code=409, detail="This document is already being ingested.")
        document.status = STATUS_QUEUED
        document.error = None
        summary = library.document_summary(document, 0, 0)
    ctx.ingestion.submit(document_id)
    return summary


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: uuid.UUID, ctx: AppContext = Depends(get_context)) -> None:
    with ctx.db.session() as session:
        if not library.delete_document(session, document_id):
            raise HTTPException(status_code=404, detail="Document not found.")


# --- Search and the graph -------------------------------------------------------


@router.get("/search", response_model=schemas.SearchResponse)
def search(
    q: str = Query(min_length=1, max_length=500),
    mode: Literal["hybrid", "semantic", "keyword"] = "hybrid",
    limit: int = Query(default=10, ge=1, le=50),
    document_id: uuid.UUID | None = None,
    ctx: AppContext = Depends(get_context),
) -> dict[str, Any]:
    with ctx.db.session() as session:
        passages = search_chunks(
            session,
            ctx.embedder,
            q,
            mode=mode,
            limit=limit,
            candidates=ctx.settings.search_candidates,
            document_id=document_id,
        )
        entities = search_entities(session, ctx.embedder, q)
    return {
        "query": q,
        "mode": mode,
        "passages": [asdict(hit) for hit in passages],
        "entities": [asdict(hit) for hit in entities],
    }


@router.get("/graph", response_model=schemas.GraphResponse)
def graph(
    focus: str | None = Query(
        default=None, description='A node id, "doc:<uuid>" or "ent:<uuid>", to centre on.'
    ),
    entity_limit: int = Query(default=60, ge=0, le=300),
    ctx: AppContext = Depends(get_context),
) -> dict[str, Any]:
    with ctx.db.session() as session:
        if focus is None:
            return graph_service.overview(session, entity_limit=entity_limit)
        try:
            kind, node_id = graph_service.parse_node_id(focus)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if kind == "doc":
            return graph_service.document_neighbourhood(session, node_id)
        return graph_service.entity_neighbourhood(session, node_id)


@router.get("/entities/{entity_id}", response_model=schemas.EntityDetail)
def get_entity(entity_id: uuid.UUID, ctx: AppContext = Depends(get_context)) -> dict[str, Any]:
    with ctx.db.session() as session:
        detail = library.entity_detail(session, entity_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Entity not found.")
    return detail


# --- Questions ------------------------------------------------------------------


@router.post("/ask")
def ask(body: schemas.AskRequest, ctx: AppContext = Depends(get_context)) -> StreamingResponse:
    """Answer a question from the library, streamed as server-sent events.

    Events: `step` (retrieve, expand, generate), `sources`, `token`, then
    `done` or `error`.
    """
    if ctx.ask_graph is None:
        raise HTTPException(status_code=503, detail=NO_MODEL)
    ask_graph = ctx.ask_graph
    state = {
        "question": body.question.strip(),
        "document_id": str(body.document_id) if body.document_id else None,
    }

    def events() -> Iterator[str]:
        try:
            for event in ask_graph.stream(state, stream_mode="custom"):
                yield _sse(event["type"], event)
            yield _sse("done", {})
        except LLMError as exc:
            yield _sse("error", {"message": str(exc)})
        except Exception:
            logger.exception("Answering failed")
            yield _sse("error", {"message": "Something went wrong while answering."})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        # Proxies must pass tokens through as they arrive.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"

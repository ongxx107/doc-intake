"""The ingestion workflow.

    inspect ─┬─ convert ─────┬─ chunk ─ embed ─ profile ─ plan_extraction ─┐
             ├─ read_native ─┘                                             │
             └─ refuse                                                     │
                       ┌───────────────────────────────────────────────────┤
                       │ nothing to extract          one `Send` per chunk  │
                    finalize ─── link ─── extract, extract, extract, ... ──┘

Routing is deterministic: `inspect` looks the file's format up in the converter
registry and a conditional edge sends it down one of three paths. No model is
asked whether a file should be converted.

Knowledge extraction is a map-reduce: `plan_extraction` prepares one task per
chunk, the conditional edge after it fans them out with `Send`, the `extract`
nodes run concurrently, and `link` merges everything they found into the graph.

Nodes do the work and return a human-readable `detail`. They know nothing about
progress reporting; the runner derives that from LangGraph's task stream.

A document can be deleted while it is here. Whoever notices raises
`DocumentDeleted`, which ends the run without it counting as a failure.
"""

from __future__ import annotations

import operator
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from sqlalchemy import delete, exists, select, update

from docintake.chunking import chunk_markdown, embedding_text
from docintake.config import Settings
from docintake.conversion import (
    ConverterRegistry,
    IntakeError,
    format_of,
    normalize_markdown,
    read_text_file,
    verify_signature,
)
from docintake.db import Database
from docintake.embeddings import Embedder, mean_vector
from docintake.llm import KnowledgeLLM, LLMError
from docintake.models import STATUS_READY, STATUS_UNSUPPORTED, Chunk, Document
from docintake.services.knowledge import store_knowledge

_TITLE_HEADING = re.compile(r"^#\s+(.+?)\s*#*\s*$", re.MULTILINE)


class DocumentDeleted(Exception):
    """The document was deleted while it was being ingested."""


@dataclass(frozen=True)
class IngestDeps:
    """Everything the workflow needs from the outside world."""

    settings: Settings
    db: Database
    registry: ConverterRegistry
    embedder: Embedder
    llm: KnowledgeLLM | None


class ExtractTask(TypedDict):
    chunk_id: str
    title: str
    section: str
    content: str


class IngestState(TypedDict, total=False):
    document_id: str
    filename: str
    file_path: str

    source_format: str
    route: str
    converter: str
    markdown: str
    title: str

    extract_tasks: list[ExtractTask]
    # Written by many `extract` nodes at once, hence the reducers.
    extractions: Annotated[list[dict[str, Any]], operator.add]
    warnings: Annotated[list[str], operator.add]

    # What the node that just ran did, for the pipeline log.
    detail: str


def build_ingest_graph(deps: IngestDeps):
    db, registry, embedder, llm, settings = (
        deps.db,
        deps.registry,
        deps.embedder,
        deps.llm,
        deps.settings,
    )

    def save(document_id: str, **values: Any) -> None:
        with db.session() as session:
            session.execute(
                update(Document).where(Document.id == uuid.UUID(document_id)).values(**values)
            )

    # --- Routing ---------------------------------------------------------------

    def inspect(state: IngestState) -> dict[str, Any]:
        fmt = format_of(state["filename"])
        route, converter = registry.route_for(fmt)
        if route != "unsupported":
            verify_signature(fmt, Path(state["file_path"]))
        name = converter.name if converter else ""
        save(state["document_id"], route=route, converter=name or None)
        detail = {
            "native": f".{fmt} is already text, read directly",
            "convert": f".{fmt} converts to markdown with {name}",
            "unsupported": f"no converter for .{fmt}" if fmt else "no file extension",
        }[route]
        return {"source_format": fmt, "route": route, "converter": name, "detail": detail}

    def route_by_format(state: IngestState) -> str:
        return state["route"]

    def refuse(state: IngestState) -> dict[str, Any]:
        fmt = state["source_format"]
        what = f"'.{fmt}' is not a format I can read" if fmt else "This file has no extension"
        message = f"{what}. Send one of: {', '.join(registry.supported_formats())}."
        save(state["document_id"], status=STATUS_UNSUPPORTED, stage=None, error=message)
        return {"detail": message}

    # --- To markdown -----------------------------------------------------------

    def convert(state: IngestState) -> dict[str, Any]:
        converter = registry.converter(state["converter"])
        markdown = normalize_markdown(converter.convert(Path(state["file_path"])))
        return _accept_markdown(state, markdown)

    def read_native(state: IngestState) -> dict[str, Any]:
        markdown = normalize_markdown(read_text_file(Path(state["file_path"])))
        return _accept_markdown(state, markdown)

    def _accept_markdown(state: IngestState, markdown: str) -> dict[str, Any]:
        # An empty result is a failure to report, not a document to index.
        if len(markdown.strip()) < 20:
            raise IntakeError("The document contains no readable text.")
        save(state["document_id"], markdown=markdown)
        return {"markdown": markdown, "detail": f"{len(markdown):,} characters of markdown"}

    # --- To vectors ------------------------------------------------------------

    def chunk(state: IngestState) -> dict[str, Any]:
        drafts = chunk_markdown(
            state["markdown"],
            target_chars=settings.chunk_target_chars,
            max_chars=settings.chunk_max_chars,
        )
        if not drafts:
            raise IntakeError("The document contains no readable text.")
        document_id = uuid.UUID(state["document_id"])
        with db.session() as session:
            # Replacing rather than appending keeps a retried ingestion clean.
            session.execute(delete(Chunk).where(Chunk.document_id == document_id))
            session.add_all(
                Chunk(
                    document_id=document_id,
                    ordinal=draft.ordinal,
                    section=draft.section,
                    content=draft.content,
                )
                for draft in drafts
            )
        return {"detail": f"{len(drafts)} chunks"}

    def embed(state: IngestState) -> dict[str, Any]:
        document_id = uuid.UUID(state["document_id"])
        with db.session() as session:
            rows = session.execute(
                select(Chunk.id, Chunk.section, Chunk.content)
                .where(Chunk.document_id == document_id)
                .order_by(Chunk.ordinal)
            ).all()
        # The model runs outside any transaction.
        vectors = embedder.embed_documents([embedding_text(r.section, r.content) for r in rows])
        with db.session() as session:
            session.execute(
                update(Chunk),
                [
                    {"id": row.id, "embedding": vector}
                    for row, vector in zip(rows, vectors, strict=True)
                ],
            )
            session.execute(
                update(Document)
                .where(Document.id == document_id)
                .values(embedding=mean_vector(vectors))
            )
        return {"detail": f"{len(vectors)} vectors from {embedder.name}"}

    # --- To knowledge ----------------------------------------------------------

    def profile(state: IngestState) -> dict[str, Any]:
        title = fallback_title(state["markdown"], state["filename"])
        values: dict[str, Any] = {}
        warnings: list[str] = []
        detail = "title taken from the document (no model configured)"
        if llm is not None:
            try:
                found = llm.profile(filename=state["filename"], markdown=state["markdown"])
                title = found.title.strip() or title
                values = {"summary": found.summary.strip(), "doc_type": found.doc_type.strip()}
                detail = f"{values['doc_type']}: {title}"
            except LLMError as exc:
                warnings.append(f"Summary skipped: {exc}")
                detail = "summary skipped, see warnings"
        save(state["document_id"], title=title, **values)
        return {"title": title, "warnings": warnings, "detail": detail}

    def plan_extraction(state: IngestState) -> dict[str, Any]:
        if llm is None:
            return {"extract_tasks": []}
        with db.session() as session:
            rows = session.execute(
                select(Chunk.id, Chunk.section, Chunk.content)
                .where(Chunk.document_id == uuid.UUID(state["document_id"]))
                .order_by(Chunk.ordinal)
            ).all()
        return {
            "extract_tasks": [
                ExtractTask(
                    chunk_id=str(row.id),
                    title=state["title"],
                    section=row.section,
                    content=row.content,
                )
                for row in rows
            ]
        }

    def fan_out(state: IngestState) -> list[Send] | str:
        tasks = state.get("extract_tasks") or []
        return [Send("extract", task) for task in tasks] or "finalize"

    def extract(task: ExtractTask) -> dict[str, Any]:
        assert llm is not None  # fan_out only sends tasks when a model is configured
        # Passages queue for the model, and the document can be deleted while
        # they do. Raising ends the run, and the rest of the queue with it.
        with db.session() as session:
            passage = exists().where(Chunk.id == uuid.UUID(task["chunk_id"]))
            still_there = session.scalar(select(passage))
        if not still_there:
            raise DocumentDeleted
        try:
            knowledge = llm.extract(
                title=task["title"], section=task["section"], passage=task["content"]
            )
        except LLMError as exc:
            # One passage failing should not cost the document its graph.
            return {"warnings": [f"Extraction skipped for a passage: {exc}"]}
        return {
            "extractions": [
                {
                    "chunk_id": task["chunk_id"],
                    "entities": [entity.model_dump() for entity in knowledge.entities],
                    "relations": [relation.model_dump() for relation in knowledge.relations],
                }
            ]
        }

    def link(state: IngestState) -> dict[str, Any]:
        with db.session() as session:
            stats = store_knowledge(
                session,
                embedder,
                uuid.UUID(state["document_id"]),
                state.get("extractions") or [],
            )
        return {
            "detail": (
                f"{stats.entities} entities ({stats.new_entities} new), {stats.relations} relations"
            )
        }

    def finalize(state: IngestState) -> dict[str, Any]:
        save(
            state["document_id"],
            status=STATUS_READY,
            stage=None,
            warnings=summarise_warnings(state.get("warnings") or []),
        )
        return {"detail": "ready"}

    # --- Wiring ----------------------------------------------------------------

    graph = StateGraph(IngestState)
    for name, node in [
        ("inspect", inspect),
        ("convert", convert),
        ("read_native", read_native),
        ("refuse", refuse),
        ("chunk", chunk),
        ("embed", embed),
        ("profile", profile),
        ("plan_extraction", plan_extraction),
        ("extract", extract),
        ("link", link),
        ("finalize", finalize),
    ]:
        graph.add_node(name, node)

    graph.add_edge(START, "inspect")
    graph.add_conditional_edges(
        "inspect",
        route_by_format,
        {"convert": "convert", "native": "read_native", "unsupported": "refuse"},
    )
    graph.add_edge("refuse", END)
    graph.add_edge("convert", "chunk")
    graph.add_edge("read_native", "chunk")
    graph.add_edge("chunk", "embed")
    graph.add_edge("embed", "profile")
    graph.add_edge("profile", "plan_extraction")
    graph.add_conditional_edges("plan_extraction", fan_out, ["extract", "finalize"])
    graph.add_edge("extract", "link")
    graph.add_edge("link", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


def fallback_title(markdown: str, filename: str) -> str:
    """A title without a model: the first top-level heading, else a tidied filename."""
    heading = _TITLE_HEADING.search(markdown)
    if heading:
        return re.sub(r"[*_`]+", "", heading.group(1)).strip()[:200]
    return Path(filename).stem.replace("_", " ").replace("-", " ").strip() or filename


def summarise_warnings(warnings: list[str]) -> list[str]:
    """Collapse repeats: forty identical rate-limit warnings read better as one."""
    counts: dict[str, int] = {}
    for warning in warnings:
        counts[warning] = counts.get(warning, 0) + 1
    return [f"{text} (x{n})" if n > 1 else text for text, n in counts.items()]

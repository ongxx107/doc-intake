"""The question-answering workflow.

    retrieve ──┬─ expand ─ generate
               └─ no_context

`retrieve` runs hybrid search. `expand` then follows the knowledge graph out
from what was found: it collects the facts stated about the entities those
passages mention, and pulls in passages from elsewhere in the library that
mention several of the same entities. `generate` answers from the numbered
passages only, and cites them.

As in ingestion, the control flow is fixed. The model writes the answer; it
does not decide what happens next.

The workflow reports through LangGraph's custom stream: a `step` event as each
stage begins, one `sources` event, then `token` events as the answer arrives.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from sqlalchemy import text

from docintake.config import Settings
from docintake.db import Database
from docintake.embeddings import Embedder
from docintake.llm import KnowledgeLLM, Source
from docintake.models import STATUS_READY
from docintake.services.search import search_chunks

NO_CONTEXT_ANSWER = (
    "I could not find anything in the library to answer that from. "
    "Add a document that covers it, then ask again."
)

# How many entities, facts and extra passages the graph step may contribute.
_ENTITY_LIMIT = 8
_FACT_LIMIT = 15
_EXTRA_PASSAGES = 2


@dataclass(frozen=True)
class AskDeps:
    settings: Settings
    db: Database
    embedder: Embedder
    llm: KnowledgeLLM


class Passage(TypedDict):
    chunk_id: str
    document_id: str
    document_title: str
    section: str
    content: str
    # "search" for a retrieval hit, "graph" for one reached through shared entities.
    via: str


class AskState(TypedDict, total=False):
    question: str
    document_id: str | None
    passages: list[Passage]
    facts: list[str]
    answer: str


def build_ask_graph(deps: AskDeps):
    db, embedder, llm, settings = deps.db, deps.embedder, deps.llm, deps.settings

    def retrieve(state: AskState) -> dict[str, Any]:
        get_stream_writer()({"type": "step", "step": "retrieve"})
        scope = state.get("document_id")
        with db.session() as session:
            hits = search_chunks(
                session,
                embedder,
                state["question"],
                limit=settings.answer_sources,
                candidates=settings.search_candidates,
                document_id=uuid.UUID(scope) if scope else None,
            )
        return {
            "passages": [
                Passage(
                    chunk_id=str(hit.chunk_id),
                    document_id=str(hit.document_id),
                    document_title=hit.document_title,
                    section=hit.section,
                    content=hit.content,
                    via="search",
                )
                for hit in hits
            ]
        }

    def has_context(state: AskState) -> str:
        return "expand" if state["passages"] else "no_context"

    def expand(state: AskState) -> dict[str, Any]:
        get_stream_writer()({"type": "step", "step": "expand"})
        chunk_ids = [passage["chunk_id"] for passage in state["passages"]]
        with db.session() as session:
            entity_ids = [
                row.entity_id
                for row in session.execute(
                    text(
                        """
                        SELECT entity_id FROM mentions
                        WHERE chunk_id = ANY(CAST(:chunks AS uuid[]))
                        GROUP BY entity_id ORDER BY COUNT(*) DESC LIMIT :limit
                        """
                    ),
                    {"chunks": chunk_ids, "limit": _ENTITY_LIMIT},
                )
            ]
            if not entity_ids:
                return {"facts": []}

            facts = [
                f"{row.source} {row.predicate} {row.target} (stated in “{row.title}”)"
                for row in session.execute(
                    text(
                        """
                        SELECT DISTINCT s.name AS source, r.predicate, t.name AS target,
                               COALESCE(d.title, d.filename) AS title,
                               (r.source_id = ANY(CAST(:entities AS uuid[]))
                                AND r.target_id = ANY(CAST(:entities AS uuid[]))) AS both_known
                        FROM relations r
                        JOIN entities s ON s.id = r.source_id
                        JOIN entities t ON t.id = r.target_id
                        JOIN documents d ON d.id = r.document_id AND d.status = :ready
                        WHERE r.source_id = ANY(CAST(:entities AS uuid[]))
                           OR r.target_id = ANY(CAST(:entities AS uuid[]))
                        ORDER BY both_known DESC, source, predicate, target
                        LIMIT :limit
                        """
                    ),
                    {"entities": entity_ids, "ready": STATUS_READY, "limit": _FACT_LIMIT},
                )
            ]

            # Passages the search did not surface but the graph points at:
            # those sharing at least two entities with what was found.
            extra = [
                Passage(
                    chunk_id=str(row.id),
                    document_id=str(row.document_id),
                    document_title=row.title,
                    section=row.section,
                    content=row.content,
                    via="graph",
                )
                for row in session.execute(
                    text(
                        """
                        SELECT c.id, c.document_id, c.section, c.content,
                               COALESCE(d.title, d.filename) AS title
                        FROM mentions m
                        JOIN chunks c ON c.id = m.chunk_id
                        JOIN documents d ON d.id = c.document_id AND d.status = :ready
                        WHERE m.entity_id = ANY(CAST(:entities AS uuid[]))
                          AND c.id <> ALL(CAST(:chunks AS uuid[]))
                          AND (CAST(:scope AS uuid) IS NULL OR c.document_id = CAST(:scope AS uuid))
                        GROUP BY c.id, d.id
                        HAVING COUNT(DISTINCT m.entity_id) >= 2
                        ORDER BY COUNT(DISTINCT m.entity_id) DESC, c.ordinal
                        LIMIT :limit
                        """
                    ),
                    {
                        "entities": entity_ids,
                        "chunks": chunk_ids,
                        "scope": state.get("document_id"),
                        "ready": STATUS_READY,
                        "limit": _EXTRA_PASSAGES,
                    },
                )
            ]
        return {"facts": facts, "passages": [*state["passages"], *extra]}

    def generate(state: AskState) -> dict[str, Any]:
        write = get_stream_writer()
        write({"type": "step", "step": "generate"})
        passages = state["passages"]
        write({"type": "sources", "sources": _citations(passages)})

        sources = [
            Source(
                index=index,
                title=passage["document_title"],
                section=passage["section"],
                content=passage["content"],
            )
            for index, passage in enumerate(passages, start=1)
        ]
        parts: list[str] = []
        for token in llm.answer(
            question=state["question"], sources=sources, facts=state.get("facts") or []
        ):
            parts.append(token)
            write({"type": "token", "text": token})
        return {"answer": "".join(parts)}

    def no_context(state: AskState) -> dict[str, Any]:
        write = get_stream_writer()
        write({"type": "sources", "sources": []})
        write({"type": "token", "text": NO_CONTEXT_ANSWER})
        return {"answer": NO_CONTEXT_ANSWER}

    graph = StateGraph(AskState)
    graph.add_node("retrieve", retrieve)
    graph.add_node("expand", expand)
    graph.add_node("generate", generate)
    graph.add_node("no_context", no_context)

    graph.add_edge(START, "retrieve")
    graph.add_conditional_edges(
        "retrieve", has_context, {"expand": "expand", "no_context": "no_context"}
    )
    graph.add_edge("expand", "generate")
    graph.add_edge("generate", END)
    graph.add_edge("no_context", END)
    return graph.compile()


def _citations(passages: list[Passage]) -> list[dict[str, Any]]:
    """What the UI needs to render each numbered source."""
    return [
        {
            "index": index,
            "chunk_id": passage["chunk_id"],
            "document_id": passage["document_id"],
            "document_title": passage["document_title"],
            "section": passage["section"],
            "excerpt": passage["content"][:400],
            "via": passage["via"],
        }
        for index, passage in enumerate(passages, start=1)
    ]

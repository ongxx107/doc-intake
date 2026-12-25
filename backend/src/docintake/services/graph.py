"""Reading the knowledge graph for the map view.

The graph lives in ordinary tables, so these are ordinary SQL queries. Three
kinds of edge come back:

* mentions - a document mentions an entity (weight: in how many passages)
* relation - a stated fact between two entities (label: the predicates)
* similar  - two documents whose embeddings are close (weight: cosine similarity)

Node ids carry their kind, "doc:<uuid>" or "ent:<uuid>", so the front end can
hold both in one graph.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from docintake.models import STATUS_READY

Graph = dict[str, list[dict[str, Any]]]

# Document pairs less alike than this are not drawn as similar. Tuned for
# bge-small-en-v1.5, whose cosine similarities sit in a narrow band: unrelated
# documents measured 0.59-0.69, related ones 0.73-0.91.
SIMILARITY_FLOOR = 0.72


def doc_node_id(document_id: uuid.UUID) -> str:
    return f"doc:{document_id}"


def entity_node_id(entity_id: uuid.UUID) -> str:
    return f"ent:{entity_id}"


def parse_node_id(node_id: str) -> tuple[str, uuid.UUID]:
    kind, _, raw = node_id.partition(":")
    if kind not in ("doc", "ent"):
        raise ValueError(f"Unknown node id: {node_id!r}")
    return kind, uuid.UUID(raw)


# --- Views --------------------------------------------------------------------


def overview(session: Session, *, entity_limit: int = 60) -> Graph:
    """The whole library: every document, and the entities that connect the most."""
    documents = _document_nodes(session)
    entity_ids = [
        row.id
        for row in session.execute(
            text(
                """
                SELECT e.id
                FROM entities e
                JOIN mentions m ON m.entity_id = e.id
                JOIN documents d ON d.id = m.document_id AND d.status = :ready
                GROUP BY e.id
                ORDER BY COUNT(DISTINCT m.document_id) DESC, COUNT(*) DESC, e.name
                LIMIT :limit
                """
            ),
            {"ready": STATUS_READY, "limit": entity_limit},
        )
    ]
    document_ids = [uuid.UUID(node["id"][4:]) for node in documents]
    return _graph(
        documents + _entity_nodes(session, entity_ids),
        _mention_edges(session, document_ids, entity_ids)
        + _relation_edges(session, entity_ids)
        + _similar_edges(session, per_document=2),
    )


def document_neighbourhood(session: Session, document_id: uuid.UUID) -> Graph:
    """One document, what it mentions, and the documents those things lead to."""
    entity_ids = [
        row.entity_id
        for row in session.execute(
            text(
                """
                SELECT entity_id FROM mentions WHERE document_id = :id
                GROUP BY entity_id ORDER BY COUNT(*) DESC LIMIT 30
                """
            ),
            {"id": document_id},
        )
    ]
    # Other documents that mention the same things: the paths out of this one.
    sharing = [
        row.document_id
        for row in session.execute(
            text(
                """
                SELECT m.document_id
                FROM mentions m
                JOIN documents d ON d.id = m.document_id AND d.status = :ready
                WHERE m.entity_id = ANY(CAST(:entities AS uuid[])) AND m.document_id <> :id
                GROUP BY m.document_id
                ORDER BY COUNT(DISTINCT m.entity_id) DESC
                LIMIT 8
                """
            ),
            {"entities": entity_ids, "id": document_id, "ready": STATUS_READY},
        )
    ]
    similar = similar_documents(session, document_id, limit=5)
    document_ids = list(dict.fromkeys([document_id, *sharing, *(s["id"] for s in similar)]))
    return _graph(
        _document_nodes(session, document_ids) + _entity_nodes(session, entity_ids),
        _mention_edges(session, document_ids, entity_ids)
        + _relation_edges(session, entity_ids)
        + [
            _similar_edge(document_id, item["id"], item["similarity"])
            for item in similar
            if item["similarity"] >= SIMILARITY_FLOOR
        ],
    )


def entity_neighbourhood(session: Session, entity_id: uuid.UUID) -> Graph:
    """One entity, the documents that mention it, and the entities it is related to."""
    document_ids = [
        row.document_id
        for row in session.execute(
            text(
                """
                SELECT m.document_id
                FROM mentions m
                JOIN documents d ON d.id = m.document_id AND d.status = :ready
                WHERE m.entity_id = :id
                GROUP BY m.document_id ORDER BY COUNT(*) DESC LIMIT 12
                """
            ),
            {"id": entity_id, "ready": STATUS_READY},
        )
    ]
    related = [
        row.other
        for row in session.execute(
            text(
                """
                SELECT other, COUNT(*) AS strength FROM (
                    SELECT target_id AS other FROM relations WHERE source_id = :id
                    UNION ALL
                    SELECT source_id AS other FROM relations WHERE target_id = :id
                ) AS linked
                GROUP BY other ORDER BY strength DESC LIMIT 30
                """
            ),
            {"id": entity_id},
        )
    ]
    entity_ids = [entity_id, *related]
    return _graph(
        _document_nodes(session, document_ids) + _entity_nodes(session, entity_ids),
        _mention_edges(session, document_ids, entity_ids) + _relation_edges(session, entity_ids),
    )


def similar_documents(
    session: Session, document_id: uuid.UUID, *, limit: int = 5
) -> list[dict[str, Any]]:
    """The documents whose embeddings are nearest to this one."""
    rows = session.execute(
        text(
            """
            SELECT o.id, COALESCE(o.title, o.filename) AS title,
                   1 - (o.embedding <=> d.embedding) AS similarity
            FROM documents d
            JOIN documents o ON o.id <> d.id
            WHERE d.id = :id
              AND d.embedding IS NOT NULL AND o.embedding IS NOT NULL
              AND o.status = :ready
            ORDER BY o.embedding <=> d.embedding
            LIMIT :limit
            """
        ),
        {"id": document_id, "ready": STATUS_READY, "limit": limit},
    ).all()
    return [
        {"id": row.id, "title": row.title, "similarity": round(float(row.similarity), 3)}
        for row in rows
    ]


# --- Building blocks ----------------------------------------------------------


def _graph(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> Graph:
    """Assemble a view, keeping only edges whose two ends are both in it.

    Only finished documents are drawn, so an edge can point at one that is
    still being ingested; a graph renderer cannot draw an edge to nothing.
    """
    present = {node["id"] for node in nodes}
    return {
        "nodes": nodes,
        "edges": [e for e in edges if e["source"] in present and e["target"] in present],
    }


def _document_nodes(
    session: Session, document_ids: Iterable[uuid.UUID] | None = None
) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT d.id, COALESCE(d.title, d.filename) AS label, d.doc_type, d.source_format,
                   (SELECT COUNT(*) FROM chunks c WHERE c.document_id = d.id) AS chunks
            FROM documents d
            WHERE d.status = :ready
              AND (CAST(:ids AS uuid[]) IS NULL OR d.id = ANY(CAST(:ids AS uuid[])))
            ORDER BY d.created_at, d.filename, d.id
            """
        ),
        {"ready": STATUS_READY, "ids": None if document_ids is None else list(document_ids)},
    ).all()
    return [
        {
            "id": doc_node_id(row.id),
            "kind": "document",
            "label": row.label,
            "type": row.doc_type or row.source_format,
            "weight": row.chunks,
        }
        for row in rows
    ]


def _entity_nodes(session: Session, entity_ids: list[uuid.UUID]) -> list[dict[str, Any]]:
    if not entity_ids:
        return []
    rows = session.execute(
        text(
            """
            SELECT e.id, e.name, e.type,
                   COUNT(m.id) AS mentions,
                   COUNT(DISTINCT m.document_id) AS documents
            FROM entities e
            LEFT JOIN mentions m ON m.entity_id = e.id
            WHERE e.id = ANY(CAST(:ids AS uuid[]))
            GROUP BY e.id
            ORDER BY documents DESC, mentions DESC, e.name
            """
        ),
        {"ids": entity_ids},
    ).all()
    return [
        {
            "id": entity_node_id(row.id),
            "kind": "entity",
            "label": row.name,
            "type": row.type,
            "weight": row.mentions,
            "documents": row.documents,
        }
        for row in rows
    ]


def _mention_edges(
    session: Session, document_ids: list[uuid.UUID], entity_ids: list[uuid.UUID]
) -> list[dict[str, Any]]:
    if not document_ids or not entity_ids:
        return []
    rows = session.execute(
        text(
            """
            SELECT document_id, entity_id, COUNT(*) AS passages
            FROM mentions
            WHERE document_id = ANY(CAST(:documents AS uuid[]))
              AND entity_id = ANY(CAST(:entities AS uuid[]))
            GROUP BY document_id, entity_id
            """
        ),
        {"documents": document_ids, "entities": entity_ids},
    ).all()
    return [
        {
            "id": f"m:{row.document_id}:{row.entity_id}",
            "source": doc_node_id(row.document_id),
            "target": entity_node_id(row.entity_id),
            "kind": "mentions",
            "weight": row.passages,
            "label": None,
        }
        for row in rows
    ]


def _relation_edges(session: Session, entity_ids: list[uuid.UUID]) -> list[dict[str, Any]]:
    if len(entity_ids) < 2:
        return []
    rows = session.execute(
        text(
            """
            SELECT source_id, target_id,
                   array_agg(DISTINCT predicate ORDER BY predicate) AS predicates,
                   COUNT(*) AS statements
            FROM relations
            WHERE source_id = ANY(CAST(:ids AS uuid[])) AND target_id = ANY(CAST(:ids AS uuid[]))
            GROUP BY source_id, target_id
            """
        ),
        {"ids": entity_ids},
    ).all()
    return [
        {
            "id": f"r:{row.source_id}:{row.target_id}",
            "source": entity_node_id(row.source_id),
            "target": entity_node_id(row.target_id),
            "kind": "relation",
            "weight": row.statements,
            "label": ", ".join(row.predicates[:3]),
        }
        for row in rows
    ]


def _similar_edges(session: Session, *, per_document: int) -> list[dict[str, Any]]:
    """Each document's nearest neighbours, as undirected edges without duplicates."""
    rows = session.execute(
        text(
            """
            SELECT a.id AS source, b.id AS target, 1 - (a.embedding <=> b.embedding) AS similarity
            FROM documents a
            JOIN LATERAL (
                SELECT o.id, o.embedding
                FROM documents o
                WHERE o.id <> a.id AND o.embedding IS NOT NULL AND o.status = :ready
                ORDER BY o.embedding <=> a.embedding
                LIMIT :k
            ) b ON true
            WHERE a.embedding IS NOT NULL AND a.status = :ready
            """
        ),
        {"ready": STATUS_READY, "k": per_document},
    ).all()
    edges: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        if row.similarity < SIMILARITY_FLOOR:
            continue
        pair = tuple(sorted((str(row.source), str(row.target))))
        edges.setdefault(pair, _similar_edge(row.source, row.target, float(row.similarity)))
    return list(edges.values())


def _similar_edge(source: uuid.UUID, target: uuid.UUID, similarity: float) -> dict[str, Any]:
    first, second = sorted((str(source), str(target)))
    return {
        "id": f"s:{first}:{second}",
        "source": f"doc:{first}",
        "target": f"doc:{second}",
        "kind": "similar",
        "weight": round(similarity, 3),
        "label": f"{similarity:.0%} similar",
    }

"""Hybrid retrieval over chunks, and semantic lookup of entities.

Two rankings are computed inside PostgreSQL and fused there:

* semantic - nearest neighbours of the query embedding (pgvector, cosine)
* lexical  - full-text matches ranked by ts_rank_cd

They are combined with reciprocal rank fusion, which needs no score
calibration: a chunk's score is the sum of 1 / (k + rank) over the rankings it
appears in. Vectors find paraphrases; full-text search finds the exact part
number or surname a vector blurs. Each hit reports both ranks, so the UI can
show why it was returned.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from pgvector.sqlalchemy import Vector
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from docintake.embeddings import Embedder
from docintake.models import EMBEDDING_DIM, STATUS_READY

SearchMode = Literal["hybrid", "semantic", "keyword"]

# The constant from the original reciprocal rank fusion paper.
RRF_K = 60
# An entity is offered as a search result if its name contains the query or
# its embedding is at least this close to it. Tuned for bge-small-en-v1.5:
# right matches measured 0.66 and up, near misses 0.64 and down.
ENTITY_SIMILARITY_FLOOR = 0.65
# The headings a passage opens with. `section` already carries them, so the
# highlighted excerpt is cut from the text below.
LEADING_HEADINGS = r"^(\s*#{1,6}[ \t]+[^\n]*\n)+"


@dataclass(frozen=True)
class ChunkHit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    ordinal: int
    section: str
    content: str
    # An excerpt of the passage's body with matched words wrapped in << >>.
    # None when no word in the body matched: vector-only hits, and passages
    # that matched on their headings alone.
    highlight: str | None
    score: float
    semantic_rank: int | None
    lexical_rank: int | None


@dataclass(frozen=True)
class EntityHit:
    id: uuid.UUID
    name: str
    type: str
    description: str
    documents: int
    similarity: float


_CHUNK_SEARCH = text(
    """
    WITH semantic AS (
        SELECT c.id, ROW_NUMBER() OVER (ORDER BY c.embedding <=> CAST(:qvec AS vector)) AS rank
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE c.embedding IS NOT NULL
          AND d.status = :ready
          AND (CAST(:document_id AS uuid) IS NULL OR c.document_id = CAST(:document_id AS uuid))
        ORDER BY c.embedding <=> CAST(:qvec AS vector)
        LIMIT :semantic_limit
    ),
    lexical AS (
        SELECT c.id,
               ROW_NUMBER() OVER (ORDER BY ts_rank_cd(c.tsv, q.query) DESC, c.id) AS rank
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        CROSS JOIN websearch_to_tsquery('english', :query) AS q(query)
        WHERE c.tsv @@ q.query
          AND d.status = :ready
          AND (CAST(:document_id AS uuid) IS NULL OR c.document_id = CAST(:document_id AS uuid))
        ORDER BY ts_rank_cd(c.tsv, q.query) DESC, c.id
        LIMIT :lexical_limit
    ),
    fused AS (
        SELECT COALESCE(s.id, l.id) AS id,
               s.rank AS semantic_rank,
               l.rank AS lexical_rank,
               COALESCE(1.0 / (:k + s.rank), 0) + COALESCE(1.0 / (:k + l.rank), 0) AS score
        FROM semantic s
        FULL OUTER JOIN lexical l ON l.id = s.id
    )
    SELECT c.id AS chunk_id,
           c.document_id,
           COALESCE(d.title, d.filename) AS document_title,
           c.ordinal,
           c.section,
           c.content,
           CASE WHEN f.lexical_rank IS NOT NULL THEN
               ts_headline(
                   'english',
                   regexp_replace(c.content, :leading_headings, ''),
                   websearch_to_tsquery('english', :query),
                   'StartSel=<<, StopSel=>>, MaxWords=45, MinWords=20, MaxFragments=2'
               )
           END AS highlight,
           f.score,
           f.semantic_rank,
           f.lexical_rank
    FROM fused f
    JOIN chunks c ON c.id = f.id
    JOIN documents d ON d.id = c.document_id
    ORDER BY f.score DESC, c.ordinal, c.id
    LIMIT :limit
    """
).bindparams(bindparam("qvec", type_=Vector(EMBEDDING_DIM)))

_ENTITY_SEARCH = text(
    """
    SELECT e.id, e.name, e.type, e.description,
           (SELECT COUNT(DISTINCT m.document_id) FROM mentions m WHERE m.entity_id = e.id)
               AS documents,
           1 - (e.embedding <=> CAST(:qvec AS vector)) AS similarity,
           e.name ILIKE :pattern AS name_match
    FROM entities e
    WHERE e.embedding IS NOT NULL
      AND (e.name ILIKE :pattern
           OR 1 - (e.embedding <=> CAST(:qvec AS vector)) >= :floor)
    ORDER BY name_match DESC, e.embedding <=> CAST(:qvec AS vector)
    LIMIT :limit
    """
).bindparams(bindparam("qvec", type_=Vector(EMBEDDING_DIM)))


def search_chunks(
    session: Session,
    embedder: Embedder,
    query: str,
    *,
    mode: SearchMode = "hybrid",
    limit: int = 10,
    candidates: int = 40,
    document_id: uuid.UUID | None = None,
) -> list[ChunkHit]:
    """Find the passages most relevant to `query`."""
    query = query.strip()
    if not query:
        return []
    rows = session.execute(
        _CHUNK_SEARCH,
        {
            "qvec": embedder.embed_query(query),
            "query": query,
            "leading_headings": LEADING_HEADINGS,
            "ready": STATUS_READY,
            "document_id": str(document_id) if document_id else None,
            "semantic_limit": 0 if mode == "keyword" else candidates,
            "lexical_limit": 0 if mode == "semantic" else candidates,
            "k": RRF_K,
            "limit": limit,
        },
    ).all()
    return [
        ChunkHit(
            chunk_id=row.chunk_id,
            document_id=row.document_id,
            document_title=row.document_title,
            ordinal=row.ordinal,
            section=row.section,
            content=row.content,
            highlight=row.highlight if row.highlight and "<<" in row.highlight else None,
            score=float(row.score),
            semantic_rank=row.semantic_rank,
            lexical_rank=row.lexical_rank,
        )
        for row in rows
    ]


def search_entities(
    session: Session, embedder: Embedder, query: str, *, limit: int = 8
) -> list[EntityHit]:
    """Find graph entities by name or by meaning."""
    query = query.strip()
    if not query:
        return []
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = session.execute(
        _ENTITY_SEARCH,
        {
            "qvec": embedder.embed_query(query),
            "pattern": f"%{escaped}%",
            "floor": ENTITY_SIMILARITY_FLOOR,
            "limit": limit,
        },
    ).all()
    return [
        EntityHit(
            id=row.id,
            name=row.name,
            type=row.type,
            description=row.description,
            documents=row.documents,
            similarity=float(row.similarity),
        )
        for row in rows
    ]

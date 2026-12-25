"""Documents in the library: adding, reading and removing them."""

from __future__ import annotations

import hashlib
import logging
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from docintake.config import Settings
from docintake.conversion import format_of
from docintake.models import STATUS_QUEUED, Chunk, Document, Entity, Mention, Relation
from docintake.services.graph import similar_documents
from docintake.services.knowledge import delete_orphan_entities, lock_graph

logger = logging.getLogger(__name__)


class UploadTooLarge(Exception):
    pass


def add_document(
    session: Session, settings: Settings, filename: str, data: bytes
) -> tuple[Document, bool]:
    """Store an uploaded file. Returns the document and whether it is new.

    Documents are identified by content hash, so uploading the same bytes again
    is idempotent: it returns the existing document instead of ingesting twice.
    """
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise UploadTooLarge(f"{filename} is larger than {settings.max_upload_mb} MB.")

    digest = hashlib.sha256(data).hexdigest()
    existing = session.scalar(select(Document).where(Document.sha256 == digest))
    if existing is not None:
        return existing, False

    # Only the base name is kept: an upload must not choose where it is written.
    name = Path(filename.replace("\\", "/")).name or "untitled"
    fmt = format_of(name)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    path = settings.upload_dir / (f"{digest}.{fmt}" if fmt.isalnum() else digest)
    path.write_bytes(data)

    document = Document(
        filename=name,
        source_format=fmt,
        sha256=digest,
        size_bytes=len(data),
        storage_path=str(path),
        status=STATUS_QUEUED,
        pipeline=[],
        warnings=[],
    )
    session.add(document)
    session.flush()
    return document, True


def delete_document(session: Session, document_id: uuid.UUID) -> bool:
    # Its entities may go with it, so this waits for any document being linked.
    lock_graph(session)
    document = session.get(Document, document_id)
    if document is None:
        return False
    path = Path(document.storage_path)
    session.delete(document)
    session.flush()
    delete_orphan_entities(session)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        # The row is what makes a document exist. A stored file that cannot be
        # removed is wasted space, not a reason to refuse the deletion.
        logger.warning("Could not remove the stored file %s", path, exc_info=True)
    return True


def list_documents(session: Session) -> list[dict[str, Any]]:
    chunks = select(func.count()).where(Chunk.document_id == Document.id).scalar_subquery()
    entities = (
        select(func.count(func.distinct(Mention.entity_id)))
        .where(Mention.document_id == Document.id)
        .scalar_subquery()
    )
    rows = session.execute(
        select(Document, chunks.label("chunks"), entities.label("entities")).order_by(
            # Files dropped together share a timestamp. Without the tie-breakers
            # their order is whatever the table scan yields, and it changes
            # every time one of them is updated.
            Document.created_at.desc(),
            Document.filename,
            Document.id,
        )
    ).all()
    return [document_summary(row.Document, row.chunks, row.entities) for row in rows]


def document_detail(session: Session, document_id: uuid.UUID) -> dict[str, Any] | None:
    document = session.get(Document, document_id)
    if document is None:
        return None
    chunk_count = session.scalar(
        select(func.count()).select_from(Chunk).where(Chunk.document_id == document_id)
    )
    entity_count = session.scalar(
        select(func.count(func.distinct(Mention.entity_id))).where(
            Mention.document_id == document_id
        )
    )
    top_entities = session.execute(
        select(Entity.id, Entity.name, Entity.type, func.count().label("mentions"))
        .join(Mention, Mention.entity_id == Entity.id)
        .where(Mention.document_id == document_id)
        .group_by(Entity.id)
        .order_by(func.count().desc(), Entity.name)
        .limit(40)
    ).all()
    return {
        **document_summary(document, chunk_count or 0, entity_count or 0),
        "summary": document.summary,
        "pipeline": document.pipeline,
        "warnings": document.warnings,
        "top_entities": [
            {"id": row.id, "name": row.name, "type": row.type, "mentions": row.mentions}
            for row in top_entities
        ],
        "similar": similar_documents(session, document_id, limit=5),
    }


def entity_detail(session: Session, entity_id: uuid.UUID) -> dict[str, Any] | None:
    entity = session.get(Entity, entity_id)
    if entity is None:
        return None
    documents = session.execute(
        select(
            Document.id,
            func.coalesce(Document.title, Document.filename).label("title"),
            func.count().label("mentions"),
        )
        .join(Mention, Mention.document_id == Document.id)
        .where(Mention.entity_id == entity_id)
        .group_by(Document.id)
        .order_by(func.count().desc())
    ).all()
    relations = session.execute(
        text(
            """
            SELECT r.predicate, r.evidence, r.source_id = :id AS outgoing,
                   o.id AS other_id, o.name AS other_name, o.type AS other_type,
                   d.id AS document_id, COALESCE(d.title, d.filename) AS document_title
            FROM relations r
            JOIN entities o
              ON o.id = CASE WHEN r.source_id = :id THEN r.target_id ELSE r.source_id END
            JOIN documents d ON d.id = r.document_id
            WHERE r.source_id = :id OR r.target_id = :id
            ORDER BY o.name, r.predicate
            LIMIT 60
            """
        ),
        {"id": entity_id},
    ).all()
    passages = session.execute(
        select(
            Chunk.id,
            Chunk.section,
            Chunk.content,
            Document.id.label("document_id"),
            func.coalesce(Document.title, Document.filename).label("document_title"),
        )
        .join(Mention, Mention.chunk_id == Chunk.id)
        .join(Document, Document.id == Chunk.document_id)
        .where(Mention.entity_id == entity_id)
        .order_by(Document.created_at, Chunk.ordinal)
        .limit(6)
    ).all()
    return {
        "id": entity.id,
        "name": entity.name,
        "type": entity.type,
        "description": entity.description,
        "documents": [
            {"id": row.id, "title": row.title, "mentions": row.mentions} for row in documents
        ],
        "relations": [
            {
                "predicate": row.predicate,
                "evidence": row.evidence,
                "outgoing": row.outgoing,
                "other": {"id": row.other_id, "name": row.other_name, "type": row.other_type},
                "document": {"id": row.document_id, "title": row.document_title},
            }
            for row in relations
        ],
        "passages": [
            {
                "chunk_id": row.id,
                "section": row.section,
                "content": row.content,
                "document": {"id": row.document_id, "title": row.document_title},
            }
            for row in passages
        ],
    }


def library_counts(session: Session) -> dict[str, int]:
    return {
        "documents": session.scalar(select(func.count()).select_from(Document)) or 0,
        "chunks": session.scalar(select(func.count()).select_from(Chunk)) or 0,
        "entities": session.scalar(select(func.count()).select_from(Entity)) or 0,
        "relations": session.scalar(select(func.count()).select_from(Relation)) or 0,
    }


def document_summary(document: Document, chunks: int, entities: int) -> dict[str, Any]:
    return {
        "id": document.id,
        "filename": document.filename,
        "title": document.title or document.filename,
        "source_format": document.source_format,
        "doc_type": document.doc_type,
        "size_bytes": document.size_bytes,
        "status": document.status,
        "stage": document.stage,
        "stage_done": document.stage_done,
        "stage_total": document.stage_total,
        "error": document.error,
        "route": document.route,
        "converter": document.converter,
        "chunks": chunks,
        "entities": entities,
        "created_at": document.created_at,
    }

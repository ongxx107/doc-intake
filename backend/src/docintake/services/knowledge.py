"""Writing extracted knowledge into the graph tables.

Entity resolution is deliberately simple and predictable: two surface forms are
the same entity when they normalise to the same key. "The West Region",
"West region" and "West regions" all land on one node.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from docintake.embeddings import Embedder
from docintake.models import Entity, Mention, Relation

_QUOTES = re.compile(r"[\"'“”‘’`]")
_NOT_NAME = re.compile(r"[^\w\s&+#./-]")
_ARTICLE = re.compile(r"^(?:the|a|an) ")
_KEEPS_S = ("ss", "us", "is", "as", "os")

# Key of the advisory lock that orders changes to the graph: "docintak" in
# ASCII. Any number nothing else in this database locks on would do.
_GRAPH_LOCK = 0x646F63696E74616B


def lock_graph(session: Session) -> None:
    """Take this transaction's turn at changing the graph, and keep it until it ends.

    Linking a document reads which entities exist, then points mentions at
    them. Removing orphans deletes the entities nothing points at. Run at the
    same moment, one undoes the other: a mention aimed at an entity that has
    just gone fails the link, and an entity removed a moment before its new
    mention commits takes that mention with it. A transaction that does
    either takes this lock, so they happen one at a time.

    Call it before the transaction changes any row. One that waited here
    while holding rows the lock's owner goes on to need would deadlock.
    """
    session.execute(select(func.pg_advisory_xact_lock(_GRAPH_LOCK)))


def entity_key(name: str) -> str:
    """Normalise an entity name to the key that identifies it."""
    text = unicodedata.normalize("NFKC", name).casefold()
    text = _QUOTES.sub("", text)
    text = _NOT_NAME.sub(" ", text)
    # Trailing punctuation goes before the plural does, or "Instruments." and
    # "Instruments" would part ways.
    text = _ARTICLE.sub("", " ".join(text.split())).strip(" .-/")
    words = text.split(" ")
    words[-1] = _singular(words[-1])
    return " ".join(words)


def _singular(word: str) -> str:
    if len(word) <= 4 or not word.endswith("s") or word.endswith(_KEEPS_S):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1]


def normalise_predicate(predicate: str) -> str:
    return " ".join(predicate.replace("_", " ").lower().split())[:64]


@dataclass(frozen=True)
class KnowledgeStats:
    entities: int
    new_entities: int
    relations: int


def store_knowledge(
    session: Session,
    embedder: Embedder,
    document_id: uuid.UUID,
    extractions: list[dict[str, Any]],
) -> KnowledgeStats:
    """Merge one document's extracted entities and relations into the graph.

    `extractions` holds one item per chunk: {"chunk_id", "entities", "relations"}.
    Safe to run concurrently for different documents: it takes the graph lock,
    so they are merged one at a time, and never while orphans are being removed.
    """
    # First mention wins for the display name, type and description.
    candidates: dict[str, dict[str, str]] = {}
    for extraction in extractions:
        for entity in extraction["entities"]:
            key = entity_key(entity["name"])
            if key:
                candidates.setdefault(key, entity)
    if not candidates:
        return KnowledgeStats(0, 0, 0)

    lock_graph(session)
    known = set(session.scalars(select(Entity.key).where(Entity.key.in_(candidates))))
    missing = [key for key in candidates if key not in known]
    if missing:
        vectors = embedder.embed_documents([_entity_text(candidates[key]) for key in missing])
        session.execute(
            insert(Entity)
            .values(
                [
                    {
                        "name": candidates[key]["name"].strip(),
                        "key": key,
                        "type": candidates[key]["type"],
                        "description": candidates[key]["description"].strip(),
                        "embedding": vector,
                    }
                    for key, vector in zip(missing, vectors, strict=True)
                ]
            )
            .on_conflict_do_nothing(index_elements=[Entity.key])
        )

    ids: dict[str, uuid.UUID] = dict(
        session.execute(select(Entity.key, Entity.id).where(Entity.key.in_(candidates))).all()
    )

    mentions: list[dict[str, Any]] = []
    relations: list[dict[str, Any]] = []
    for extraction in extractions:
        chunk_id = uuid.UUID(str(extraction["chunk_id"]))
        seen: set[uuid.UUID] = set()
        for entity in extraction["entities"]:
            entity_id = ids.get(entity_key(entity["name"]))
            if entity_id is not None and entity_id not in seen:
                seen.add(entity_id)
                mentions.append(
                    {"entity_id": entity_id, "chunk_id": chunk_id, "document_id": document_id}
                )
        for relation in extraction["relations"]:
            source = ids.get(entity_key(relation["source"]))
            target = ids.get(entity_key(relation["target"]))
            predicate = normalise_predicate(relation["predicate"])
            # A relation is only kept between two entities of the same passage.
            if source in seen and target in seen and source != target and predicate:
                relations.append(
                    {
                        "source_id": source,
                        "target_id": target,
                        "predicate": predicate,
                        "evidence": relation["evidence"].strip(),
                        "chunk_id": chunk_id,
                        "document_id": document_id,
                    }
                )

    if mentions:
        session.execute(insert(Mention).values(mentions).on_conflict_do_nothing())
    stored_relations = 0
    if relations:
        result = session.execute(
            insert(Relation).values(relations).on_conflict_do_nothing().returning(Relation.id)
        )
        stored_relations = len(result.all())

    return KnowledgeStats(entities=len(ids), new_entities=len(missing), relations=stored_relations)


def delete_orphan_entities(session: Session) -> int:
    """Remove entities no remaining chunk mentions. Returns how many went.

    The caller holds the graph lock, taken before it removed the mentions.
    """
    result = session.execute(delete(Entity).where(~exists().where(Mention.entity_id == Entity.id)))
    return result.rowcount or 0


def _entity_text(entity: dict[str, str]) -> str:
    description = entity["description"].strip()
    return f"{entity['name']}: {description}" if description else entity["name"]

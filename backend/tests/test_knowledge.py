"""Entity resolution and writing extracted knowledge into the graph tables."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from docintake.embeddings import HashEmbedder
from docintake.models import Chunk, Document, Entity, Mention, Relation
from docintake.services.knowledge import (
    delete_orphan_entities,
    entity_key,
    normalise_predicate,
    store_knowledge,
)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("West Region", "the west region"),
        ("West Region", "West regions"),
        ("“Kestrel S2”", "kestrel s2"),
        ("Kestrel  S2", "KESTREL S2"),
        ("Saltmarsh Instruments", "Saltmarsh Instruments."),
        ("Policies", "policy"),
        ("An Incident", "incident"),
    ],
)
def test_surface_forms_of_one_entity_share_a_key(first, second):
    assert entity_key(first) == entity_key(second)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Kestrel S2", "Kestrel S3"),
        ("C++", "C#"),
        ("Node.js", "Node"),
        ("R&D", "RD"),
        ("Atlas", "Atla"),  # a short word ending in s is not a plural
        ("Analysis", "Analysi"),
    ],
)
def test_different_entities_keep_different_keys(first, second):
    assert entity_key(first) != entity_key(second)


def test_a_name_made_only_of_punctuation_has_no_key():
    assert entity_key("—") == ""
    assert entity_key("  ") == ""


def test_predicates_are_normalised():
    assert normalise_predicate("  Reports_To ") == "reports to"
    assert len(normalise_predicate("x" * 200)) == 64


@pytest.fixture
def document(context):
    """A stored document with two chunks, ready to have knowledge attached."""
    with context.db.session() as session:
        document = Document(
            filename="notes.md",
            source_format="md",
            sha256="0" * 64,
            size_bytes=1,
            storage_path="notes.md",
            status="ready",
            pipeline=[],
            warnings=[],
        )
        document.chunks = [
            Chunk(ordinal=0, section="", content="first"),
            Chunk(ordinal=1, section="", content="second"),
        ]
        session.add(document)
        session.flush()
        return document.id, [chunk.id for chunk in document.chunks]


def entity(name: str, kind: str = "product") -> dict[str, str]:
    return {"name": name, "type": kind, "description": f"{name} is a thing."}


def relation(source: str, target: str, predicate: str = "runs on") -> dict[str, str]:
    return {"source": source, "target": target, "predicate": predicate, "evidence": "it says so"}


def test_variants_of_a_name_become_one_entity_mentioned_in_both_chunks(context, document):
    document_id, (first, second) = document
    extractions = [
        {"chunk_id": str(first), "entities": [entity("Kestrel S2")], "relations": []},
        {"chunk_id": str(second), "entities": [entity("the kestrel s2")], "relations": []},
    ]

    with context.db.session() as session:
        stats = store_knowledge(session, HashEmbedder(), document_id, extractions)

    assert (stats.entities, stats.new_entities) == (1, 1)
    with context.db.session() as session:
        stored = session.scalars(select(Entity)).all()
        assert [e.name for e in stored] == ["Kestrel S2"]  # first mention names it
        assert stored[0].embedding is not None
        mentions = session.scalars(select(Mention.chunk_id)).all()
        assert set(mentions) == {first, second}


def test_a_relation_needs_both_ends_in_the_same_passage(context, document):
    document_id, (first, second) = document
    extractions = [
        {
            "chunk_id": str(first),
            "entities": [entity("Harbor"), entity("PostgreSQL", "technology")],
            "relations": [
                relation("Harbor", "PostgreSQL", "Runs_On"),
                relation("Harbor", "Kubernetes"),  # never listed as an entity
                relation("Harbor", "harbor"),  # an entity related to itself
            ],
        },
        {
            "chunk_id": str(second),
            "entities": [entity("Harbor")],
            # PostgreSQL exists, but this passage did not mention it.
            "relations": [relation("Harbor", "PostgreSQL")],
        },
    ]

    with context.db.session() as session:
        stats = store_knowledge(session, HashEmbedder(), document_id, extractions)

    assert stats.relations == 1
    with context.db.session() as session:
        stored = session.scalars(select(Relation)).one()
        assert stored.predicate == "runs on"
        assert stored.chunk_id == first


def test_storing_the_same_knowledge_twice_changes_nothing(context, document):
    document_id, (first, _) = document
    extractions = [
        {
            "chunk_id": str(first),
            "entities": [entity("Harbor"), entity("PostgreSQL")],
            "relations": [relation("Harbor", "PostgreSQL")],
        }
    ]

    with context.db.session() as session:
        store_knowledge(session, HashEmbedder(), document_id, extractions)
    with context.db.session() as session:
        again = store_knowledge(session, HashEmbedder(), document_id, extractions)

    assert (again.entities, again.new_entities, again.relations) == (2, 0, 0)
    with context.db.session() as session:
        assert len(session.scalars(select(Entity)).all()) == 2
        assert len(session.scalars(select(Mention)).all()) == 2
        assert len(session.scalars(select(Relation)).all()) == 1


def test_entities_nothing_mentions_any_more_are_removed(context, document):
    document_id, (first, second) = document
    extractions = [
        {"chunk_id": str(first), "entities": [entity("Harbor")], "relations": []},
        {"chunk_id": str(second), "entities": [entity("PostgreSQL")], "relations": []},
    ]
    with context.db.session() as session:
        store_knowledge(session, HashEmbedder(), document_id, extractions)

    with context.db.session() as session:
        session.delete(session.get(Chunk, second))
        session.flush()
        removed = delete_orphan_entities(session)

    assert removed == 1
    with context.db.session() as session:
        assert session.scalars(select(Entity.name)).all() == ["Harbor"]

"""Two transactions changing the graph at the same moment.

Each test stops one transaction part-way, starts the other, and lets the first
finish only once the second is seen waiting for its turn.
"""

from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from docintake.embeddings import HashEmbedder
from docintake.models import Chunk, Entity, Mention
from docintake.services.knowledge import KnowledgeStats, lock_graph, store_knowledge
from docintake.services.library import delete_document
from fakes import VOCABULARY
from helpers import ingest, wait_until_done

RIVAL = "BlueCurrent Systems"  # of the samples, only the interview mentions it


def link(session: Session, document: dict, name: str) -> KnowledgeStats:
    """What the link step does for a document whose first passage mentions `name`."""
    document_id = uuid.UUID(document["id"])
    passage = session.scalar(
        select(Chunk.id).where(Chunk.document_id == document_id).order_by(Chunk.ordinal).limit(1)
    )
    found = {"name": name, "type": "organization", "description": f"{name} is a company."}
    extraction = {"chunk_id": str(passage), "entities": [found], "relations": []}
    return store_knowledge(session, HashEmbedder(), document_id, [extraction])


def wait_for_a_queue(context, timeout: float = 10.0) -> None:
    """Return once another transaction is waiting for the graph lock."""
    waiting = text(
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted "
        "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
    )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with context.db.session() as session:
            if session.scalar(waiting):
                return
        time.sleep(0.02)
    raise AssertionError("Nothing waited for the graph lock.")


def documents_mentioning(context, name: str) -> set[str]:
    with context.db.session() as session:
        owners = session.scalars(
            select(Mention.document_id)
            .join(Entity, Entity.id == Mention.entity_id)
            .where(Entity.name == name)
        )
        return {str(owner) for owner in owners}


def test_a_retry_waits_for_a_document_being_linked_to_its_entities(
    client, context, monkeypatch, samples
):
    interview = ingest(client, samples["html"])
    datasheet = ingest(client, samples["pdf"])

    # The datasheet's link step, stopped just before it commits a mention of the rival.
    with context.db.session() as linking:
        link(linking, datasheet, RIVAL)
        # Meanwhile the interview is read again, and this time the model misses the name.
        monkeypatch.delitem(VOCABULARY, RIVAL)
        client.post(f"/api/documents/{interview['id']}/retry")
        wait_for_a_queue(context)

    assert wait_until_done(client, interview["id"])["status"] == "ready"
    # Had the retry gone ahead, it would have found an entity nothing mentioned
    # yet, removed it, and taken the datasheet's new mention with it.
    assert documents_mentioning(context, RIVAL) == {datasheet["id"]}


def test_linking_waits_for_a_delete_that_is_removing_its_entities(client, context, samples):
    interview = ingest(client, samples["html"])
    datasheet = ingest(client, samples["pdf"])

    def link_the_datasheet() -> KnowledgeStats:
        with context.db.session() as session:
            return link(session, datasheet, RIVAL)

    with ThreadPoolExecutor(max_workers=1) as pool:
        # The interview's deletion, stopped just before it commits: the rival is
        # gone, but so far only as this transaction sees it.
        with context.db.session() as deleting:
            assert delete_document(deleting, uuid.UUID(interview["id"]))
            linked = pool.submit(link_the_datasheet)
            wait_for_a_queue(context)
        stats = linked.result(timeout=30)

    # Had the link gone ahead, it would have aimed its mention at the entity
    # on its way out, and failed when the deletion committed.
    assert stats.new_entities == 1
    assert documents_mentioning(context, RIVAL) == {datasheet["id"]}


def test_deleting_a_document_while_it_is_being_linked_waits_its_turn(client, context, samples):
    datasheet = ingest(client, samples["pdf"])

    with ThreadPoolExecutor(max_workers=1) as pool:
        with context.db.session() as linking:
            lock_graph(linking)  # its link step has begun, and has written nothing yet
            deleted = pool.submit(client.delete, f"/api/documents/{datasheet['id']}")
            wait_for_a_queue(context)
            # The delete has to queue before it removes anything. Had it taken
            # the document first, this write would wait for that row while the
            # delete waited for the lock: a deadlock.
            link(linking, datasheet, RIVAL)
        assert deleted.result(timeout=30).status_code == 204

    counts = client.get("/api/health").json()["counts"]
    assert counts == {"documents": 0, "chunks": 0, "entities": 0, "relations": 0}

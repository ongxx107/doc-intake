"""Removing documents, asking an empty library, and schema drift."""

from __future__ import annotations

import uuid
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, func, select

from docintake.models import Base, Chunk, Entity, Mention, Relation
from docintake.workflows.ask import NO_CONTEXT_ANSWER
from fakes import ANSWER_TOKENS
from helpers import ingest, sse_events


def names(context) -> set[str]:
    with context.db.session() as session:
        return set(session.scalars(select(Entity.name)))


def test_deleting_a_document_removes_its_file_chunks_and_private_entities(client, context, samples):
    interview = ingest(client, samples["html"])
    datasheet = ingest(client, samples["pdf"])
    assert "BlueCurrent Systems" in names(context)  # only the interview mentions it
    stored = list(context.settings.upload_dir.iterdir())
    assert len(stored) == 2

    response = client.delete(f"/api/documents/{interview['id']}")

    assert response.status_code == 204
    assert [d["id"] for d in client.get("/api/documents").json()] == [datasheet["id"]]
    remaining = names(context)
    # Entities the other document also mentions survive; the rest go.
    assert "Kestrel S2" in remaining
    assert "BlueCurrent Systems" not in remaining
    assert [path.suffix for path in context.settings.upload_dir.iterdir()] == [".pdf"]
    with context.db.session() as session:
        for model in (Chunk, Mention, Relation):
            owners = set(session.scalars(select(model.document_id)))
            assert owners <= {uuid.UUID(datasheet["id"])}, model.__name__


def test_deleting_the_last_document_leaves_nothing_behind(client, context, samples):
    detail = ingest(client, samples["docx"])

    client.delete(f"/api/documents/{detail['id']}")

    counts = client.get("/api/health").json()["counts"]
    assert counts == {"documents": 0, "chunks": 0, "entities": 0, "relations": 0}
    with context.db.session() as session:
        assert session.scalar(select(func.count()).select_from(Mention)) == 0
    assert client.get("/api/graph").json() == {"nodes": [], "edges": []}


def test_a_document_is_still_deleted_when_its_file_cannot_be_removed(client, samples, monkeypatch):
    detail = ingest(client, samples["md"])

    def refuse(self, missing_ok=False):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "unlink", refuse)

    assert client.delete(f"/api/documents/{detail['id']}").status_code == 204
    assert client.get("/api/documents").json() == []


def test_a_deleted_file_can_be_uploaded_again(client, samples):
    first = ingest(client, samples["md"])
    client.delete(f"/api/documents/{first['id']}")

    second = ingest(client, samples["md"])

    assert second["status"] == "ready"
    assert second["id"] != first["id"]


def test_unknown_documents_are_not_found(client):
    missing = uuid.uuid4()

    assert client.get(f"/api/documents/{missing}").status_code == 404
    assert client.get(f"/api/documents/{missing}/markdown").status_code == 404
    assert client.post(f"/api/documents/{missing}/retry").status_code == 404
    assert client.delete(f"/api/documents/{missing}").status_code == 404
    assert client.get("/api/documents/not-a-uuid").status_code == 422


def test_asking_an_empty_library_says_so_without_calling_the_model(client, llm):
    response = client.post("/api/ask", json={"question": "What was Q3 revenue?"})

    events = sse_events(response.text)
    assert [name for name, _ in events] == ["step", "sources", "token", "done"]
    assert events[1][1]["sources"] == []
    assert events[2][1]["text"] == NO_CONTEXT_ANSWER
    assert llm.calls["answer"] == 0


def test_asking_works_as_soon_as_one_document_is_in(client, samples):
    ingest(client, samples["txt"])

    response = client.post("/api/ask", json={"question": "Was any data lost in the outage?"})

    events = sse_events(response.text)
    tokens = [data["text"] for name, data in events if name == "token"]
    assert tokens == ANSWER_TOKENS


def test_asking_without_a_model_explains_what_to_configure(client_without_model):
    response = client_without_model.post("/api/ask", json={"question": "Anything?"})

    assert response.status_code == 503
    assert "ANTHROPIC_API_KEY" in response.json()["detail"]


def test_the_migrations_produce_exactly_the_schema_the_models_describe(database_url):
    engine = create_engine(database_url)
    with engine.connect() as connection:
        drift = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    engine.dispose()

    assert drift == []


def test_the_sample_generator_writes_one_file_per_supported_family(samples):
    assert set(samples) == {"docx", "pdf", "md", "pptx", "xlsx", "html", "txt"}
    assert all(isinstance(path, Path) and path.stat().st_size > 0 for path in samples.values())

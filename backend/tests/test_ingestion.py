"""The ingestion workflow, driven through the HTTP API."""

from __future__ import annotations

import logging
import threading
from contextlib import ExitStack
from pathlib import Path

from fpdf import FPDF
from sqlalchemy import exists, func, select

from docintake.models import Chunk, Document, Entity, Mention, Relation
from docintake.services.ingestion import PIPELINE_STEPS
from fakes import VOCABULARY
from helpers import ingest, steps, upload, wait_until_done


def count(context, model) -> int:
    with context.db.session() as session:
        return session.scalar(select(func.count()).select_from(model))


def entity_names(context) -> set[str]:
    with context.db.session() as session:
        return set(session.scalars(select(Entity.name)))


def errors(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]


def survey(folder: Path, sites: int = 12) -> Path:
    """A report of one passage per site: more than the model reads at once."""
    readings = " ".join(f"Kestrel S2 reading {n} was within tolerance." for n in range(1, 31))
    path = folder / "survey.md"
    path.write_text(
        "# Buoy survey\n\n" + "\n\n".join(f"## Site {n}\n\n{readings}" for n in range(1, sites + 1))
    )
    return path


class Held:
    """Calls to one method of a test double, kept waiting until they are let go."""

    def __init__(self, monkeypatch, double, method: str) -> None:
        self._arrived = threading.Semaphore(0)
        self._let_go = threading.Event()
        original = getattr(double, method)

        def held(*args, **kwargs):
            self._arrived.release()
            assert self._let_go.wait(timeout=10)
            return original(*args, **kwargs)

        monkeypatch.setattr(double, method, held)

    def wait_for(self, calls: int) -> None:
        for _ in range(calls):
            assert self._arrived.acquire(timeout=10), "The pipeline never got this far."

    def let_go(self) -> None:
        self._let_go.set()


def test_a_word_document_goes_through_every_step(client, context, llm, samples):
    detail = ingest(client, samples["docx"])

    assert detail["status"] == "ready"
    assert (detail["route"], detail["converter"]) == ("convert", "markitdown")
    assert detail["title"] == "Q3 2026 Business Review"
    assert detail["summary"] == "A document about Q3 2026 Business Review."
    assert detail["doc_type"] == "test document"
    assert detail["stage"] is None and detail["error"] is None
    assert detail["warnings"] == []

    # One log entry per step, in order, each with a duration and a description.
    assert [entry["step"] for entry in detail["pipeline"]] == PIPELINE_STEPS
    assert all(entry["status"] == "done" for entry in detail["pipeline"])
    assert all(entry["ms"] is not None and entry["detail"] for entry in detail["pipeline"])

    # One extraction call per chunk, fanned out by the workflow.
    assert detail["chunks"] >= 2
    assert llm.calls["extract"] == detail["chunks"]
    assert llm.calls["profile"] == 1

    names = {entity["name"] for entity in detail["top_entities"]}
    assert {"Kestrel S2", "Harbor", "Fjordline Aquaculture", "Priya Nair"} <= names
    assert detail["entities"] == len(names)
    assert count(context, Relation) > 0


def test_the_markdown_the_model_saw_can_be_read_back(client, samples):
    detail = ingest(client, samples["docx"])

    response = client.get(f"/api/documents/{detail['id']}/markdown")

    assert response.status_code == 200
    assert response.json()["title"] == "Q3 2026 Business Review"
    assert "| Iberia | 410 | 300 | 36.7% |" in response.json()["markdown"]


def test_every_chunk_gets_a_vector_and_the_document_gets_their_mean(client, context, samples):
    detail = ingest(client, samples["html"])

    with context.db.session() as session:
        chunks = session.scalars(select(Chunk).order_by(Chunk.ordinal)).all()
        assert len(chunks) == detail["chunks"]
        assert all(chunk.embedding is not None and len(chunk.embedding) == 384 for chunk in chunks)
        assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))
        assert chunks[0].section.startswith("Customer interview: Fjordline Aquaculture")
        assert chunks[0].document.embedding is not None


def test_text_formats_skip_conversion(client, samples):
    markdown = ingest(client, samples["md"])
    plain = ingest(client, samples["txt"])

    for detail in (markdown, plain):
        assert detail["status"] == "ready"
        assert (detail["route"], detail["converter"]) == ("native", None)
        # Reading the file still shows as the convert step, so every document
        # has the same seven steps.
        assert [entry["step"] for entry in detail["pipeline"]] == PIPELINE_STEPS
    assert "already text" in markdown["pipeline"][0]["detail"]
    assert markdown["title"] == "Harbor Platform Architecture"


def test_an_unsupported_format_is_refused_with_the_list_of_supported_ones(
    client, context, llm, tmp_path
):
    path = tmp_path / "diagram.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)

    detail = ingest(client, path)

    assert detail["status"] == "unsupported"
    assert detail["route"] == "unsupported"
    assert "'.png' is not a format I can read" in detail["error"]
    for fmt in ("docx", "pdf", "pptx", "xlsx", "md"):
        assert fmt in detail["error"]
    assert steps(detail) == {"inspect": "done"}
    assert count(context, Chunk) == 0
    assert not llm.calls  # the model is never asked about a file nobody can read


def test_uploading_the_same_bytes_again_returns_the_existing_document(client, context, samples):
    first = ingest(client, samples["md"])

    again = upload(client, samples["md"], name="renamed-copy.md")

    assert again["created"] is False
    assert again["document"]["id"] == first["id"]
    assert again["document"]["filename"] == samples["md"].name
    assert len(client.get("/api/documents").json()) == 1
    assert count(context, Chunk) == first["chunks"]


def test_several_files_can_be_uploaded_at_once(client, samples):
    with samples["md"].open("rb") as first, samples["txt"].open("rb") as second:
        response = client.post(
            "/api/documents",
            files=[("files", ("a.md", first)), ("files", ("b.txt", second))],
        )

    results = response.json()["results"]
    assert [result["created"] for result in results] == [True, True]
    for result in results:
        assert wait_until_done(client, result["document"]["id"])["status"] == "ready"


def test_a_renamed_file_fails_at_inspection_with_a_message_for_the_user(client, tmp_path):
    path = tmp_path / "report.pdf"
    path.write_text("Not actually a PDF.")

    detail = ingest(client, path)

    assert detail["status"] == "failed"
    assert detail["error"] == "The file has a .pdf extension but is not a PDF."
    assert detail["pipeline"] == [
        {"step": "inspect", "status": "failed", "ms": None, "detail": detail["error"]}
    ]


def test_a_scanned_pdf_fails_at_conversion_and_says_what_to_do(client, tmp_path):
    pdf = FPDF(format="A4")
    pdf.add_page()
    pdf.rect(20, 20, 120, 80, style="F")
    path = tmp_path / "scan.pdf"
    pdf.output(str(path))

    detail = ingest(client, path)

    assert detail["status"] == "failed"
    assert "no text layer" in detail["error"] and "OCR" in detail["error"]
    assert steps(detail) == {"inspect": "done", "convert": "failed"}


def test_a_file_with_nothing_in_it_fails_instead_of_becoming_an_empty_document(client, tmp_path):
    path = tmp_path / "blank.txt"
    path.write_text("   \n\n  \n")

    detail = ingest(client, path)

    assert detail["status"] == "failed"
    assert detail["error"] == "The document contains no readable text."


def test_without_a_model_documents_are_still_converted_indexed_and_searchable(
    client_without_model, samples
):
    client = client_without_model

    detail = ingest(client, samples["pdf"])

    assert detail["status"] == "ready"
    assert steps(detail) == {
        "inspect": "done",
        "convert": "done",
        "chunk": "done",
        "embed": "done",
        "profile": "done",
        "extract": "skipped",
        "link": "skipped",
    }
    # The title comes from the document itself.
    assert detail["title"] == "Kestrel S2 Water Quality Buoy"
    assert detail["summary"] is None
    assert detail["entities"] == 0
    hits = client.get("/api/search", params={"q": "dissolved oxygen accuracy"}).json()
    assert hits["passages"][0]["document_id"] == detail["id"]
    assert client.get("/api/health").json()["llm"] is False


def test_without_a_title_heading_the_filename_is_the_title(client_without_model, samples):
    spreadsheet = ingest(client_without_model, samples["xlsx"])
    plain = ingest(client_without_model, samples["txt"])

    assert spreadsheet["title"] == "sales pipeline"
    assert plain["title"] == "incident review 2026 09 14"


def test_one_passage_failing_extraction_costs_a_warning_not_the_document(client, llm, samples):
    llm.fail_extraction_on = "Renewal risk"

    detail = ingest(client, samples["html"])

    assert detail["status"] == "ready"
    assert detail["warnings"] == [
        "Extraction skipped for a passage: The model declined to process this passage."
    ]
    assert detail["entities"] > 0


def test_a_failed_summary_falls_back_to_the_documents_own_title(client, llm, samples):
    llm.fail_profile = True

    detail = ingest(client, samples["md"])

    assert detail["status"] == "ready"
    assert detail["title"] == "Harbor Platform Architecture"
    assert detail["summary"] is None
    assert detail["warnings"] == ["Summary skipped: The model is unavailable."]


def test_retrying_a_document_replaces_its_chunks_and_knowledge(client, context, samples):
    first = ingest(client, samples["html"])
    before = (count(context, Chunk), count(context, Entity), count(context, Mention))

    response = client.post(f"/api/documents/{first['id']}/retry")
    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    second = wait_until_done(client, first["id"])

    assert second["status"] == "ready"
    assert [entry["step"] for entry in second["pipeline"]] == PIPELINE_STEPS
    assert (count(context, Chunk), count(context, Entity), count(context, Mention)) == before


def test_retrying_a_document_forgets_what_it_no_longer_mentions(
    client, context, monkeypatch, samples
):
    interview = ingest(client, samples["html"])
    ingest(client, samples["pdf"])
    assert "BlueCurrent Systems" in entity_names(context)  # only the interview mentions it

    # A model does not read a document the same way twice. This time it misses a name.
    monkeypatch.delitem(VOCABULARY, "BlueCurrent Systems")
    client.post(f"/api/documents/{interview['id']}/retry")
    assert wait_until_done(client, interview["id"])["status"] == "ready"

    remaining = entity_names(context)
    assert "BlueCurrent Systems" not in remaining
    # What it still mentions stays, whether the datasheet shares it or not.
    assert {"Kestrel S2", "Fjordline Aquaculture"} <= remaining
    with context.db.session() as session:
        unmentioned = select(Entity.name).where(~exists().where(Mention.entity_id == Entity.id))
        assert session.scalars(unmentioned).all() == []


def test_files_uploaded_together_are_listed_in_an_order_that_does_not_move(client, samples):
    # One request is one transaction, so all four get the same creation time.
    order = [("c.md", "md"), ("a.txt", "txt"), ("d.html", "html"), ("b.pdf", "pdf")]
    with ExitStack() as stack:
        files = [
            ("files", (name, stack.enter_context(samples[fmt].open("rb")))) for name, fmt in order
        ]
        response = client.post("/api/documents", files=files)
    ids = {r["document"]["filename"]: r["document"]["id"] for r in response.json()["results"]}
    for document_id in ids.values():
        assert wait_until_done(client, document_id)["status"] == "ready"

    def listed() -> list[str]:
        return [document["filename"] for document in client.get("/api/documents").json()]

    def on_the_map() -> list[str]:
        nodes = client.get("/api/graph").json()["nodes"]
        return [node["id"] for node in nodes if node["kind"] == "document"]

    by_name = ["a.txt", "b.pdf", "c.md", "d.html"]
    assert listed() == by_name
    assert on_the_map() == [f"doc:{ids[name]}" for name in by_name]

    # Rewriting a row moves it within the table, which is what used to reshuffle the list.
    for name in ("d.html", "a.txt"):
        client.post(f"/api/documents/{ids[name]}/retry")
        assert wait_until_done(client, ids[name])["status"] == "ready"
        assert listed() == by_name
        assert on_the_map() == [f"doc:{ids[name]}" for name in by_name]


def test_an_upload_over_the_size_limit_is_rejected(client, context, samples):
    context.settings.max_upload_mb = 0

    with samples["md"].open("rb") as handle:
        response = client.post("/api/documents", files=[("files", ("big.md", handle))])

    assert response.status_code == 413
    assert "larger than 0 MB" in response.json()["detail"]
    assert client.get("/api/documents").json() == []


def test_an_upload_cannot_choose_where_it_is_stored(client, context, samples):
    result = upload(client, samples["md"], name="../../outside/evil.md")
    wait_until_done(client, result["document"]["id"])

    assert result["document"]["filename"] == "evil.md"
    stored = list(context.settings.upload_dir.iterdir())
    assert len(stored) == 1
    assert stored[0].parent == context.settings.upload_dir
    assert not (Path(context.settings.data_dir).parent / "outside").exists()


def test_documents_left_unfinished_by_a_restart_are_picked_up_again(client, context, samples):
    result = upload(client, samples["md"])
    document_id = result["document"]["id"]
    wait_until_done(client, document_id)
    with context.db.session() as session:
        session.get(Document, document_id).status = "processing"

    assert context.ingestion.resume_unfinished() == 1

    assert wait_until_done(client, document_id)["status"] == "ready"


def test_deleting_a_document_stops_the_reading_of_its_passages(
    client, context, llm, monkeypatch, tmp_path, caplog
):
    at_once = context.settings.extraction_concurrency
    reading = Held(monkeypatch, llm, "extract")
    document = upload(client, survey(tmp_path))["document"]
    reading.wait_for(at_once)  # the model is busy, and the other passages wait their turn
    assert count(context, Chunk) > 2 * at_once

    assert client.delete(f"/api/documents/{document['id']}").status_code == 204
    reading.let_go()
    context.ingestion.shutdown(wait=True)  # returns once the run has ended

    # What the model was already reading cannot be taken back. Nothing else is started.
    assert llm.calls["extract"] == at_once
    assert errors(caplog) == []
    assert [count(context, model) for model in (Document, Chunk, Entity, Mention)] == [0, 0, 0, 0]


def test_a_step_that_fails_because_its_document_was_deleted_is_not_an_error(
    client, context, llm, monkeypatch, samples, caplog
):
    embedding = Held(monkeypatch, context.embedder, "embed_documents")
    document = upload(client, samples["md"])["document"]
    embedding.wait_for(1)

    assert client.delete(f"/api/documents/{document['id']}").status_code == 204
    embedding.let_go()  # to find that the passages it has vectors for are gone
    context.ingestion.shutdown(wait=True)

    assert errors(caplog) == []
    assert not llm.calls
    assert [count(context, model) for model in (Document, Chunk)] == [0, 0]


def test_the_service_describes_itself(client):
    health = client.get("/api/health").json()
    formats = client.get("/api/formats").json()["formats"]
    diagrams = client.get("/api/workflows").json()

    assert health["status"] == "ok" and health["llm"] is True
    assert health["embedding_model"] == "hash"
    assert health["pipeline_steps"] == PIPELINE_STEPS
    assert {"format": "pdf", "route": "convert", "converter": "pdf-layout"} in formats
    assert {"format": "md", "route": "native", "converter": None} in formats
    # The diagrams are drawn from the compiled graphs, so they cannot go stale.
    assert "inspect -. &nbsp;unsupported&nbsp; .-> refuse" in diagrams["ingest"]
    assert "plan_extraction -.-> extract" in diagrams["ingest"]
    assert "retrieve -.-> expand" in diagrams["ask"]

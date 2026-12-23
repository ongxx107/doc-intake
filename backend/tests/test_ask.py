"""The question-answering workflow, over the sample library."""

from __future__ import annotations

from fakes import ANSWER_TOKENS
from helpers import sse_events


def ask(library, question: str, **body) -> list[tuple[str, dict]]:
    response = library.client.post("/api/ask", json={"question": question, **body})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return sse_events(response.text)


def test_an_answer_streams_as_steps_then_sources_then_tokens(library):
    events = ask(library, "Why might Fjordline Aquaculture not renew?")

    names = [name for name, _ in events]
    assert names == ["step", "step", "step", "sources", "token", "token", "token", "done"]
    assert [data["step"] for name, data in events if name == "step"] == [
        "retrieve",
        "expand",
        "generate",
    ]
    assert [data["text"] for name, data in events if name == "token"] == ANSWER_TOKENS


def test_the_model_is_given_exactly_the_sources_the_user_is_shown(library):
    events = ask(library, "What does the wiper retrofit change for Fjordline?")

    shown = next(data["sources"] for name, data in events if name == "sources")
    given = library.llm.sources[-1]
    assert [source["index"] for source in shown] == list(range(1, len(shown) + 1))
    assert [source.index for source in given] == [source["index"] for source in shown]
    assert [source.title for source in given] == [source["document_title"] for source in shown]
    for source, passage in zip(shown, given, strict=True):
        assert passage.content.startswith(source["excerpt"])
    assert library.llm.questions[-1] == "What does the wiper retrofit change for Fjordline?"


def test_the_graph_adds_facts_and_passages_that_search_did_not_return(library):
    events = ask(library, "Which competitor did Astrid Lund ask for a quote?")

    shown = next(data["sources"] for name, data in events if name == "sources")
    # Stated relations between the entities in the retrieved passages.
    facts = library.llm.facts[-1]
    assert facts and len(facts) <= 15
    assert all(" appears with " in fact and "stated in" in fact for fact in facts)
    # Passages reached through shared entities are marked as such, and are extra.
    by_route = {route: [s for s in shown if s["via"] == route] for route in ("search", "graph")}
    assert len(by_route["search"]) == 8
    assert 1 <= len(by_route["graph"]) <= 2
    searched = {source["chunk_id"] for source in by_route["search"]}
    assert not searched & {source["chunk_id"] for source in by_route["graph"]}


def test_a_question_can_be_limited_to_one_document(library):
    datasheet = library.documents["pdf"]["id"]

    events = ask(library, "How long does the buoy keep readings?", document_id=datasheet)

    shown = next(data["sources"] for name, data in events if name == "sources")
    assert shown
    assert {source["document_id"] for source in shown} == {datasheet}


def test_a_model_failure_mid_answer_ends_the_stream_with_an_error_event(library):
    library.llm.fail_answer = True
    try:
        events = ask(library, "What happened on 14 September?")
    finally:
        library.llm.fail_answer = False

    assert events[-1] == ("error", {"message": "The Anthropic API could not be reached."})
    assert ("token", {"type": "token", "text": ANSWER_TOKENS[0]}) in events
    assert "done" not in [name for name, _ in events]


def test_a_blank_or_oversized_question_is_rejected(library):
    assert library.client.post("/api/ask", json={"question": ""}).status_code == 422
    assert library.client.post("/api/ask", json={"question": "x" * 2001}).status_code == 422
    assert library.client.post("/api/ask", json={}).status_code == 422

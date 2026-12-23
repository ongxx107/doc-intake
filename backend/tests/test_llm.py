"""The Claude client, exercised over HTTP against a local stand-in for the API.

The rest of the suite replaces the model with a scripted double. These are the
only tests in which the Anthropic SDK builds real requests and parses real
responses, so they are what covers `ClaudeLLM` itself: the request it sends,
and what it makes of each kind of reply.
"""

from __future__ import annotations

import json
import re
import threading
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from docintake.config import Settings
from docintake.llm import ClaudeLLM, LLMError, LLMRefusal, Source

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# With thinking left to the model, a reply opens with a thinking block. Its text
# is empty unless the request asks for a summary.
THINKING = {"type": "thinking", "thinking": "", "signature": "sig"}
PROFILE = {
    "title": "Harbor Platform Architecture",
    "summary": "How a reading travels from a buoy to a dashboard.",
    "doc_type": "architecture note",
}
KNOWLEDGE = {
    "entities": [
        {"name": "Kestrel S2", "type": "product", "description": "A water-quality buoy."},
        {"name": "LoRaWAN", "type": "technology", "description": "A radio network."},
    ],
    "relations": [
        {
            "source": "Kestrel S2",
            "target": "LoRaWAN",
            "predicate": "reports over",
            "evidence": "reports it over LoRaWAN",
        }
    ],
}
SOURCE = Source(index=1, title="Architecture", section="Storage", content="Harbor stores readings.")


@dataclass
class Request:
    path: str
    headers: dict[str, str]
    body: dict[str, Any]


@dataclass
class Reply:
    status: int
    payload: dict[str, Any] | None = None
    # Set for a streamed reply: the server-sent events, in order.
    events: list[dict[str, Any]] | None = None


class StubAPI:
    """Answers `POST /v1/messages` with scripted replies and records what it was sent."""

    def __init__(self) -> None:
        self.requests: list[Request] = []
        self._replies: deque[Reply] = deque()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                headers = {name.lower(): value for name, value in self.headers.items()}
                stub.requests.append(Request(self.path, headers, body))
                reply = stub._replies.popleft()
                self.send_response(reply.status)
                if reply.events is None:
                    data = json.dumps(reply.payload).encode()
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                # The connection closes when the handler returns, which ends the stream.
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for event in reply.events:
                    self.wfile.write(
                        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode()
                    )

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def reply(self, *replies: Reply) -> None:
        self._replies.extend(replies)

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def message(*content: dict[str, Any], stop_reason: str = "end_turn") -> Reply:
    return Reply(
        200,
        {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-6",
            "content": list(content),
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 10},
        },
    )


def text(value: str | dict[str, Any]) -> dict[str, Any]:
    return {"type": "text", "text": value if isinstance(value, str) else json.dumps(value)}


def error(status: int, kind: str, detail: str) -> Reply:
    return Reply(status, {"type": "error", "error": {"type": kind, "message": detail}})


def stream(pieces: list[str], stop_reason: str = "end_turn") -> Reply:
    start = message().payload | {"stop_reason": None}
    events: list[dict[str, Any]] = [
        {"type": "message_start", "message": start},
        {"type": "content_block_start", "index": 0, "content_block": THINKING},
        {"type": "content_block_stop", "index": 0},
    ]
    if pieces:
        events.append({"type": "content_block_start", "index": 1, "content_block": text("")})
        events += [
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": p}}
            for p in pieces
        ]
        events.append({"type": "content_block_stop", "index": 1})
    events += [
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 10},
        },
        {"type": "message_stop"},
    ]
    return Reply(200, events=events)


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Iterator[StubAPI]:
    stub = StubAPI()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", stub.url)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    yield stub
    stub.close()


def claude(llm_model: str = "claude-opus-5-6", extraction_model: str = "") -> ClaudeLLM:
    # Both models are passed in, so a model named in the environment cannot change a test.
    return ClaudeLLM(
        Settings(_env_file=None, llm_model=llm_model, extraction_model=extraction_model)
    )


def profile(llm: ClaudeLLM):
    return llm.profile(filename="architecture.md", markdown="# Harbor Platform Architecture")


def answer(llm: ClaudeLLM) -> list[str]:
    facts = ["Harbor - stores readings in - TimescaleDB"]
    return list(llm.answer(question="What is Harbor?", sources=[SOURCE], facts=facts))


def test_a_profile_is_read_from_the_text_after_the_thinking(api):
    api.reply(message(THINKING, text(PROFILE)))

    result = profile(claude())

    assert result.model_dump() == PROFILE


def test_a_request_asks_for_structured_output_and_leaves_thinking_and_sampling_alone(api):
    api.reply(message(THINKING, text(PROFILE)))

    profile(claude())

    request = api.requests[0]
    assert request.path.startswith("/v1/messages")
    # The key comes from the environment; which header carries it is the SDK's business.
    credentials = request.headers.get("authorization", "") + request.headers.get("x-api-key", "")
    assert "test-key" in credentials
    body = request.body
    assert body["model"] == "claude-opus-5-6"
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert set(body["output_config"]["format"]["schema"]["required"]) == set(PROFILE)
    assert "architecture.md" in body["messages"][0]["content"]
    # Current models reject sampling parameters and a thinking budget.
    assert not {"thinking", "temperature", "top_p", "top_k"} & body.keys()


def test_refusal_fallbacks_are_requested_for_a_model_that_supports_them(api):
    api.reply(message(THINKING, text(PROFILE)))

    profile(claude())

    assert api.requests[0].body["fallbacks"] == "default"
    assert FALLBACK_BETA in api.requests[0].headers["anthropic-beta"]


def test_extraction_uses_its_own_model_and_no_fallbacks_where_they_are_unsupported(api):
    api.reply(message(THINKING, text(KNOWLEDGE)))

    knowledge = claude(extraction_model="claude-haiku-5-5").extract(
        title="Datasheet", section="Overview", passage="The Kestrel S2 reports it over LoRaWAN."
    )

    assert [entity.name for entity in knowledge.entities] == ["Kestrel S2", "LoRaWAN"]
    assert knowledge.relations[0].predicate == "reports over"
    request = api.requests[0]
    assert request.body["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in request.body
    assert FALLBACK_BETA not in request.headers.get("anthropic-beta", "")
    assert (
        "<passage>\nThe Kestrel S2 reports it over LoRaWAN.\n</passage>"
        in (request.body["messages"][0]["content"])
    )


def test_a_refusal_is_reported_as_one(api):
    api.reply(message(THINKING, stop_reason="refusal"))

    with pytest.raises(LLMRefusal):
        profile(claude())

    assert len(api.requests) == 1


def test_output_that_fails_the_schema_is_asked_for_once_more(api):
    cut_short = message(THINKING, text('{"title": "Harb'), stop_reason="schema_enforcement_failed")
    api.reply(cut_short, message(THINKING, text(PROFILE)))

    result = profile(claude())

    assert result.title == PROFILE["title"]
    assert len(api.requests) == 2


def test_output_that_never_matches_the_schema_is_an_error_not_a_guess(api):
    api.reply(
        message(THINKING, text('{"title": "Harb'), stop_reason="schema_enforcement_failed"),
        message(THINKING, stop_reason="schema_enforcement_failed"),
    )

    with pytest.raises(LLMError, match="no usable output"):
        profile(claude())

    assert len(api.requests) == 2


@pytest.mark.parametrize(
    ("status", "kind", "expected"),
    [
        (401, "authentication_error", "The Anthropic API key was rejected."),
        (403, "permission_error", "The API key is not allowed to use this model."),
        (404, "not_found_error", "The configured model does not exist."),
    ],
)
def test_an_api_error_becomes_a_message_a_person_can_act_on(api, status, kind, expected):
    api.reply(error(status, kind, "detail from the API"))

    with pytest.raises(LLMError, match=re.escape(expected)):
        profile(claude())

    assert len(api.requests) == 1


def test_any_other_api_error_carries_the_apis_own_explanation(api):
    api.reply(error(400, "invalid_request_error", "max_tokens: too large"))

    with pytest.raises(LLMError) as raised:
        profile(claude())

    described = str(raised.value)
    assert "max_tokens: too large" in described
    assert described.count("400") == 1


def test_an_answer_is_streamed_as_text_only(api):
    api.reply(stream(["Harbor stores ", "readings ", "[1]."]))

    pieces = answer(claude())

    assert len(pieces) == 3
    assert "".join(pieces) == "Harbor stores readings [1]."
    body = api.requests[0].body
    assert body["stream"] is True
    assert body["output_config"] == {"effort": "medium"}
    prompt = body["messages"][0]["content"]
    assert '<excerpt index="1" document="Architecture" section="Storage">' in prompt
    assert "<graph_facts>\n- Harbor - stores readings in - TimescaleDB\n</graph_facts>" in prompt
    assert prompt.endswith("Question: What is Harbor?")


def test_an_answer_cut_off_at_the_length_limit_says_so(api):
    api.reply(stream(["Harbor stores "], stop_reason="max_tokens"))

    pieces = answer(claude())

    assert pieces[0] == "Harbor stores "
    assert "cut off" in pieces[-1]


def test_a_refused_answer_is_an_error(api):
    api.reply(stream([], stop_reason="refusal"))

    with pytest.raises(LLMRefusal):
        answer(claude())


def test_an_api_error_while_answering_is_described_the_same_way(api):
    api.reply(error(401, "authentication_error", "invalid x-api-key"))

    with pytest.raises(LLMError, match="key was rejected"):
        answer(claude())

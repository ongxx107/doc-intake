"""Things tests do repeatedly: put a file through the pipeline, read an event stream."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient


def upload(client: TestClient, path: Path, *, name: str | None = None) -> dict[str, Any]:
    with path.open("rb") as handle:
        response = client.post("/api/documents", files=[("files", (name or path.name, handle))])
    assert response.status_code == 200, response.text
    return response.json()["results"][0]


def wait_until_done(client: TestClient, document_id: str, timeout: float = 60.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    detail: dict[str, Any] = {}
    while time.monotonic() < deadline:
        detail = client.get(f"/api/documents/{document_id}").json()
        if detail["status"] not in ("queued", "processing"):
            return detail
        time.sleep(0.05)
    raise AssertionError(f"Ingestion did not finish in {timeout}s: {detail}")


def ingest(client: TestClient, path: Path, *, name: str | None = None) -> dict[str, Any]:
    """Upload a file and wait for the pipeline to finish with it."""
    return wait_until_done(client, upload(client, path, name=name)["document"]["id"])


def steps(detail: dict[str, Any]) -> dict[str, str]:
    """A document's pipeline log as {step: status}."""
    return {entry["step"]: entry["status"] for entry in detail["pipeline"]}


def sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse a server-sent event stream into (event, data) pairs."""
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append((fields["event"], json.loads(fields["data"])))
    return events

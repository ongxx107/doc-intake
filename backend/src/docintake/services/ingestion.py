"""Running the ingestion workflow for a document and recording its progress.

Progress is observed, not reported: the runner follows LangGraph's task
stream, which announces every node as it starts and finishes, and writes what
it sees to the document row. The workflow's nodes contain no bookkeeping.

Those writes are also how the runner learns that a document was deleted while
it was being ingested: the row is no longer there to write to, and the run stops.
"""

from __future__ import annotations

import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import Any

from sqlalchemy import delete, select

from docintake.conversion import IntakeError
from docintake.models import (
    STATUS_FAILED,
    STATUS_PROCESSING,
    STATUS_QUEUED,
    Chunk,
    Document,
)
from docintake.services.knowledge import delete_orphan_entities, lock_graph
from docintake.workflows.ingest import DocumentDeleted, IngestDeps, build_ingest_graph

logger = logging.getLogger(__name__)

# Steps as the library UI shows them, in order. `read_native` appears as
# `convert`, since both produce the markdown; the bookkeeping nodes are hidden.
PIPELINE_STEPS = ["inspect", "convert", "chunk", "embed", "profile", "extract", "link"]
_DISPLAY_NAME = {"read_native": "convert"}
_HIDDEN = {"plan_extraction", "finalize", "refuse"}


class IngestionService:
    def __init__(self, deps: IngestDeps) -> None:
        self._deps = deps
        self._graph = build_ingest_graph(deps)
        self._executor = ThreadPoolExecutor(
            max_workers=deps.settings.ingest_workers, thread_name_prefix="ingest"
        )

    @property
    def graph(self):
        return self._graph

    def submit(self, document_id: uuid.UUID) -> None:
        """Queue a document for ingestion in the background."""
        self._executor.submit(self.run, document_id)

    def resume_unfinished(self) -> int:
        """Re-queue documents left mid-flight by a restart. Returns how many."""
        with self._deps.db.session() as session:
            ids = session.scalars(
                select(Document.id).where(Document.status.in_([STATUS_QUEUED, STATUS_PROCESSING]))
            ).all()
        for document_id in ids:
            self.submit(document_id)
        return len(ids)

    def shutdown(self, *, wait: bool = False) -> None:
        self._executor.shutdown(wait=wait, cancel_futures=True)

    def run(self, document_id: uuid.UUID) -> None:
        """Ingest one document, start to finish. Never raises."""
        try:
            self._run(document_id)
        except DocumentDeleted:
            logger.info("Ingestion of %s stopped: the document was deleted", document_id)
        except Exception:
            logger.exception("Ingestion of %s could not be recorded", document_id)

    # --- Internals -------------------------------------------------------------

    def _run(self, document_id: uuid.UUID) -> None:
        db = self._deps.db
        with db.session() as session:
            # Clearing an earlier attempt can remove entities, so this waits
            # for any other document that is being linked to them.
            lock_graph(session)
            document = session.get(Document, document_id)
            if document is None:
                return
            # Start clean, so a retry does not inherit a half-finished attempt.
            # The passages take their mentions with them; entities that only
            # this document mentioned go too, or a second reading that no
            # longer finds one would leave it in the graph with no source.
            session.execute(delete(Chunk).where(Chunk.document_id == document_id))
            delete_orphan_entities(session)
            document.status = STATUS_PROCESSING
            document.stage = PIPELINE_STEPS[0]
            document.stage_done = document.stage_total = 0
            document.error = None
            document.pipeline = []
            document.warnings = []
            state = {
                "document_id": str(document_id),
                "filename": document.filename,
                "file_path": document.storage_path,
            }

        progress = _Progress(self, document_id)
        stream = self._graph.stream(
            state,
            {"max_concurrency": self._deps.settings.extraction_concurrency},
            stream_mode="tasks",
        )
        try:
            # Closed on the way out: a run that stops early waits here for the
            # model calls it has in flight, so none outlives it.
            with closing(stream):
                for event in stream:
                    progress.observe(event)
        except DocumentDeleted:
            raise
        except IntakeError as exc:
            progress.fail(str(exc))
        except Exception as exc:
            # Recorded before it is logged. If the document has been deleted,
            # that is why the step failed, and `fail` raises to say so.
            progress.fail(f"Unexpected error: {type(exc).__name__}: {exc}")
            logger.exception("Ingestion of %s failed", document_id)

    def _update(self, document_id: uuid.UUID, entry: dict[str, Any] | None = None, **values: Any):
        with self._deps.db.session() as session:
            # Locked until the write, so a delete cannot take the row in between.
            document = session.get(Document, document_id, with_for_update={"key_share": True})
            if document is None:
                raise DocumentDeleted
            for name, value in values.items():
                setattr(document, name, value)
            if entry is not None:
                # Reassign rather than append: SQLAlchemy tracks JSON by identity.
                document.pipeline = [*document.pipeline, entry]


class _Progress:
    """Turns the workflow's task events into the document's pipeline log."""

    def __init__(self, service: IngestionService, document_id: uuid.UUID) -> None:
        self._service = service
        self._document_id = document_id
        self._started: dict[str, float] = {}
        self._current = PIPELINE_STEPS[0]
        self._extract_started: float | None = None
        self._extract_total = 0
        self._extract_done = 0

    def observe(self, event: dict[str, Any]) -> None:
        name = event["name"]
        if "input" in event:
            self._on_start(event["id"], name)
        elif not event.get("error"):
            # A task that raised ends the run; `fail` records it.
            self._on_finish(event["id"], name, event.get("result") or {})

    def fail(self, message: str) -> None:
        self._service._update(
            self._document_id,
            entry={"step": self._current, "status": "failed", "detail": message},
            status=STATUS_FAILED,
            error=message,
        )

    def _on_start(self, task_id: str, name: str) -> None:
        self._started[task_id] = time.perf_counter()
        if name == "extract":
            if self._extract_started is None:
                self._extract_started = time.perf_counter()
                self._begin("extract", total=self._extract_total)
        elif name == "link":
            self._log_extraction()
            self._begin("link")
        elif name not in _HIDDEN:
            self._begin(_DISPLAY_NAME.get(name, name))

    def _on_finish(self, task_id: str, name: str, result: Any) -> None:
        elapsed = _milliseconds(self._started.pop(task_id, None))
        update = dict(result) if isinstance(result, dict) else {}
        if name == "extract":
            self._extract_done += 1
            self._service._update(self._document_id, stage_done=self._extract_done)
        elif name == "plan_extraction":
            self._extract_total = len(update.get("extract_tasks") or [])
            if self._extract_total == 0:
                for step in ("extract", "link"):
                    self._log(step, "skipped", None, "no model configured")
        elif name not in _HIDDEN:
            self._log(_DISPLAY_NAME.get(name, name), "done", elapsed, update.get("detail"))

    def _begin(self, step: str, total: int = 0) -> None:
        self._current = step
        self._service._update(self._document_id, stage=step, stage_done=0, stage_total=total)

    def _log_extraction(self) -> None:
        self._log(
            "extract",
            "done",
            _milliseconds(self._extract_started),
            f"{self._extract_done} passages read",
        )

    def _log(self, step: str, status: str, ms: int | None, detail: str | None) -> None:
        entry = {"step": step, "status": status, "ms": ms, "detail": detail}
        self._service._update(self._document_id, entry=entry)


def _milliseconds(started: float | None) -> int | None:
    return None if started is None else round((time.perf_counter() - started) * 1000)

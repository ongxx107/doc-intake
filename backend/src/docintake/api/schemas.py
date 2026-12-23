"""Request and response shapes of the HTTP API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class PipelineEntry(BaseModel):
    step: str
    status: Literal["done", "skipped", "failed"]
    ms: int | None = None
    detail: str | None = None


class DocumentSummary(BaseModel):
    id: uuid.UUID
    filename: str
    title: str
    source_format: str
    doc_type: str | None
    size_bytes: int
    status: Literal["queued", "processing", "ready", "failed", "unsupported"]
    stage: str | None
    stage_done: int
    stage_total: int
    error: str | None
    route: str | None
    converter: str | None
    chunks: int
    entities: int
    created_at: datetime


class EntityRef(BaseModel):
    id: uuid.UUID
    name: str
    type: str


class DocumentRef(BaseModel):
    id: uuid.UUID
    title: str


class DocumentEntity(EntityRef):
    mentions: int


class SimilarDocument(DocumentRef):
    similarity: float


class DocumentDetail(DocumentSummary):
    summary: str | None
    pipeline: list[PipelineEntry]
    warnings: list[str]
    top_entities: list[DocumentEntity]
    similar: list[SimilarDocument]


class UploadResult(BaseModel):
    document: DocumentSummary
    # False when the same file was already in the library.
    created: bool


class UploadResponse(BaseModel):
    results: list[UploadResult]


class MarkdownResponse(BaseModel):
    id: uuid.UUID
    title: str
    markdown: str


class EntityDocument(DocumentRef):
    mentions: int


class EntityRelation(BaseModel):
    predicate: str
    evidence: str
    # True when this entity is the subject of the statement.
    outgoing: bool
    other: EntityRef
    document: DocumentRef


class EntityPassage(BaseModel):
    chunk_id: uuid.UUID
    section: str
    content: str
    document: DocumentRef


class EntityDetail(EntityRef):
    description: str
    documents: list[EntityDocument]
    relations: list[EntityRelation]
    passages: list[EntityPassage]


class ChunkHitOut(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    ordinal: int
    section: str
    content: str
    highlight: str | None
    score: float
    semantic_rank: int | None
    lexical_rank: int | None


class EntityHitOut(EntityRef):
    description: str
    documents: int
    similarity: float


class SearchResponse(BaseModel):
    query: str
    mode: Literal["hybrid", "semantic", "keyword"]
    passages: list[ChunkHitOut]
    entities: list[EntityHitOut]


class GraphNode(BaseModel):
    id: str
    kind: Literal["document", "entity"]
    label: str
    type: str | None
    weight: int
    documents: int | None = None


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    kind: Literal["mentions", "relation", "similar"]
    weight: float
    label: str | None


class GraphResponse(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    # Restrict retrieval to one document.
    document_id: uuid.UUID | None = None


class FormatCapability(BaseModel):
    format: str
    route: Literal["native", "convert"]
    converter: str | None


class FormatsResponse(BaseModel):
    formats: list[FormatCapability]


class WorkflowDiagrams(BaseModel):
    ingest: str
    ask: str


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    llm: bool
    llm_model: str | None
    extraction_model: str | None
    embedding_model: str
    pipeline_steps: list[str]
    counts: dict[str, int]

// Shapes of the HTTP API, mirroring backend/src/docintake/api/schemas.py.

export type DocumentStatus = "queued" | "processing" | "ready" | "failed" | "unsupported";

export interface DocumentSummary {
  id: string;
  filename: string;
  title: string;
  source_format: string;
  doc_type: string | null;
  size_bytes: number;
  status: DocumentStatus;
  stage: string | null;
  stage_done: number;
  stage_total: number;
  error: string | null;
  route: string | null;
  converter: string | null;
  chunks: number;
  entities: number;
  created_at: string;
}

export interface PipelineEntry {
  step: string;
  status: "done" | "skipped" | "failed";
  ms: number | null;
  detail: string | null;
}

export interface EntityRef {
  id: string;
  name: string;
  type: string;
}

export interface DocumentRef {
  id: string;
  title: string;
}

export interface DocumentDetail extends DocumentSummary {
  summary: string | null;
  pipeline: PipelineEntry[];
  warnings: string[];
  top_entities: (EntityRef & { mentions: number })[];
  similar: (DocumentRef & { similarity: number })[];
}

export interface UploadResult {
  document: DocumentSummary;
  created: boolean;
}

export interface MarkdownDocument {
  id: string;
  title: string;
  markdown: string;
}

export interface EntityRelation {
  predicate: string;
  evidence: string;
  outgoing: boolean;
  other: EntityRef;
  document: DocumentRef;
}

export interface EntityDetail extends EntityRef {
  description: string;
  documents: (DocumentRef & { mentions: number })[];
  relations: EntityRelation[];
  passages: { chunk_id: string; section: string; content: string; document: DocumentRef }[];
}

export type SearchMode = "hybrid" | "semantic" | "keyword";

export interface ChunkHit {
  chunk_id: string;
  document_id: string;
  document_title: string;
  ordinal: number;
  section: string;
  content: string;
  highlight: string | null;
  score: number;
  semantic_rank: number | null;
  lexical_rank: number | null;
}

export interface EntityHit extends EntityRef {
  description: string;
  documents: number;
  similarity: number;
}

export interface SearchResponse {
  query: string;
  mode: SearchMode;
  passages: ChunkHit[];
  entities: EntityHit[];
}

export interface GraphNode {
  /** "doc:<uuid>" or "ent:<uuid>". */
  id: string;
  kind: "document" | "entity";
  label: string;
  type: string | null;
  weight: number;
  documents?: number | null;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  kind: "mentions" | "relation" | "similar";
  weight: number;
  label: string | null;
}

export interface Graph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface FormatCapability {
  format: string;
  route: "native" | "convert";
  converter: string | null;
}

export interface Health {
  status: "ok";
  version: string;
  llm: boolean;
  llm_model: string | null;
  extraction_model: string | null;
  embedding_model: string;
  pipeline_steps: string[];
  counts: { documents: number; chunks: number; entities: number; relations: number };
}

/** A numbered passage the answer was written from. */
export interface Source {
  index: number;
  chunk_id: string;
  document_id: string;
  document_title: string;
  section: string;
  excerpt: string;
  /** "search" for a retrieval hit, "graph" for one reached through shared entities. */
  via: "search" | "graph";
}

export type AskStep = "retrieve" | "expand" | "generate";

export type AskEvent =
  | { type: "step"; step: AskStep }
  | { type: "sources"; sources: Source[] }
  | { type: "token"; text: string }
  | { type: "done" }
  | { type: "error"; message: string };

# doc-intake

Drop in office documents and PDFs. doc-intake turns each one into markdown,
indexes it for search by meaning and by exact words, reads it for the people,
products and ideas it mentions, and links those into a knowledge graph across
the whole library. You can then explore the library as a map, search it, and
ask questions that are answered from your documents with citations.

![The map of a small library, with a cited answer beside it](docs/screenshots/ask-dark.jpg)

It runs on your own machine with Docker: a React front end, a FastAPI backend
whose two pipelines are [LangGraph](https://langchain-ai.github.io/langgraph/)
workflows, and one PostgreSQL database that holds the rows, the vectors and
the graph.

## What it does

- **Converts** `.docx`, `.pptx`, `.xlsx`, `.pdf`, `.html`, `.epub` and `.csv`
  to markdown locally, and reads `.md` and `.txt` as they are. A router picks
  the path by file type, and anything else is refused with a reason.
- **Chunks** the markdown along its headings, so every passage knows which
  section it came from, and **embeds** each passage with a local model.
- **Extracts** entities and the relations stated between them with Claude, and
  merges them across documents, so "Kestrel S2" in a datasheet and in a
  customer interview become one node.
- **Searches** two ways at once. Vector similarity finds paraphrases, full-text
  search finds the exact part number, and the two rankings are fused. Each
  result shows where it ranked in both.
- **Maps** the library as a graph you can explore node by node, in the manner
  of [ResearchRabbit](https://www.researchrabbit.ai/): pick a document or an
  entity and see what it connects to. A list view shows the same content as
  text.
- **Answers** questions from retrieved passages only. Retrieval is widened
  through the graph, the answer streams in, and every statement cites the
  passage it came from.

Without an API key, everything except extraction and answers still works:
documents are converted, indexed and searchable, and the map links them by
similarity of content.

## How it works

```mermaid
flowchart LR
    browser["Browser<br/>React, TanStack Query, Zustand"]
    nginx["nginx<br/>static site, /api proxy"]
    api["FastAPI<br/>LangGraph workflows"]
    db[("PostgreSQL 17<br/>rows, pgvector, full-text, graph")]
    embed["Embedding model<br/>local, bge-small-en-v1.5"]
    claude["Claude API<br/>extraction and answers"]

    browser --> nginx --> api
    api --> db
    api --> embed
    api -.-> claude
```

### Ingestion

Each upload runs through this workflow in the background. The front end polls
the document and shows the step it is on.

```mermaid
flowchart TD
    inspect{inspect}
    inspect -- "office file or PDF" --> convert
    inspect -- "markdown or text" --> read_native
    inspect -- "anything else" --> refuse
    convert --> chunk
    read_native --> chunk
    chunk --> embed --> profile --> plan{plan_extraction}
    plan -- "one task per passage" --> extract
    plan -- "no model" --> finalize
    extract --> link --> finalize
```

`inspect` is ordinary code: it checks the extension against the file's
signature and chooses a route. `profile` asks the model for a title, a type
and a summary. `plan_extraction` fans out with LangGraph's `Send`, so passages
are read concurrently, and a passage that fails becomes a warning on the
document instead of failing it. `link` resolves the extracted names against
entities already in the graph.

### Questions

```mermaid
flowchart TD
    retrieve{retrieve}
    retrieve -- "passages found" --> expand --> generate
    retrieve -- "nothing found" --> no_context
```

`retrieve` runs the hybrid search. `expand` follows the graph outward from
what was found: it adds the relations stated about the entities in those
passages, and pulls in passages from other documents that mention several of
the same entities. `generate` writes the answer from the numbered passages,
and the tokens are streamed to the browser as server-sent events.

`GET /api/workflows` returns both diagrams as LangGraph draws them from the
compiled graphs.

## Design decisions

**One database.** PostgreSQL stores the documents, the vectors (pgvector, with
an HNSW index), the full-text index and the graph (entity, mention and
relation tables). Hybrid search is a single SQL statement that fuses both
rankings with reciprocal rank fusion, and deleting a document removes its
passages, mentions and relations in one transaction. There is no second store
to keep in step.

**The control flow is fixed.** Both pipelines are workflows, not agents: the
model fills in typed steps (a profile, a list of entities, an answer) through
structured outputs, and never decides what happens next. Routing by file type
is deterministic code, because a model is the wrong tool for a lookup table.

**Documents stay local until a model is needed.** Conversion and embedding run
in the backend container. Only the passages sent to Claude for extraction and
answering leave the machine.

**It degrades instead of failing.** No API key, a rejected key, or one passage
the model cannot read each produce a warning on the document, and the rest of
the pipeline carries on.

**Uploads are idempotent.** A document is identified by the hash of its
content, so uploading the same file twice does not ingest it twice. Documents
that were mid-ingestion when the server stopped are picked up again at start.

**The map does not rely on colour alone.** Documents are squares and entities
are circles. Entity types are folded into three colour groups, because three
is how many stay distinguishable under the common forms of colour blindness
when any two marks can sit side by side. The important marks are labelled, and
the list view carries the same content as text.

## Run it

You need Docker.

```sh
cp .env.example .env     # optional: add ANTHROPIC_API_KEY for the graph and answers
docker compose up --build
```

Then open <http://127.0.0.1:8180> and drop in the files from [`samples/`](samples/):
seven documents about a made-up company, in seven formats, that share people,
products and events. The first start downloads the embedding model (about
65 MB) into a volume.

| | |
|---|---|
| App | <http://127.0.0.1:8180> |
| API reference | <http://127.0.0.1:8180/api/docs> |
| PostgreSQL | `127.0.0.1:5544`, user, password and database `docintake` |

The ports are bound to `127.0.0.1` because the app has no authentication.

### Configuration

Set these in `.env`:

| Variable | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Enables knowledge extraction and answers. |
| `LLM_MODEL` | `claude-opus-5-6` | Writes answers, and reads documents unless `EXTRACTION_MODEL` is set. |
| `EXTRACTION_MODEL` | same as `LLM_MODEL` | Extraction makes one call per passage, so it is most of the cost of ingestion. A smaller model here, such as `claude-haiku-5-5`, cuts it. |
| `WEB_PORT`, `API_PORT`, `DB_PORT` | `8180`, `8100`, `5544` | Ports on the host. |

A variable that is already set in your shell wins over `.env`, as always with
Docker Compose. If the app reports a rejected key after you put a good one in
`.env`, look for an old `ANTHROPIC_API_KEY` in your environment.

Claude Opus 5.6 needs an organization with 30-day data retention. Under zero
data retention, set `LLM_MODEL=claude-opus-5-5`. Requests to the models that
support it (the Opus 5 family, Sonnet 5.5 and 5.6, Fable 5.1 and 5.2) opt in
to server-side fallbacks, so a refusal by a safety classifier is retried on
another model instead of failing the step.

The remaining settings (upload size limit, chunk sizes, concurrency, reasoning
effort) are in [`backend/src/docintake/config.py`](backend/src/docintake/config.py)
and are read from the environment of the `api` service.

## Develop

The backend runs in Docker with hot reload, and the front end runs on the host:

```sh
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build db api
cd frontend && pnpm install && pnpm dev      # http://localhost:5173
```

Checks:

```sh
# Backend: lint, format, tests
docker compose -f docker-compose.yml -f docker-compose.dev.yml exec api \
  sh -c "ruff check . && ruff format --check . && pytest"

# Front end: lint, types, tests, production build
cd frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

The backend tests run against a real PostgreSQL, in a separate
`docintake_test` database, because search and the graph are SQL. The language
model and the embedding model are replaced by deterministic doubles, and the
Claude client is tested against a local stand-in for the API, so the suite
needs no API key and no network. CI runs the same checks on every push
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)).

`backend/scripts/make_samples.py` regenerates the sample documents.

## API

| | |
|---|---|
| `POST /api/documents` | Upload one or more files. |
| `GET /api/documents`, `GET /api/documents/{id}` | The library, and one document with its pipeline log. |
| `GET /api/documents/{id}/markdown` | The converted markdown. |
| `POST /api/documents/{id}/retry`, `DELETE /api/documents/{id}` | Ingest again, or remove. |
| `GET /api/search?q=…&mode=hybrid\|semantic\|keyword` | Passages and entities. |
| `GET /api/graph`, `GET /api/graph?focus=…` | The overview map, or the neighbourhood of one node. |
| `GET /api/entities/{id}` | An entity with its documents, relations and passages. |
| `POST /api/ask` | A streamed answer: `step`, `sources`, `token` and `done` events. |
| `GET /api/health`, `/api/formats`, `/api/workflows` | Status, supported formats, workflow diagrams. |

## Layout

```
backend/
  src/docintake/
    conversion/     file type routing and the converters
    workflows/      the two LangGraph workflows: ingest.py and ask.py
    services/       search, graph views, entity resolution, the ingestion runner
    api/            routes and response schemas
    chunking.py  embeddings.py  llm.py  models.py
  migrations/       Alembic
  tests/
frontend/
  src/
    api/            typed client, queries, the event-stream parser
    components/     library, map, side panel, reader
    store.ts        selection, exploration trail, questions
samples/            seven documents to try it with
```

## Limits

- **No OCR.** A scanned PDF has no text layer, and is rejected with a message
  that says so.
- **PDF layout is inferred.** Headings, lists and tables are recovered from
  font sizes and positions. Text inside figures comes through as stray lines.
- **English.** The embedding model and the full-text configuration are both
  English.
- **Entities are matched by name.** "IBM" and "International Business
  Machines" stay two nodes unless the model returns the same name for both.
- **One process.** Ingestion runs in a thread pool inside the API. That suits
  a personal library, not a queue of thousands.
- **No accounts.** One library, no authentication.

## Background

This started from a notebook that builds a small LangGraph "document intake
agent": route a file by type, convert it to markdown with a hosted conversion
API, and answer a question about it with a chat model. doc-intake keeps the
three ideas that mattered (a router in front, markdown as the common format,
and LangGraph for the control flow) and builds the rest around them:
conversion runs locally, documents are kept and indexed instead of being
answered about once, and a knowledge graph ties the library together.

The screenshots were taken with the test suite's scripted stand-in for the
model, so the document types, summaries and relation labels in them are
placeholders. With an API key those come from Claude.

![A document's details in the light theme](docs/screenshots/document-light.jpg)

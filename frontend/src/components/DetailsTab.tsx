import { ArrowLeft, ArrowRight, BookOpenText, MousePointerClick, RotateCw, Trash2, TriangleAlert, Waypoints } from "lucide-react";
import { useState } from "react";

import { isInFlight, useDocument, useEntity, useHealth, useRemove, useRetry } from "../api/queries";
import type { DocumentDetail, EntityDetail } from "../api/types";
import { documentNode, entityNode, parseNode } from "../lib/nodes";
import { formatBytes, plural, previewText } from "../lib/text";
import { useUi, type NodeRef } from "../store";
import { Pipeline } from "./Pipeline";
import { Badge, Button, Empty, EntityDot, ErrorNote, SectionTitle, Spinner } from "./ui";

export function DetailsTab() {
  const selected = useUi((state) => state.selected);

  if (!selected) {
    return (
      <Empty icon={<MousePointerClick className="size-7" />} title="Nothing selected">
        Pick a document from the library, or a node on the map, to see what is known about it.
      </Empty>
    );
  }
  const { kind, id } = parseNode(selected.id);
  // Keyed, so state such as "confirm delete" never carries over to another node.
  return kind === "document" ? (
    <DocumentDetails key={id} id={id} />
  ) : (
    <EntityDetails key={id} id={id} />
  );
}

function ExploreButton({ node }: { node: NodeRef }) {
  const explore = useUi((state) => state.explore);
  const centred = useUi((state) => state.trail.at(-1)?.id === node.id);
  return (
    <Button size="sm" onClick={() => explore(node)} disabled={centred}>
      <Waypoints className="size-3.5" />
      {centred ? "Centred on the map" : "Explore on the map"}
    </Button>
  );
}

/** A row that selects another node: the way to wander from one thing to the next. */
function NodeLink({ node, type, aside }: { node: NodeRef; type?: string; aside?: string }) {
  const select = useUi((state) => state.select);
  return (
    <button
      type="button"
      onClick={() => select(node)}
      className="flex w-full items-center gap-2 rounded px-1.5 py-1 text-left hover:bg-surface-2"
    >
      {type !== undefined && <EntityDot type={type} />}
      <span className="min-w-0 flex-1 truncate">{node.label}</span>
      {aside && <span className="shrink-0 text-xs text-ink-2 tabular-nums">{aside}</span>}
    </button>
  );
}

// --- Documents ----------------------------------------------------------------

function DocumentDetails({ id }: { id: string }) {
  const query = useDocument(id);
  const health = useHealth();

  if (query.isPending) return <Loading />;
  if (query.isError) return <ErrorNote>{query.error.message}</ErrorNote>;
  const document = query.data;
  const node = { id: documentNode(document.id), label: document.title };
  const ready = document.status === "ready";

  return (
    <article>
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge className="font-mono uppercase">{document.source_format || "file"}</Badge>
        {document.doc_type && <Badge>{document.doc_type}</Badge>}
        <span className="text-xs text-ink-2">{formatBytes(document.size_bytes)}</span>
      </div>
      <h2 className="mt-2 text-lg leading-snug font-semibold">{document.title}</h2>
      {document.title !== document.filename && (
        <p className="mt-0.5 truncate font-mono text-xs text-ink-2">{document.filename}</p>
      )}

      <DocumentActions document={document} node={node} />

      {document.summary && <p className="mt-4">{document.summary}</p>}

      {(document.status === "failed" || document.status === "unsupported") && (
        <div className="mt-4">
          <ErrorNote>{document.error}</ErrorNote>
        </div>
      )}

      {document.warnings.length > 0 && (
        <ul className="mt-4 space-y-1.5 rounded-md border border-line px-3 py-2 text-[13px]">
          {document.warnings.map((warning) => (
            <li key={warning} className="flex gap-2">
              <TriangleAlert aria-label="Warning" className="mt-0.5 size-3.5 shrink-0 text-warning" />
              {warning}
            </li>
          ))}
        </ul>
      )}

      <SectionTitle aside={document.converter ? `via ${document.converter}` : undefined}>
        Ingestion
      </SectionTitle>
      <Pipeline document={document} steps={health.data?.pipeline_steps ?? []} />

      {ready && (
        <>
          <SectionTitle aside={plural(document.entities, "entity", "entities")}>Mentions</SectionTitle>
          {document.top_entities.length === 0 ? (
            <p className="text-[13px] text-ink-2">
              {health.data?.llm === false
                ? "No entities: knowledge extraction needs a language model, and none is configured."
                : "No entities were found in this document."}
            </p>
          ) : (
            <ul>
              {document.top_entities.map((entity) => (
                <li key={entity.id}>
                  <NodeLink
                    node={{ id: entityNode(entity.id), label: entity.name }}
                    type={entity.type}
                    aside={`${entity.type} · ${entity.mentions}×`}
                  />
                </li>
              ))}
            </ul>
          )}

          {document.similar.length > 0 && (
            <>
              <SectionTitle>Closest documents</SectionTitle>
              <ul>
                {document.similar.map((other) => (
                  <li key={other.id}>
                    <NodeLink
                      node={{ id: documentNode(other.id), label: other.title }}
                      aside={`${Math.round(other.similarity * 100)}%`}
                    />
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </article>
  );
}

function DocumentActions({ document, node }: { document: DocumentDetail; node: NodeRef }) {
  const read = useUi((state) => state.read);
  const retry = useRetry();
  const remove = useRemove();
  const [confirming, setConfirming] = useState(false);
  const busy = isInFlight(document);
  const hasMarkdown = document.pipeline.some(
    (entry) => entry.step === "convert" && entry.status === "done",
  );

  return (
    <div className="mt-3">
      <div className="flex flex-wrap gap-1.5">
        {document.status === "ready" && <ExploreButton node={node} />}
        {hasMarkdown && (
          <Button size="sm" onClick={() => read(document.id)}>
            <BookOpenText className="size-3.5" />
            Read as markdown
          </Button>
        )}
        {!busy && (
          <Button size="sm" onClick={() => retry.mutate(document.id)} disabled={retry.isPending}>
            <RotateCw className="size-3.5" />
            Ingest again
          </Button>
        )}
        {confirming ? (
          <>
            <Button
              size="sm"
              variant="danger"
              onClick={() => remove.mutate(document.id)}
              disabled={remove.isPending}
            >
              Delete for good
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
              Keep
            </Button>
          </>
        ) : (
          <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
            <Trash2 className="size-3.5" />
            Delete
          </Button>
        )}
      </div>
      {(retry.isError || remove.isError) && (
        <div className="mt-2">
          <ErrorNote>{(retry.error ?? remove.error)?.message}</ErrorNote>
        </div>
      )}
    </div>
  );
}

// --- Entities -----------------------------------------------------------------

function EntityDetails({ id }: { id: string }) {
  const query = useEntity(id);

  if (query.isPending) return <Loading />;
  if (query.isError) return <ErrorNote>{query.error.message}</ErrorNote>;
  const entity = query.data;

  return (
    <article>
      <div className="flex items-center gap-1.5">
        <EntityDot type={entity.type} />
        <Badge>{entity.type}</Badge>
      </div>
      <h2 className="mt-2 text-lg leading-snug font-semibold">{entity.name}</h2>
      {entity.description && <p className="mt-1">{entity.description}</p>}
      <div className="mt-3">
        <ExploreButton node={{ id: entityNode(entity.id), label: entity.name }} />
      </div>

      <SectionTitle aside={plural(entity.documents.length, "document")}>Mentioned in</SectionTitle>
      <ul>
        {entity.documents.map((document) => (
          <li key={document.id}>
            <NodeLink
              node={{ id: documentNode(document.id), label: document.title }}
              aside={`${document.mentions}×`}
            />
          </li>
        ))}
      </ul>

      {entity.relations.length > 0 && (
        <>
          <SectionTitle>Stated relations</SectionTitle>
          <Relations entity={entity} />
        </>
      )}

      {entity.passages.length > 0 && (
        <>
          <SectionTitle>Passages</SectionTitle>
          <ul className="space-y-2">
            {entity.passages.map((passage) => (
              <li key={passage.chunk_id} className="rounded-md border border-line px-3 py-2">
                <p className="truncate text-xs text-ink-2">
                  {passage.section || passage.document.title}
                </p>
                <p className="mt-1 line-clamp-4 text-[13px]">{previewText(passage.content)}</p>
              </li>
            ))}
          </ul>
        </>
      )}
    </article>
  );
}

function Relations({ entity }: { entity: EntityDetail }) {
  const select = useUi((state) => state.select);
  return (
    <ul className="space-y-2">
      {entity.relations.map((relation, index) => (
        <li
          key={`${relation.other.id}:${relation.predicate}:${index}`}
          className="rounded-md border border-line px-3 py-2"
        >
          <p className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[13px]">
            {relation.outgoing ? (
              <ArrowRight aria-label="this entity" className="size-3.5 text-ink-2" />
            ) : (
              <ArrowLeft aria-label="to this entity" className="size-3.5 text-ink-2" />
            )}
            <span className="text-ink-2">{relation.predicate}</span>
            <button
              type="button"
              onClick={() =>
                select({ id: entityNode(relation.other.id), label: relation.other.name })
              }
              className="inline-flex items-center gap-1.5 rounded font-medium hover:underline"
            >
              <EntityDot type={relation.other.type} />
              {relation.other.name}
            </button>
          </p>
          {relation.evidence && (
            <blockquote className="mt-1 border-l-2 border-line-2 pl-2 text-xs text-ink-2">
              “{previewText(relation.evidence)}”
            </blockquote>
          )}
          <p className="mt-1 truncate text-xs text-ink-2">{relation.document.title}</p>
        </li>
      ))}
    </ul>
  );
}

function Loading() {
  return (
    <div className="flex justify-center py-10">
      <Spinner />
    </div>
  );
}

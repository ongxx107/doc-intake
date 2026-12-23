import { ChevronDown, Search } from "lucide-react";
import { useEffect, useState } from "react";

import { useSearch } from "../api/queries";
import type { ChunkHit, SearchMode } from "../api/types";
import { cx } from "../lib/cx";
import { documentNode, entityNode } from "../lib/nodes";
import { previewText, splitHighlight } from "../lib/text";
import { useUi } from "../store";
import { Markdown } from "./Markdown";
import { Empty, EntityDot, ErrorNote, SectionTitle, Spinner } from "./ui";

const MODES: { value: SearchMode; label: string; hint: string }[] = [
  { value: "hybrid", label: "Hybrid", hint: "Meaning and exact words, fused" },
  { value: "semantic", label: "Meaning", hint: "Vector similarity only" },
  { value: "keyword", label: "Words", hint: "Full-text match only" },
];

export function SearchTab() {
  const [text, setText] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const query = useDebounced(text.trim(), 250);
  const search = useSearch(query, mode);
  const select = useUi((state) => state.select);
  const result = query ? search.data : undefined;

  return (
    <div>
      <label className="relative block">
        <span className="sr-only">Search the library</span>
        <Search aria-hidden className="absolute top-2.5 left-2.5 size-4 text-ink-2" />
        <input
          type="search"
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder="Search every passage…"
          className="h-9 w-full rounded-md border border-line-2 bg-surface pr-3 pl-8 text-sm placeholder:text-ink-2"
        />
      </label>

      <div
        role="radiogroup"
        aria-label="How to match"
        className="mt-2 flex rounded-md border border-line p-0.5"
      >
        {MODES.map((option) => (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={mode === option.value}
            title={option.hint}
            onClick={() => setMode(option.value)}
            className={cx(
              "h-6 flex-1 rounded text-xs font-medium transition-colors",
              mode === option.value ? "bg-ink text-surface" : "text-ink-2 hover:text-ink",
            )}
          >
            {option.label}
          </button>
        ))}
      </div>

      {!query ? (
        <Empty title="Search by meaning or by exact words">
          Hybrid search ranks passages both ways and fuses the two, so a paraphrase and a part
          number both find their target.
        </Empty>
      ) : search.isError ? (
        <div className="mt-4">
          <ErrorNote>{search.error.message}</ErrorNote>
        </div>
      ) : !result ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : (
        <div className={cx(search.isPlaceholderData && "opacity-60 transition-opacity")}>
          {result.entities.length > 0 && (
            <>
              <SectionTitle>Entities</SectionTitle>
              <ul className="flex flex-wrap gap-1.5">
                {result.entities.map((entity) => (
                  <li key={entity.id}>
                    <button
                      type="button"
                      title={entity.description}
                      onClick={() => select({ id: entityNode(entity.id), label: entity.name })}
                      className="inline-flex h-6 items-center gap-1.5 rounded-full border border-line px-2 text-xs font-medium hover:bg-surface-2"
                    >
                      <EntityDot type={entity.type} />
                      {entity.name}
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}

          <SectionTitle aside={result.passages.length > 0 ? `top ${result.passages.length}` : undefined}>
            Passages
          </SectionTitle>
          {result.passages.length === 0 ? (
            <p className="text-[13px] text-ink-2">
              {mode === "keyword"
                ? "No passage contains those words. Try Hybrid or Meaning."
                : "Nothing in the library matches."}
            </p>
          ) : (
            <ol className="space-y-2">
              {result.passages.map((hit) => (
                <PassageCard key={hit.chunk_id} hit={hit} />
              ))}
            </ol>
          )}
        </div>
      )}
    </div>
  );
}

function PassageCard({ hit }: { hit: ChunkHit }) {
  const [open, setOpen] = useState(false);
  const select = useUi((state) => state.select);
  // The breadcrumb starts with the document's own title; do not say it twice.
  const section = hit.section.startsWith(hit.document_title)
    ? hit.section.slice(hit.document_title.length).replace(/^ > /, "")
    : hit.section;

  return (
    <li className="rounded-md border border-line">
      <div className="px-3 pt-2">
        <button
          type="button"
          onClick={() => select({ id: documentNode(hit.document_id), label: hit.document_title })}
          className="block max-w-full truncate text-left text-[13px] font-medium hover:underline"
        >
          {hit.document_title}
        </button>
        {section && <p className="truncate text-xs text-ink-2">{section}</p>}
      </div>

      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="block w-full px-3 pt-1.5 pb-2 text-left"
      >
        {open ? (
          <span className="block text-[13px]">
            <Markdown>{hit.content}</Markdown>
          </span>
        ) : (
          <span className="line-clamp-3 text-[13px] text-ink-2">
            {hit.highlight
              ? splitHighlight(previewText(hit.highlight)).map((fragment, index) =>
                  fragment.marked ? (
                    <mark key={index}>{fragment.text}</mark>
                  ) : (
                    <span key={index}>{fragment.text}</span>
                  ),
                )
              : previewText(hit.content).slice(0, 260)}
          </span>
        )}
        <span className="mt-1.5 flex items-center gap-1.5 text-[11px] text-ink-2">
          {/* Why this passage was returned: its place in each ranking. */}
          {hit.semantic_rank !== null && <RankTag label="meaning" rank={hit.semantic_rank} />}
          {hit.lexical_rank !== null && <RankTag label="words" rank={hit.lexical_rank} />}
          <ChevronDown
            aria-hidden
            className={cx("ml-auto size-3.5 transition-transform", open && "rotate-180")}
          />
        </span>
      </button>
    </li>
  );
}

function RankTag({ label, rank }: { label: string; rank: number }) {
  return (
    <span className="rounded bg-surface-2 px-1.5 py-px tabular-nums">
      {label} #{rank}
    </span>
  );
}

function useDebounced<T>(value: T, delayMs: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return settled;
}

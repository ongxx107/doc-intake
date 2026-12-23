import { ArrowUp, Check, MessageSquareText, Square, Waypoints } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { useDocuments, useHealth } from "../api/queries";
import type { AskStep, Source } from "../api/types";
import { cx } from "../lib/cx";
import { documentNode, parseNode } from "../lib/nodes";
import { linkCitations, previewText } from "../lib/text";
import { isAsking, useUi, type Turn } from "../store";
import { Markdown } from "./Markdown";
import { Button, Empty, ErrorNote, Spinner } from "./ui";

const SUGGESTIONS = [
  "Which region grew fastest, and why?",
  "Why might Fjordline not renew, and what is planned about it?",
  "Did the September outage lose any data?",
];

export function AskTab() {
  const health = useHealth();
  const documents = useDocuments();
  const turns = useUi((state) => state.turns);
  const ask = useUi((state) => state.ask);
  const busy = useUi(isAsking);
  const end = useRef<HTMLDivElement>(null);

  // Follow the answer as it is written.
  const written = turns.at(-1)?.answer.length ?? 0;
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [turns.length, written]);

  if (health.data && !health.data.llm) {
    return (
      <Empty icon={<MessageSquareText className="size-7" />} title="No language model configured">
        Answers need one. Set <code className="font-mono text-xs">ANTHROPIC_API_KEY</code> and
        restart the API. Search and the document views work without it.
      </Empty>
    );
  }

  const ready = documents.data?.some((document) => document.status === "ready") ?? false;

  return (
    <div className="flex min-h-full flex-col">
      <div className="flex-1">
        {turns.length === 0 ? (
          <Empty icon={<MessageSquareText className="size-7" />} title="Ask the library">
            Answers are written only from passages retrieved from your documents, and every
            statement cites the passage it came from.
            {ready && (
              <span className="mt-4 flex flex-col items-stretch gap-1.5">
                {SUGGESTIONS.map((suggestion) => (
                  <button
                    key={suggestion}
                    type="button"
                    onClick={() => void ask(suggestion, null)}
                    className="rounded-md border border-line px-2.5 py-1.5 text-left text-[13px] text-ink hover:bg-surface-2"
                  >
                    {suggestion}
                  </button>
                ))}
              </span>
            )}
          </Empty>
        ) : (
          <ol className="space-y-6">
            {turns.map((turn) => (
              <TurnView key={turn.id} turn={turn} />
            ))}
          </ol>
        )}
        <div ref={end} />
      </div>
      <Composer disabled={!ready} busy={busy} />
    </div>
  );
}

function Composer({ disabled, busy }: { disabled: boolean; busy: boolean }) {
  const [text, setText] = useState("");
  const [scoped, setScoped] = useState(false);
  const ask = useUi((state) => state.ask);
  const stop = useUi((state) => state.stopAsking);
  const clear = useUi((state) => state.clearTurns);
  const hasTurns = useUi((state) => state.turns.length > 0);
  const selected = useUi((state) => state.selected);
  const document = selected && parseNode(selected.id).kind === "document" ? selected : null;

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    const question = text.trim();
    if (!question || busy || disabled) return;
    setText("");
    void ask(question, scoped ? document : null);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) submit(event);
  };

  return (
    <form onSubmit={submit} className="sticky bottom-0 -mx-4 mt-4 bg-surface px-4 pt-2 pb-4">
      <div className="rounded-lg border border-line-2 focus-within:border-ink">
        <textarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
          rows={2}
          maxLength={2000}
          disabled={disabled}
          aria-label="Your question"
          placeholder={disabled ? "Add a document first" : "Ask a question…"}
          className="block w-full resize-none bg-transparent px-3 pt-2.5 text-sm outline-none placeholder:text-ink-2"
        />
        <div className="flex items-center gap-2 px-2 pb-2">
          {document && (
            <label className="flex min-w-0 items-center gap-1.5 text-xs text-ink-2">
              <input
                type="checkbox"
                checked={scoped}
                onChange={(event) => setScoped(event.target.checked)}
                className="accent-(--ink)"
              />
              <span className="truncate">Only in “{document.label}”</span>
            </label>
          )}
          <span className="ml-auto flex shrink-0 items-center gap-1.5">
            {hasTurns && !busy && (
              <Button size="sm" variant="ghost" onClick={clear}>
                Clear
              </Button>
            )}
            {busy ? (
              <Button size="sm" variant="solid" onClick={stop} aria-label="Stop answering">
                <Square className="size-3 fill-current" />
                Stop
              </Button>
            ) : (
              <Button
                size="sm"
                variant="solid"
                type="submit"
                disabled={disabled || text.trim() === ""}
                aria-label="Ask"
              >
                <ArrowUp className="size-3.5" />
                Ask
              </Button>
            )}
          </span>
        </div>
      </div>
    </form>
  );
}

function TurnView({ turn }: { turn: Turn }) {
  const [shown, setShown] = useState<number | null>(null);
  const cards = useRef(new Map<number, HTMLLIElement>());

  const showSource = (index: number) => {
    setShown(index);
    cards.current.get(index)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };

  return (
    <li>
      <p className="text-[15px] leading-snug font-semibold">{turn.question}</p>
      {turn.scope && <p className="mt-0.5 text-xs text-ink-2">Only in “{turn.scope.label}”</p>}

      {turn.status === "running" && turn.answer === "" && <Steps current={turn.step} />}

      {turn.answer && (
        <div className="mt-2">
          <Markdown onCitation={showSource}>
            {linkCitations(turn.answer, turn.sources.length)}
          </Markdown>
        </div>
      )}
      {turn.status === "running" && turn.answer !== "" && (
        <span aria-hidden className="mt-1 inline-block h-3.5 w-1.5 animate-pulse bg-ink" />
      )}
      {turn.status === "stopped" && <p className="mt-2 text-xs text-ink-2">Stopped.</p>}
      {turn.status === "error" && (
        <div className="mt-2">
          <ErrorNote>{turn.error}</ErrorNote>
        </div>
      )}

      {turn.sources.length > 0 && turn.status !== "running" && (
        <details className="group mt-3" open>
          <summary className="cursor-pointer text-[11px] font-semibold tracking-wider text-ink-2 uppercase select-none">
            Sources ({turn.sources.length})
          </summary>
          <ol className="mt-2 space-y-1.5">
            {turn.sources.map((source) => (
              <SourceCard
                key={source.index}
                source={source}
                lit={shown === source.index}
                register={(element) => {
                  if (element) cards.current.set(source.index, element);
                  else cards.current.delete(source.index);
                }}
              />
            ))}
          </ol>
        </details>
      )}
    </li>
  );
}

const STEPS: { step: AskStep; label: string }[] = [
  { step: "retrieve", label: "Searching the library" },
  { step: "expand", label: "Following the graph" },
  { step: "generate", label: "Writing the answer" },
];

/** The answering workflow's stages, ticked off as the server reports them. */
function Steps({ current }: { current: AskStep | null }) {
  const at = STEPS.findIndex((item) => item.step === current);
  return (
    <ol className="mt-2 space-y-1 text-[13px]" aria-live="polite">
      {STEPS.map((item, index) => (
        <li
          key={item.step}
          className={cx("flex items-center gap-2", index > at && "text-ink-2 opacity-60")}
        >
          <span className="flex size-4 items-center justify-center">
            {index < at ? (
              <Check aria-hidden className="size-3.5 text-good-text" />
            ) : index === at ? (
              <Spinner className="size-3.5" />
            ) : (
              <span className="size-1.5 rounded-full bg-line-2" />
            )}
          </span>
          {item.label}
        </li>
      ))}
    </ol>
  );
}

function SourceCard({
  source,
  lit,
  register,
}: {
  source: Source;
  lit: boolean;
  register: (element: HTMLLIElement | null) => void;
}) {
  const select = useUi((state) => state.select);
  const section = source.section.startsWith(source.document_title)
    ? source.section.slice(source.document_title.length).replace(/^ > /, "")
    : source.section;

  return (
    <li ref={register}>
      <button
        type="button"
        onClick={() =>
          select({ id: documentNode(source.document_id), label: source.document_title })
        }
        className={cx(
          "flex w-full gap-2.5 rounded-md border px-2.5 py-2 text-left transition-colors hover:bg-surface-2",
          lit ? "border-ink" : "border-line",
        )}
      >
        <span className="flex size-5 shrink-0 items-center justify-center rounded bg-surface-2 text-[11px] font-semibold tabular-nums">
          {source.index}
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-1.5">
            <span className="truncate text-[13px] font-medium">{source.document_title}</span>
            {source.via === "graph" && (
              <span
                title="Not a search hit: reached through entities it shares with the passages that were"
                className="inline-flex shrink-0 items-center gap-1 rounded bg-surface-2 px-1.5 py-px text-[11px] text-ink-2"
              >
                <Waypoints aria-hidden className="size-3" />
                via graph
              </span>
            )}
          </span>
          {section && <span className="block truncate text-xs text-ink-2">{section}</span>}
          <span className="mt-0.5 line-clamp-2 text-xs text-ink-2">
            {previewText(source.excerpt)}
          </span>
        </span>
      </button>
    </li>
  );
}

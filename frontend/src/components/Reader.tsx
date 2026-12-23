import { X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { useMarkdown } from "../api/queries";
import { cx } from "../lib/cx";
import { useUi } from "../store";
import { Markdown } from "./Markdown";
import { ErrorNote, IconButton, Spinner } from "./ui";

/**
 * A document as the pipeline sees it: the markdown that conversion produced.
 *
 * This is the text that was chunked, embedded and given to the model, so it is
 * also the place to look when an answer seems wrong: if a table is garbled
 * here, the model never had a chance.
 */
export function Reader() {
  const id = useUi((state) => state.reading);
  const close = useUi((state) => state.read);
  const dialog = useRef<HTMLDialogElement>(null);
  const [raw, setRaw] = useState(false);
  const query = useMarkdown(id);

  // The native dialog brings focus trapping and Escape for free.
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (id && !element.open) element.showModal();
    if (!id && element.open) element.close();
  }, [id]);

  return (
    <dialog
      ref={dialog}
      onClose={() => close(null)}
      onClick={(event) => {
        if (event.target === dialog.current) close(null); // a click on the backdrop
      }}
      aria-labelledby="reader-title"
      className="m-auto h-[min(52rem,calc(100dvh-3rem))] w-[min(56rem,calc(100vw-2rem))] rounded-xl border border-line bg-surface p-0 text-ink shadow-2xl backdrop:bg-black/45"
    >
      {id && (
        <div className="flex h-full flex-col">
          <header className="flex items-center gap-3 border-b border-line py-2.5 pr-2.5 pl-5">
            <div className="min-w-0 flex-1">
              <h2 id="reader-title" className="truncate font-semibold">
                {query.data?.title ?? "Document"}
              </h2>
              <p className="text-xs text-ink-2">
                The converted markdown: exactly what is indexed and what the model reads.
              </p>
            </div>
            <div role="radiogroup" aria-label="View" className="flex rounded-md border border-line p-0.5">
              {[
                { value: false, label: "Rendered" },
                { value: true, label: "Source" },
              ].map((option) => (
                <button
                  key={option.label}
                  type="button"
                  role="radio"
                  aria-checked={raw === option.value}
                  onClick={() => setRaw(option.value)}
                  className={cx(
                    "h-6 rounded px-2.5 text-xs font-medium",
                    raw === option.value ? "bg-ink text-surface" : "text-ink-2 hover:text-ink",
                  )}
                >
                  {option.label}
                </button>
              ))}
            </div>
            <IconButton label="Close" onClick={() => close(null)}>
              <X className="size-4" />
            </IconButton>
          </header>
          <div className="scroll-quiet min-h-0 flex-1 overflow-y-auto px-5 py-4">
            {query.isPending ? (
              <div className="flex justify-center py-10">
                <Spinner />
              </div>
            ) : query.isError ? (
              <ErrorNote>{query.error.message}</ErrorNote>
            ) : raw ? (
              <pre className="font-mono text-xs leading-relaxed whitespace-pre-wrap">
                {query.data.markdown}
              </pre>
            ) : (
              <div className="mx-auto max-w-[44rem] text-[15px] leading-relaxed">
                <Markdown>{query.data.markdown}</Markdown>
              </div>
            )}
          </div>
        </div>
      )}
    </dialog>
  );
}

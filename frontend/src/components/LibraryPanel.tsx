import { CircleAlert, CircleSlash, FileUp } from "lucide-react";
import { useRef, useState } from "react";

import { isInFlight, useDocuments, useFormats, useUpload } from "../api/queries";
import type { DocumentSummary } from "../api/types";
import { cx } from "../lib/cx";
import { documentNode } from "../lib/nodes";
import { plural, stepActivity } from "../lib/text";
import { useUi } from "../store";
import { Empty, ErrorNote, Spinner } from "./ui";

export function LibraryPanel() {
  const documents = useDocuments();
  const count = documents.data?.length ?? 0;

  return (
    <section aria-label="Library" className="flex min-h-0 flex-col bg-surface">
      <header className="flex items-baseline justify-between px-4 pt-4 pb-3">
        <h2 className="font-semibold">Library</h2>
        {count > 0 && <span className="text-xs text-ink-2">{plural(count, "document")}</span>}
      </header>
      <div className="px-4 pb-3">
        <Dropzone />
      </div>
      <div className="scroll-quiet min-h-0 flex-1 overflow-y-auto border-t border-line">
        {documents.isPending ? (
          <div className="flex justify-center py-10">
            <Spinner />
          </div>
        ) : documents.isError ? (
          <div className="p-4">
            <ErrorNote>{documents.error.message}</ErrorNote>
          </div>
        ) : count === 0 ? (
          <Empty title="Nothing here yet">
            Add a few documents that have something in common. The repository's{" "}
            <code className="font-mono text-xs">samples/</code> folder has seven to start with.
          </Empty>
        ) : (
          <ul>
            {documents.data.map((document) => (
              <DocumentRow key={document.id} document={document} />
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

function Dropzone() {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const formats = useFormats();
  const upload = useUpload();
  const [notice, setNotice] = useState<string | null>(null);

  const send = (list: FileList | null) => {
    const files = Array.from(list ?? []);
    if (files.length === 0) return;
    setNotice(null);
    upload.mutate(files, {
      onSuccess: (results) => {
        const repeats = results.filter((result) => !result.created).length;
        if (repeats > 0) {
          setNotice(
            repeats === 1
              ? "One of those was already in the library."
              : `${repeats} of those were already in the library.`,
          );
        }
      },
    });
  };

  const accepted = formats.data?.map((capability) => `.${capability.format}`) ?? [];

  return (
    <div>
      <button
        type="button"
        onClick={() => input.current?.click()}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          send(event.dataTransfer.files);
        }}
        disabled={upload.isPending}
        className={cx(
          "flex w-full flex-col items-center gap-1 rounded-lg border border-dashed px-3 py-4 text-center transition-colors",
          over ? "border-ink bg-surface-2" : "border-line-2 hover:bg-surface-2",
        )}
      >
        {upload.isPending ? <Spinner /> : <FileUp aria-hidden className="size-5 text-ink-2" />}
        <span className="text-[13px] font-medium">
          {upload.isPending ? "Uploading…" : "Drop documents here, or choose files"}
        </span>
        <span className="text-xs text-ink-2">
          {accepted.length > 0
            ? accepted.filter((ext) => ext !== ".markdown" && ext !== ".htm").join(" ")
            : "PDF, Word, PowerPoint, Excel, HTML, text"}
        </span>
      </button>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        accept={accepted.join(",") || undefined}
        onChange={(event) => {
          send(event.target.files);
          event.target.value = ""; // so choosing the same file again still fires
        }}
      />
      {upload.isError && (
        <div className="mt-2">
          <ErrorNote>{upload.error.message}</ErrorNote>
        </div>
      )}
      {notice && <p className="mt-2 text-xs text-ink-2">{notice}</p>}
    </div>
  );
}

function DocumentRow({ document }: { document: DocumentSummary }) {
  const explore = useUi((state) => state.explore);
  const select = useUi((state) => state.select);
  const selected = useUi((state) => state.selected?.id === documentNode(document.id));
  const node = { id: documentNode(document.id), label: document.title };
  const ready = document.status === "ready";

  return (
    <li className="border-b border-line">
      <button
        type="button"
        // A finished document can be explored on the map; any other can only be inspected.
        onClick={() => (ready ? explore(node) : select(node))}
        aria-current={selected || undefined}
        className={cx(
          "flex w-full gap-3 px-4 py-2.5 text-left transition-colors hover:bg-surface-2",
          selected && "bg-surface-2",
        )}
      >
        <span className="mt-0.5 flex h-5 w-10 shrink-0 items-center justify-center rounded border border-line font-mono text-[10px] font-semibold text-ink-2 uppercase">
          {document.source_format.slice(0, 4) || "?"}
        </span>
        <span className="min-w-0 flex-1">
          <span className="line-clamp-2 text-[13px] leading-snug font-medium">{document.title}</span>
          <DocumentStatusLine document={document} />
        </span>
      </button>
    </li>
  );
}

function DocumentStatusLine({ document }: { document: DocumentSummary }) {
  if (isInFlight(document)) {
    const counted = document.stage_total > 0;
    const fraction = counted ? document.stage_done / document.stage_total : 0;
    return (
      <span className="mt-1 block">
        <span className="flex justify-between text-xs text-ink-2">
          <span>{stepActivity(document.status === "queued" ? null : document.stage)}</span>
          {counted && (
            <span className="tabular-nums">
              {document.stage_done}/{document.stage_total}
            </span>
          )}
        </span>
        <span
          role="progressbar"
          aria-label="Ingestion progress"
          aria-valuenow={counted ? Math.round(fraction * 100) : undefined}
          className="mt-1 block h-1 overflow-hidden rounded-full bg-line"
        >
          {counted ? (
            <span
              className="block h-full rounded-full bg-ink transition-[width] duration-300"
              style={{ width: `${Math.max(fraction * 100, 4)}%` }}
            />
          ) : (
            <span className="bar-indeterminate block h-full w-2/5 rounded-full bg-ink" />
          )}
        </span>
      </span>
    );
  }

  if (document.status === "failed" || document.status === "unsupported") {
    const Icon = document.status === "failed" ? CircleAlert : CircleSlash;
    return (
      <span className="mt-0.5 flex items-start gap-1 text-xs text-critical">
        <Icon aria-hidden className="mt-px size-3.5 shrink-0" />
        <span className="line-clamp-2">
          {document.status === "failed" ? "Failed: " : "Not supported: "}
          {document.error}
        </span>
      </span>
    );
  }

  const counts = [
    plural(document.chunks, "passage"),
    document.entities > 0 && plural(document.entities, "entity", "entities"),
  ]
    .filter(Boolean)
    .join(" · ");

  // The counts always show in full; a long document type is what gives way.
  return (
    <span className="mt-0.5 flex text-xs text-ink-2">
      {document.doc_type && (
        <span className="min-w-0 truncate" title={document.doc_type}>
          {document.doc_type}
        </span>
      )}
      <span className="shrink-0 whitespace-pre">
        {document.doc_type ? " · " : ""}
        {counts}
      </span>
    </span>
  );
}

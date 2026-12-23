import { Check, CircleAlert, Minus } from "lucide-react";

import type { DocumentDetail } from "../api/types";
import { formatDuration, stepLabel } from "../lib/text";
import { Spinner } from "./ui";

/**
 * The ingestion workflow as it ran for one document: every step, what it did
 * and how long it took. Steps still to come are listed too, greyed out.
 */
export function Pipeline({ document, steps }: { document: DocumentDetail; steps: string[] }) {
  const logged = new Map(document.pipeline.map((entry) => [entry.step, entry]));
  const running = document.status === "processing" ? document.stage : null;
  // A refused file stops after inspection; do not promise steps that will not run.
  const shown = document.status === "unsupported" ? steps.filter((step) => logged.has(step)) : steps;

  return (
    <ol className="space-y-px">
      {shown.map((step) => {
        const entry = logged.get(step);
        const active = running === step && !entry;
        return (
          <li key={step} className="flex gap-2.5 py-1">
            <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
              {active ? (
                <Spinner className="size-3.5" />
              ) : entry?.status === "done" ? (
                <Check aria-label="Done" className="size-3.5 text-good-text" />
              ) : entry?.status === "failed" ? (
                <CircleAlert aria-label="Failed" className="size-3.5 text-critical" />
              ) : entry?.status === "skipped" ? (
                <Minus aria-label="Skipped" className="size-3.5 text-ink-2" />
              ) : (
                <span aria-label="Not run" className="size-1.5 rounded-full bg-line-2" />
              )}
            </span>
            <span className="min-w-0 flex-1">
              <span className="flex items-baseline justify-between gap-2">
                <span className={entry || active ? "font-medium" : "text-ink-2"}>
                  {stepLabel(step)}
                </span>
                {entry?.ms != null && (
                  <span className="shrink-0 text-xs text-ink-2 tabular-nums">
                    {formatDuration(entry.ms)}
                  </span>
                )}
              </span>
              {entry?.detail && (
                <span
                  className={
                    entry.status === "failed"
                      ? "block text-xs text-critical"
                      : "block text-xs text-ink-2"
                  }
                >
                  {entry.detail}
                </span>
              )}
              {active && document.stage_total > 0 && (
                <span className="block text-xs text-ink-2 tabular-nums">
                  {document.stage_done} of {document.stage_total} passages
                </span>
              )}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

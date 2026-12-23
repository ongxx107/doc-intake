import { Moon, Sun, SunMoon } from "lucide-react";

import { useHealth } from "../api/queries";
import { plural } from "../lib/text";
import { useUi, type Theme } from "../store";
import { IconButton } from "./ui";

const NEXT_THEME: Record<Theme, Theme> = { system: "light", light: "dark", dark: "system" };
const THEME_LABEL: Record<Theme, string> = {
  system: "Theme: follows the system. Switch to light",
  light: "Theme: light. Switch to dark",
  dark: "Theme: dark. Switch to follow the system",
};

export function TopBar() {
  const health = useHealth();
  const theme = useUi((state) => state.theme);
  const setTheme = useUi((state) => state.setTheme);
  const ThemeIcon = theme === "system" ? SunMoon : theme === "light" ? Sun : Moon;
  const counts = health.data?.counts;

  return (
    <header className="flex h-12 items-center gap-4 border-b border-line bg-surface px-4">
      <h1 className="flex items-center gap-2 font-semibold tracking-tight">
        <Logo />
        doc-intake
      </h1>
      {counts && counts.documents > 0 && (
        <p className="hidden text-xs text-ink-2 md:block">
          {[
            plural(counts.chunks, "passage"),
            plural(counts.entities, "entity", "entities"),
            plural(counts.relations, "relation"),
          ].join(" · ")}
        </p>
      )}
      <div className="ml-auto flex items-center gap-2">
        <ModelStatus />
        <a
          href="/api/docs"
          target="_blank"
          rel="noreferrer"
          className="rounded px-1.5 py-1 text-xs font-medium text-ink-2 hover:bg-surface-2 hover:text-ink"
        >
          API
        </a>
        <IconButton label={THEME_LABEL[theme]} onClick={() => setTheme(NEXT_THEME[theme])}>
          <ThemeIcon className="size-4" />
        </IconButton>
      </div>
    </header>
  );
}

/** Whether the API is up and which model, if any, it will use. Never colour alone. */
function ModelStatus() {
  const health = useHealth();

  if (health.isPending) return null;
  const [dot, text, title] = health.isError
    ? ["bg-critical", "API offline", health.error.message]
    : health.data.llm
      ? [
          "bg-good",
          health.data.llm_model ?? "model",
          `Answers: ${health.data.llm_model}. Extraction: ${health.data.extraction_model}. Embeddings: ${health.data.embedding_model}.`,
        ]
      : [
          "bg-warning",
          "No model: search only",
          `No language model configured. Embeddings: ${health.data.embedding_model}.`,
        ];

  return (
    <p title={title} className="flex items-center gap-1.5 text-xs text-ink-2">
      <span aria-hidden className={`size-2 rounded-full ${dot}`} />
      <span className="font-mono">{text}</span>
    </p>
  );
}

function Logo() {
  return (
    <svg aria-hidden viewBox="0 0 24 24" className="size-5">
      <path d="M7 8.5 16.5 6M7 8.5l5 9.5M16.5 6 12 18" stroke="var(--line-2)" strokeWidth="1.5" />
      <rect x="3" y="4.5" width="8" height="8" rx="2" fill="var(--ink)" />
      <circle cx="17" cy="6" r="3.5" fill="var(--series-1)" />
      <circle cx="12" cy="18" r="3.5" fill="var(--series-2)" />
    </svg>
  );
}

// Small pure helpers for the text the API returns.

export interface Fragment {
  text: string;
  marked: boolean;
}

/** Split a search snippet on the server's << >> markers around matched words. */
export function splitHighlight(snippet: string): Fragment[] {
  const fragments: Fragment[] = [];
  const pattern = /<<(.*?)>>/gs;
  let cursor = 0;
  for (const match of snippet.matchAll(pattern)) {
    if (match.index > cursor) {
      fragments.push({ text: snippet.slice(cursor, match.index), marked: false });
    }
    fragments.push({ text: match[1] ?? "", marked: true });
    cursor = match.index + match[0].length;
  }
  if (cursor < snippet.length) fragments.push({ text: snippet.slice(cursor), marked: false });
  return fragments;
}

/**
 * Flatten a passage of markdown into one line of plain text, for a preview.
 *
 * Headings at the very top are dropped, because the breadcrumb beside every
 * preview already says them, unless a search match sits inside one. The
 * server's << >> match markers pass through untouched.
 */
export function previewText(markdown: string): string {
  return (
    markdown
      // Converter markers, such as a slide's number.
      .replace(/<!--[\s\S]*?-->/g, " ")
      .replace(/^(?:\s*#{1,6}[ \t]+(?![^\n]*<<)[^\n]*(?:\n|$))+/, "")
      .replace(/^[ \t]*#{1,6}[ \t]+/gm, "")
      // Tables: the rule under the header goes, cells are set apart by dots
      // and rows by semicolons.
      .replace(/^[ \t]*\|?(?:[ \t]*:?-{3,}:?[ \t]*\|?)+[ \t]*$/gm, "")
      .replace(/[ \t]*\|[ \t]*$/gm, ";")
      .replace(/^[ \t]*\|[ \t]*/gm, "")
      .replace(/[ \t]*\|[ \t]*/g, " · ")
      .replace(/^(?: · )+/gm, "")
      .replace(/^[ \t]*(?:[-*+]|\d+[.)])[ \t]+/gm, "")
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/\*\*|__|`/g, "")
      .replace(/\s+/g, " ")
      .trim()
      .replace(/;$/, "")
  );
}

const CODE = /(```[\s\S]*?(?:```|$)|`[^`\n]*`)/g;

/**
 * Turn the answer's citation markers into links: "[2]" becomes "[2](#source-2)".
 *
 * Only numbers that name a real source are linked, and code is left alone, so
 * an array index in a code sample stays an array index.
 */
export function linkCitations(markdown: string, sourceCount: number): string {
  return markdown
    .split(CODE)
    .map((part, i) =>
      i % 2 === 1
        ? part
        : part.replace(/\[(\d{1,2})\](?!\()/g, (whole, digits: string) => {
            const index = Number(digits);
            return index >= 1 && index <= sourceCount ? `[${index}](#source-${index})` : whole;
          }),
    )
    .join("");
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDuration(ms: number | null): string {
  if (ms === null) return "";
  if (ms < 1000) return `${ms} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  return `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`;
}

export function plural(count: number, noun: string, nouns = `${noun}s`): string {
  return `${count.toLocaleString("en")} ${count === 1 ? noun : nouns}`;
}

const STEP_LABELS: Record<string, string> = {
  inspect: "Inspect",
  convert: "Convert",
  chunk: "Chunk",
  embed: "Embed",
  profile: "Summarise",
  extract: "Extract",
  link: "Link",
};

export const stepLabel = (step: string) => STEP_LABELS[step] ?? step;

/** What each pipeline step is doing, for a document that is in it right now. */
const STEP_ACTIVITY: Record<string, string> = {
  inspect: "Checking the file",
  convert: "Converting to markdown",
  chunk: "Splitting into passages",
  embed: "Embedding passages",
  profile: "Writing a summary",
  extract: "Reading for entities",
  link: "Linking into the graph",
};

export const stepActivity = (step: string | null) =>
  (step && STEP_ACTIVITY[step]) ?? "Waiting to start";

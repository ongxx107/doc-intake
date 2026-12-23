import { describe, expect, it } from "vitest";

import {
  formatBytes,
  formatDuration,
  linkCitations,
  plural,
  previewText,
  splitHighlight,
} from "./text";

describe("previewText", () => {
  it("drops the leading heading and markdown marks", () => {
    expect(
      previewText("## Risks\n\n* **Fjordline** renews on 1 December.\n* See [the notes](a.md)."),
    ).toBe("Fjordline renews on 1 December. See the notes.");
  });

  it("sets table cells apart and drops the rule row", () => {
    expect(
      previewText("## Regional results\n\n| Region | Growth |\n| --- | ---: |\n| Iberia | 36.7% |"),
    ).toBe("Region · Growth; Iberia · 36.7%");
    expect(previewText("| Nordics | 1,840 |\n\nThe Nordics remain the largest region.")).toBe(
      "Nordics · 1,840; The Nordics remain the largest region.",
    );
  });

  it("removes converter comments and keeps later headings' words", () => {
    expect(previewText("## Milestones\n<!-- Slide number: 6 -->\nShip it.\n\n### Notes:\nLate.")).toBe(
      "Ship it. Notes: Late.",
    );
  });

  it("keeps a leading heading that holds a search match", () => {
    expect(previewText("## <<Storage>>\n\nReadings are stored in `PostgreSQL`.")).toBe(
      "<<Storage>> Readings are stored in PostgreSQL.",
    );
  });

  it("leaves plain prose alone", () => {
    expect(previewText("No readings were lost.\nPriya owns the follow-up.")).toBe(
      "No readings were lost. Priya owns the follow-up.",
    );
  });
});

describe("splitHighlight", () => {
  it("marks the words the server wrapped", () => {
    expect(splitHighlight("asked <<BlueCurrent>> Systems for a <<quote>>.")).toEqual([
      { text: "asked ", marked: false },
      { text: "BlueCurrent", marked: true },
      { text: " Systems for a ", marked: false },
      { text: "quote", marked: true },
      { text: ".", marked: false },
    ]);
  });

  it("returns plain text whole", () => {
    expect(splitHighlight("nothing matched")).toEqual([{ text: "nothing matched", marked: false }]);
    expect(splitHighlight("")).toEqual([]);
  });

  it("keeps angle brackets that are not markers", () => {
    expect(splitHighlight("a < b and x >> y")).toEqual([{ text: "a < b and x >> y", marked: false }]);
  });
});

describe("linkCitations", () => {
  it("links markers that name a source", () => {
    expect(linkCitations("Iberia grew 36.7% [1][3].", 3)).toBe(
      "Iberia grew 36.7% [1](#source-1)[3](#source-3).",
    );
  });

  it("leaves numbers with no matching source alone", () => {
    expect(linkCitations("See [4] and [0].", 3)).toBe("See [4] and [0].");
  });

  it("does not touch existing links or code", () => {
    expect(linkCitations("A [1](https://example.com) link.", 2)).toBe(
      "A [1](https://example.com) link.",
    );
    expect(linkCitations("Use `rows[1]` here [1].", 2)).toBe("Use `rows[1]` here [1](#source-1).");
    expect(linkCitations("```py\nx = a[1]\n```\nDone [2].", 2)).toBe(
      "```py\nx = a[1]\n```\nDone [2](#source-2).",
    );
  });

  it("copes with a code fence still being streamed", () => {
    expect(linkCitations("Before [1].\n```py\nx = a[1]", 1)).toBe(
      "Before [1](#source-1).\n```py\nx = a[1]",
    );
  });
});

describe("formatting", () => {
  it("formats sizes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(350 * 1024)).toBe("350 KB");
    expect(formatBytes(5.25 * 1024 * 1024)).toBe("5.3 MB");
  });

  it("formats durations", () => {
    expect(formatDuration(null)).toBe("");
    expect(formatDuration(160)).toBe("160 ms");
    expect(formatDuration(5370)).toBe("5.4 s");
    expect(formatDuration(125_000)).toBe("2 min 5 s");
  });

  it("pluralises", () => {
    expect(plural(1, "chunk")).toBe("1 chunk");
    expect(plural(1200, "entity", "entities")).toBe("1,200 entities");
  });
});

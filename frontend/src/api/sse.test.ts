import { describe, expect, it } from "vitest";

import { createEventParser } from "./sse";

describe("createEventParser", () => {
  it("parses complete events", () => {
    const parse = createEventParser();

    expect(parse('event: step\ndata: {"step":"retrieve"}\n\nevent: done\ndata: {}\n\n')).toEqual([
      { event: "step", data: '{"step":"retrieve"}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("joins an event that arrives in pieces", () => {
    const parse = createEventParser();

    expect(parse("event: tok")).toEqual([]);
    expect(parse('en\ndata: {"text":"Hel')).toEqual([]);
    expect(parse('lo"}\n')).toEqual([]);
    expect(parse("\nevent: done\ndata: {}\n\n")).toEqual([
      { event: "token", data: '{"text":"Hello"}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("accepts CRLF line endings and comment lines", () => {
    const parse = createEventParser();

    expect(parse(': keep-alive\r\n\r\nevent: token\r\ndata: {"text":"a"}\r\n\r\n')).toEqual([
      { event: "token", data: '{"text":"a"}' },
    ]);
  });

  it("keeps newlines inside the data of one event", () => {
    const parse = createEventParser();

    expect(parse("data: line one\ndata: line two\n\n")).toEqual([
      { event: "message", data: "line one\nline two" },
    ]);
  });
});

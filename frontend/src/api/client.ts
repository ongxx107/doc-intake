import { readEvents } from "./sse";
import type {
  AskEvent,
  DocumentDetail,
  DocumentSummary,
  EntityDetail,
  FormatCapability,
  Graph,
  Health,
  MarkdownDocument,
  SearchMode,
  SearchResponse,
  UploadResult,
} from "./types";

/** An error whose message is fit to show to the person using the app. */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function failure(response: Response): Promise<ApiError> {
  let message = `The server answered ${response.status}.`;
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") {
      message = body.detail;
    }
  } catch {
    // Not JSON: a proxy error page, or the API is not running at all.
    if (response.status >= 502) message = "The API is not reachable. Is the backend running?";
  }
  return new ApiError(response.status, message);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError(0, "The API is not reachable. Is the backend running?");
  }
  if (!response.ok) throw await failure(response);
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
}

export const api = {
  health: () => request<Health>("/health"),

  formats: () =>
    request<{ formats: FormatCapability[] }>("/formats").then((body) => body.formats),

  documents: () => request<DocumentSummary[]>("/documents"),

  document: (id: string) => request<DocumentDetail>(`/documents/${id}`),

  markdown: (id: string) => request<MarkdownDocument>(`/documents/${id}/markdown`),

  upload: (files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    return request<{ results: UploadResult[] }>("/documents", { method: "POST", body: form }).then(
      (body) => body.results,
    );
  },

  retry: (id: string) => request<DocumentSummary>(`/documents/${id}/retry`, { method: "POST" }),

  remove: (id: string) => request<void>(`/documents/${id}`, { method: "DELETE" }),

  entity: (id: string) => request<EntityDetail>(`/entities/${id}`),

  graph: (focus: string | null) =>
    request<Graph>(focus ? `/graph?focus=${encodeURIComponent(focus)}` : "/graph"),

  search: (query: string, mode: SearchMode, signal?: AbortSignal) =>
    request<SearchResponse>(
      `/search?${new URLSearchParams({ q: query, mode, limit: "12" }).toString()}`,
      { signal },
    ),

  /** Ask a question; events arrive as the workflow runs and the answer is written. */
  async *ask(
    question: string,
    documentId: string | null,
    signal: AbortSignal,
  ): AsyncGenerator<AskEvent> {
    const response = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, document_id: documentId }),
      signal,
    });
    if (!response.ok) throw await failure(response);
    for await (const { event, data } of readEvents(response)) {
      const payload = JSON.parse(data) as Record<string, unknown>;
      // `done` and `error` carry their type in the event name only.
      yield { ...payload, type: event } as AskEvent;
    }
  },
};

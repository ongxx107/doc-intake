import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { documentNode } from "../lib/nodes";
import { useUi } from "../store";
import { api } from "./client";
import type { DocumentSummary, SearchMode } from "./types";

export const keys = {
  health: ["health"] as const,
  formats: ["formats"] as const,
  documents: ["documents"] as const,
  document: (id: string) => ["documents", id] as const,
  markdown: (id: string) => ["documents", id, "markdown"] as const,
  entity: (id: string) => ["entities", id] as const,
  graph: (focus: string | null) => ["graph", focus ?? "overview"] as const,
  search: (query: string, mode: SearchMode) => ["search", mode, query] as const,
};

export const isInFlight = (document: Pick<DocumentSummary, "status">) =>
  document.status === "queued" || document.status === "processing";

/** How often to re-read something that is changing on the server. */
const POLL_MS = 1000;
/** How often to look for documents added elsewhere: another tab, or the API directly. */
const IDLE_POLL_MS = 15_000;

export function useHealth() {
  return useQuery({ queryKey: keys.health, queryFn: api.health, refetchInterval: 30_000 });
}

export function useFormats() {
  return useQuery({ queryKey: keys.formats, queryFn: api.formats, staleTime: Infinity });
}

export function useDocuments() {
  return useQuery({
    queryKey: keys.documents,
    queryFn: api.documents,
    // Poll quickly while something is being ingested, and lazily otherwise.
    refetchInterval: (query) => (query.state.data?.some(isInFlight) ? POLL_MS : IDLE_POLL_MS),
  });
}

export function useDocument(id: string) {
  return useQuery({
    queryKey: keys.document(id),
    queryFn: () => api.document(id),
    refetchInterval: (query) => (query.state.data && isInFlight(query.state.data) ? POLL_MS : false),
  });
}

export function useMarkdown(id: string | null) {
  return useQuery({
    queryKey: keys.markdown(id ?? ""),
    queryFn: () => api.markdown(id!),
    enabled: id !== null,
  });
}

export function useEntity(id: string) {
  return useQuery({ queryKey: keys.entity(id), queryFn: () => api.entity(id) });
}

export function useGraph(focus: string | null) {
  return useQuery({
    queryKey: keys.graph(focus),
    queryFn: () => api.graph(focus),
    // Keep the old map on screen while the next one loads, so it never blanks.
    placeholderData: keepPreviousData,
  });
}

export function useSearch(query: string, mode: SearchMode) {
  return useQuery({
    queryKey: keys.search(query, mode),
    queryFn: ({ signal }) => api.search(query, mode, signal),
    enabled: query.length > 0,
    placeholderData: keepPreviousData,
  });
}

/**
 * Everything derived from the library (the map, counts, entity pages, search
 * results) is stale the moment a document finishes ingesting or goes away.
 * Call once, near the root.
 */
export function useLibrarySync(): void {
  const client = useQueryClient();
  const { data } = useDocuments();
  const finished = data
    ?.filter((document) => !isInFlight(document))
    .map((document) => `${document.id}:${document.status}`)
    .sort()
    .join("|");

  useEffect(() => {
    if (finished === undefined) return;
    for (const queryKey of [["graph"], keys.health, ["entities"], ["search"]]) {
      void client.invalidateQueries({ queryKey });
    }
  }, [client, finished]);
}

export function useUpload() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.upload,
    onSuccess: () => client.invalidateQueries({ queryKey: keys.documents }),
  });
}

export function useRetry() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.retry,
    onSuccess: () => client.invalidateQueries({ queryKey: keys.documents }),
  });
}

export function useRemove() {
  const client = useQueryClient();
  const forget = useUi((state) => state.forget);
  return useMutation({
    mutationFn: api.remove,
    onSuccess: (_, id) => {
      forget(documentNode(id));
      client.removeQueries({ queryKey: keys.document(id) });
      return client.invalidateQueries({ queryKey: keys.documents });
    },
  });
}

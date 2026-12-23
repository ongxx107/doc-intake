import { create } from "zustand";

import { api } from "./api/client";
import type { AskStep, Source } from "./api/types";

/** A graph node as the UI refers to it: its id ("doc:…" or "ent:…") and a name to show. */
export interface NodeRef {
  id: string;
  label: string;
}

export type Tab = "ask" | "search" | "details";
export type Theme = "system" | "light" | "dark";

export interface Turn {
  id: number;
  question: string;
  /** The document the question was limited to, if any. */
  scope: NodeRef | null;
  step: AskStep | null;
  sources: Source[];
  answer: string;
  status: "running" | "done" | "stopped" | "error";
  error: string | null;
}

interface UiState {
  /** The node whose details are shown. */
  selected: NodeRef | null;
  /** The path explored on the map; the last entry is what the map is centred on. */
  trail: NodeRef[];
  tab: Tab;
  /** Document id whose converted markdown is open in the reader. */
  reading: string | null;
  theme: Theme;
  turns: Turn[];

  select: (node: NodeRef | null) => void;
  explore: (node: NodeRef) => void;
  backTo: (index: number) => void;
  forget: (nodeId: string) => void;
  setTab: (tab: Tab) => void;
  read: (documentId: string | null) => void;
  setTheme: (theme: Theme) => void;
  ask: (question: string, scope: NodeRef | null) => Promise<void>;
  stopAsking: () => void;
  clearTurns: () => void;
}

const THEME_KEY = "doc-intake.theme";

function storedTheme(): Theme {
  try {
    const value = localStorage.getItem(THEME_KEY);
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system";
  }
}

export function applyTheme(theme: Theme): void {
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
}

// One answer streams at a time; this aborts it.
let asking: AbortController | null = null;
let nextTurn = 1;

export const useUi = create<UiState>((set) => {
  const patchTurn = (id: number, patch: (turn: Turn) => Partial<Turn>) =>
    set((state) => ({
      turns: state.turns.map((turn) => (turn.id === id ? { ...turn, ...patch(turn) } : turn)),
    }));

  return {
    selected: null,
    trail: [],
    tab: "ask",
    reading: null,
    theme: storedTheme(),
    turns: [],

    select: (node) => set(node ? { selected: node, tab: "details" } : { selected: null }),

    explore: (node) =>
      set((state) => {
        // Going back to somewhere already on the path shortens it instead of looping.
        const at = state.trail.findIndex((step) => step.id === node.id);
        const trail = at === -1 ? [...state.trail, node] : state.trail.slice(0, at + 1);
        return { trail, selected: node, tab: "details" };
      }),

    backTo: (index) =>
      set((state) => {
        const trail = state.trail.slice(0, index + 1);
        return { trail, selected: trail.at(-1) ?? null };
      }),

    forget: (nodeId) =>
      set((state) => ({
        trail: state.trail.filter((step) => step.id !== nodeId),
        selected: state.selected?.id === nodeId ? null : state.selected,
        reading: nodeId === `doc:${state.reading}` ? null : state.reading,
      })),

    setTab: (tab) => set({ tab }),

    read: (documentId) => set({ reading: documentId }),

    setTheme: (theme) => {
      try {
        if (theme === "system") localStorage.removeItem(THEME_KEY);
        else localStorage.setItem(THEME_KEY, theme);
      } catch {
        // Storage can be unavailable; the choice then lasts for this visit.
      }
      applyTheme(theme);
      set({ theme });
    },

    ask: async (question, scope) => {
      asking?.abort();
      const controller = new AbortController();
      asking = controller;
      const id = nextTurn++;
      set((state) => ({
        turns: [
          ...state.turns,
          { id, question, scope, step: null, sources: [], answer: "", status: "running", error: null },
        ],
      }));

      try {
        const documentId = scope ? scope.id.slice(4) : null;
        for await (const event of api.ask(question, documentId, controller.signal)) {
          switch (event.type) {
            case "step":
              patchTurn(id, () => ({ step: event.step }));
              break;
            case "sources":
              patchTurn(id, () => ({ sources: event.sources }));
              break;
            case "token":
              patchTurn(id, (turn) => ({ answer: turn.answer + event.text }));
              break;
            case "error":
              patchTurn(id, () => ({ status: "error", error: event.message }));
              break;
            case "done":
              patchTurn(id, () => ({ status: "done" }));
              break;
          }
        }
        // A stream that ends without saying so was cut off on the way.
        patchTurn(id, (turn) =>
          turn.status === "running"
            ? { status: "error", error: "The connection closed before the answer finished." }
            : {},
        );
      } catch (error) {
        if (controller.signal.aborted) {
          patchTurn(id, () => ({ status: "stopped" }));
        } else {
          const message = error instanceof Error ? error.message : "Something went wrong.";
          patchTurn(id, () => ({ status: "error", error: message }));
        }
      } finally {
        if (asking === controller) asking = null;
      }
    },

    stopAsking: () => asking?.abort(),

    clearTurns: () => {
      asking?.abort();
      set({ turns: [] });
    },
  };
});

export const isAsking = (state: UiState) => state.turns.at(-1)?.status === "running";

import { ChevronRight, List, Network, Waypoints } from "lucide-react";
import { lazy, Suspense, useRef, useState, useSyncExternalStore, type Ref } from "react";

import { useGraph } from "../api/queries";
import type { Graph, GraphNode } from "../api/types";
import { cx } from "../lib/cx";
import { ENTITY_GROUPS, groupOf, type EntityGroup } from "../lib/nodes";
import { plural } from "../lib/text";
import { useUi, type NodeRef } from "../store";
import { DocumentGlyph, Empty, EntityDot, ErrorNote, IconButton, Spinner } from "./ui";

// The graph library and its physics engine load apart from the first paint.
const GraphCanvas = lazy(() => import("./GraphCanvas"));

const asRef = (node: GraphNode): NodeRef => ({ id: node.id, label: node.label });

export function MapPanel() {
  const trail = useUi((state) => state.trail);
  const selected = useUi((state) => state.selected);
  const select = useUi((state) => state.select);
  const explore = useUi((state) => state.explore);
  const theme = useUi((state) => state.theme);
  const systemDark = useSystemDark();
  const [view, setView] = useState<"map" | "list">("map");
  const legend = useRef<HTMLDivElement>(null);

  const focus = trail.at(-1) ?? null;
  const graph = useGraph(focus?.id ?? null);
  const nodes = graph.data?.nodes ?? [];

  return (
    <section aria-label="Map" className="flex min-h-0 min-w-0 flex-col bg-surface">
      <header className="flex items-center gap-2 border-b border-line py-2 pr-2 pl-4">
        <Trail />
        <div className="ml-auto flex shrink-0 items-center gap-1">
          {graph.isFetching && <Spinner />}
          <IconButton
            label="Show as a map"
            aria-pressed={view === "map"}
            onClick={() => setView("map")}
            className={cx(view === "map" && "bg-surface-2 text-ink")}
          >
            <Network className="size-4" />
          </IconButton>
          <IconButton
            label="Show as a list"
            aria-pressed={view === "list"}
            onClick={() => setView("list")}
            className={cx(view === "list" && "bg-surface-2 text-ink")}
          >
            <List className="size-4" />
          </IconButton>
        </div>
      </header>

      <div className="relative flex min-h-0 flex-1 flex-col">
        {graph.isError ? (
          <div className="p-4">
            <ErrorNote>{graph.error.message}</ErrorNote>
          </div>
        ) : graph.isPending ? (
          <div className="flex flex-1 items-center justify-center">
            <Spinner />
          </div>
        ) : nodes.length === 0 ? (
          <div className="flex flex-1 items-center justify-center">
            <Empty icon={<Waypoints className="size-7" />} title="The map is empty">
              {focus
                ? "Nothing is connected to this yet."
                : "Documents appear here once they are ingested, joined by the people, products and ideas they mention."}
            </Empty>
          </div>
        ) : view === "map" ? (
          <Suspense fallback={null}>
            <div className="relative min-h-0 flex-1">
              <GraphCanvas
                graph={graph.data}
                selectedId={selected?.id ?? null}
                focusId={focus?.id ?? null}
                themeKey={`${theme}:${systemDark}`}
                overlay={legend}
                onSelect={(node) => select(node ? asRef(node) : null)}
                onExplore={(node) => explore(asRef(node))}
              />
            </div>
            <Legend ref={legend} graph={graph.data} />
          </Suspense>
        ) : (
          <div className="relative min-h-0 flex-1">
            <NodeList graph={graph.data} />
          </div>
        )}
      </div>
    </section>
  );
}

/** The path taken through the map. Each step goes back to that point. */
function Trail() {
  const trail = useUi((state) => state.trail);
  const backTo = useUi((state) => state.backTo);

  return (
    <nav aria-label="Exploration path" className="flex min-w-0 items-center gap-0.5 text-[13px]">
      <button
        type="button"
        onClick={() => backTo(-1)}
        aria-current={trail.length === 0 ? "page" : undefined}
        className={cx(
          "shrink-0 rounded px-1.5 py-0.5 hover:bg-surface-2",
          trail.length === 0 ? "font-semibold" : "text-ink-2",
        )}
      >
        Whole library
      </button>
      {trail.map((step, index) => {
        const last = index === trail.length - 1;
        // Every step can shrink to fit. The earlier ones give way first, down to
        // nothing if they must, so the current one stays readable longest.
        return (
          <span
            key={step.id}
            className={cx("flex min-w-0 items-center gap-0.5", !last && "shrink-[4] overflow-x-clip")}
          >
            <ChevronRight aria-hidden className="size-3.5 shrink-0 text-ink-2" />
            <button
              type="button"
              onClick={() => backTo(index)}
              aria-current={last ? "page" : undefined}
              title={step.label}
              className={cx(
                "truncate rounded px-1.5 py-0.5 hover:bg-surface-2",
                last ? "font-semibold" : "max-w-32 text-ink-2",
              )}
            >
              {step.label}
            </button>
          </span>
        );
      })}
    </nav>
  );
}

function Legend({ graph, ref }: { graph: Graph; ref: Ref<HTMLDivElement> }) {
  const groups = new Set(
    graph.nodes.filter((node) => node.kind === "entity").map((node) => groupOf(node.type)),
  );
  const kinds = new Set(graph.edges.map((edge) => edge.kind));

  // A strip under the map on a narrow screen, where there is no room to float
  // it; a card over the map's corner from 1024px up, which the map frames
  // itself around.
  return (
    <div
      ref={ref}
      className={cx(
        "pointer-events-none flex flex-wrap gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-xs text-ink-2",
        "lg:absolute lg:bottom-3 lg:left-3 lg:block lg:rounded-lg lg:border lg:bg-surface/90 lg:px-3 lg:backdrop-blur-sm",
      )}
    >
      <ul className="contents lg:block lg:space-y-1">
        <li className="flex items-center gap-2">
          <DocumentGlyph /> Document
        </li>
        {(Object.keys(ENTITY_GROUPS) as EntityGroup[])
          .filter((group) => groups.has(group))
          .map((group) => (
            <li key={group} className="flex items-center gap-2">
              <span
                aria-hidden
                className="inline-block size-2.5 rounded-full"
                style={{ background: ENTITY_GROUPS[group].color }}
              />
              {ENTITY_GROUPS[group].label}
            </li>
          ))}
      </ul>
      {kinds.size > 0 && (
        <ul className="contents lg:mt-2 lg:block lg:space-y-1 lg:border-t lg:border-line lg:pt-2">
          {kinds.has("mentions") && <EdgeKey label="mentions" />}
          {kinds.has("relation") && <EdgeKey label="stated relation" strong />}
          {kinds.has("similar") && <EdgeKey label="similar content" strong dashed />}
        </ul>
      )}
    </div>
  );
}

function EdgeKey({ label, strong, dashed }: { label: string; strong?: boolean; dashed?: boolean }) {
  return (
    <li className="flex items-center gap-2">
      <span
        aria-hidden
        className={cx(
          "inline-block w-5 border-t",
          strong ? "border-ink-2" : "border-line-2",
          dashed && "border-dashed",
        )}
      />
      {label}
    </li>
  );
}

/** The same view as text: what is on the map, most connected first. */
function NodeList({ graph }: { graph: Graph }) {
  const selected = useUi((state) => state.selected);
  const select = useUi((state) => state.select);
  const explore = useUi((state) => state.explore);
  const documents = graph.nodes.filter((node) => node.kind === "document");
  const entities = graph.nodes.filter((node) => node.kind === "entity");

  const row = (node: GraphNode) => (
    <li key={node.id} className="flex items-center gap-1 border-b border-line pr-2">
      <button
        type="button"
        onClick={() => select(asRef(node))}
        aria-current={selected?.id === node.id || undefined}
        className={cx(
          "flex min-w-0 flex-1 items-center gap-2.5 px-4 py-2 text-left hover:bg-surface-2",
          selected?.id === node.id && "bg-surface-2",
        )}
      >
        {node.kind === "document" ? <DocumentGlyph /> : <EntityDot type={node.type} />}
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium">{node.label}</span>
        <span className="shrink-0 text-xs text-ink-2">
          {node.kind === "document"
            ? `${node.type ?? "document"} · ${plural(node.weight, "passage")}`
            : `${node.type ?? "entity"} · ${plural(node.documents ?? 0, "document")}`}
        </span>
      </button>
      <IconButton label={`Explore from ${node.label}`} onClick={() => explore(asRef(node))}>
        <Waypoints className="size-4" />
      </IconButton>
    </li>
  );

  return (
    <div className="scroll-quiet absolute inset-0 overflow-y-auto">
      <h3 className="px-4 pt-3 pb-1 text-[11px] font-semibold tracking-wider text-ink-2 uppercase">
        Documents ({documents.length})
      </h3>
      <ul>{documents.map(row)}</ul>
      {entities.length > 0 && (
        <>
          <h3 className="px-4 pt-4 pb-1 text-[11px] font-semibold tracking-wider text-ink-2 uppercase">
            Entities ({entities.length})
          </h3>
          <ul>{entities.map(row)}</ul>
        </>
      )}
    </div>
  );
}

const darkQuery = "(prefers-color-scheme: dark)";

function useSystemDark(): boolean {
  return useSyncExternalStore(
    (notify) => {
      const media = window.matchMedia(darkQuery);
      media.addEventListener("change", notify);
      return () => media.removeEventListener("change", notify);
    },
    () => window.matchMedia(darkQuery).matches,
  );
}

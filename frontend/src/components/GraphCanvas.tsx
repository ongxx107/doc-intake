import ForceGraph, { type LinkObject, type NodeObject } from "force-graph";
import { useEffect, useRef, type RefObject } from "react";

import type { Graph, GraphEdge, GraphNode } from "../api/types";
import { frameNodes, type Corner } from "../lib/frame";
import { groupOf, type EntityGroup } from "../lib/nodes";
import { plural } from "../lib/text";

type MapNode = GraphNode & NodeObject;
type MapLink = Omit<GraphEdge, "source" | "target"> & LinkObject<MapNode>;

interface Palette {
  surface: string;
  ink: string;
  ink2: string;
  line2: string;
  group: Record<EntityGroup, string>;
}

interface GraphCanvasProps {
  graph: Graph;
  /** The node whose details are open; drawn with a ring. */
  selectedId: string | null;
  /** The node the map is centred on, if it is not the overview. */
  focusId: string | null;
  /** Changes whenever the colour theme does, so the canvas repaints in it. */
  themeKey: string;
  /** What lies over the map's bottom-left corner, the legend. Nodes and labels are kept out from under it. */
  overlay?: RefObject<HTMLElement | null>;
  onSelect: (node: GraphNode | null) => void;
  onExplore: (node: GraphNode) => void;
}

const LABEL_PX = 11;
const LABEL_MAX = 28;
const DOUBLE_CLICK_MS = 350;
const MIN_ZOOM = 0.3;
const MAX_ZOOM = 6;
/** Air between the overlay and the nearest node, in pixels. */
const OVERLAY_GAP = 8;

/**
 * Room to leave around the graph when it is framed, in pixels. Framing goes by
 * where the nodes are, so this is what keeps the labels under the outermost
 * ones inside the canvas; a narrow canvas cannot spare as much.
 */
const fitPadding = (element: HTMLElement) =>
  Math.round(Math.max(28, Math.min(80, element.clientWidth * 0.12)));

/** How far the overlay reaches into the canvas from its bottom-left corner, if it lies over it at all. */
function coveredCorner(canvas: HTMLElement, overlay: HTMLElement | null | undefined): Corner | null {
  if (!overlay) return null;
  const outer = canvas.getBoundingClientRect();
  const inner = overlay.getBoundingClientRect();
  const overlaps =
    inner.width > 0 &&
    inner.left < outer.right &&
    inner.right > outer.left &&
    inner.top < outer.bottom &&
    inner.bottom > outer.top;
  return overlaps
    ? { width: inner.right - outer.left + OVERLAY_GAP, height: outer.bottom - inner.top + OVERLAY_GAP }
    : null;
}

/**
 * The map: documents and entities as a force-directed graph on a canvas.
 *
 * force-graph owns the canvas and the simulation; React only hands it data
 * and listens. Shape tells documents (squares) from entities (circles), colour
 * tells the three entity groups apart, and every mark that matters is labelled,
 * so nothing rests on colour alone.
 */
export default function GraphCanvas(props: GraphCanvasProps) {
  const container = useRef<HTMLDivElement>(null);
  const instance = useRef<ForceGraph<MapNode, MapLink> | null>(null);
  // The drawing callbacks outlive renders, so they read the latest props from here.
  const live = useRef(props);
  useEffect(() => {
    live.current = props;
  });
  const hovered = useRef<string | null>(null);
  const neighbours = useRef(new Map<string, Set<string>>());
  const palette = useRef<Palette>(readPalette());
  const fitPending = useRef(false);
  // Frames the whole graph over the given number of milliseconds, once there is one.
  const fit = useRef<(ms: number) => void>(() => undefined);
  // The corner the overlay covered when the graph was last framed.
  const covered = useRef<Corner | null>(null);

  useEffect(() => {
    const element = container.current;
    if (!element) return;

    const isLit = (id: string) => {
      const active = hovered.current;
      return active === null || active === id || neighbours.current.get(active)?.has(id) === true;
    };

    let lastClick = { id: "", at: 0 };

    const graph = new ForceGraph<MapNode, MapLink>(element)
      .nodeId("id")
      .nodeRelSize(1)
      .nodeVal((node) => radius(node) ** 2)
      .nodeLabel((node) => tooltip(node))
      .linkLabel((link) => link.label ?? "")
      .nodeCanvasObjectMode(() => "replace")
      .nodeCanvasObject((node, ctx, scale) => {
        const { x = 0, y = 0 } = node;
        const colors = palette.current;
        const r = radius(node);
        ctx.globalAlpha = isLit(node.id) ? 1 : 0.18;

        ctx.beginPath();
        if (node.kind === "document") ctx.roundRect(x - r, y - r, 2 * r, 2 * r, r * 0.32);
        else ctx.arc(x, y, r, 0, 2 * Math.PI);
        ctx.fillStyle = node.kind === "document" ? colors.ink : colors.group[groupOf(node.type)];
        ctx.fill();
        // A ring in the surface colour keeps touching marks apart.
        ctx.lineWidth = 2 / scale;
        ctx.strokeStyle = colors.surface;
        ctx.stroke();

        const { selectedId, focusId } = live.current;
        if (node.id === selectedId || node.id === focusId) {
          const gap = 3.5 / scale;
          ctx.beginPath();
          if (node.kind === "document") {
            ctx.roundRect(x - r - gap, y - r - gap, 2 * (r + gap), 2 * (r + gap), r * 0.32 + gap);
          } else {
            ctx.arc(x, y, r + gap, 0, 2 * Math.PI);
          }
          ctx.lineWidth = (node.id === selectedId ? 2 : 1.25) / scale;
          ctx.strokeStyle = colors.ink;
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
      })
      .nodePointerAreaPaint((node, color, ctx) => {
        // A target larger than the mark, so small nodes are easy to hit.
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(node.x ?? 0, node.y ?? 0, radius(node) + 4, 0, 2 * Math.PI);
        ctx.fill();
      })
      .linkColor((link) => {
        const lit = isLit(endId(link.source)) && isLit(endId(link.target));
        const base = link.kind === "mentions" ? palette.current.line2 : palette.current.ink2;
        return withAlpha(base, lit ? (link.kind === "mentions" ? 0.8 : 0.9) : 0.12);
      })
      .linkWidth((link) =>
        link.kind === "mentions" ? 0.6 + Math.min(link.weight, 4) * 0.25 : 1.2,
      )
      .linkLineDash((link) => (link.kind === "similar" ? [4, 3] : null))
      .linkDirectionalArrowLength((link) => (link.kind === "relation" ? 3.5 : 0))
      .linkDirectionalArrowRelPos(1)
      .onRenderFramePost((ctx, scale) => drawLabels(ctx, scale))
      .onNodeHover((node) => {
        hovered.current = node?.id ?? null;
        element.style.cursor = node ? "pointer" : "";
        repaint();
      })
      .onNodeClick((node) => {
        const now = performance.now();
        const again = lastClick.id === node.id && now - lastClick.at < DOUBLE_CLICK_MS;
        lastClick = { id: node.id, at: now };
        if (again) live.current.onExplore(node);
        else live.current.onSelect(node);
      })
      .onBackgroundClick(() => live.current.onSelect(null))
      .onEngineStop(() => {
        if (fitPending.current) {
          fitPending.current = false;
          fit.current(400);
        }
      })
      .warmupTicks(40)
      .cooldownTime(4000)
      .d3AlphaDecay(0.045)
      .d3VelocityDecay(0.35)
      .minZoom(MIN_ZOOM)
      .maxZoom(MAX_ZOOM);

    graph.d3Force("charge")?.strength(-260);
    graph
      .d3Force("link")
      ?.distance((link: MapLink) => (link.kind === "similar" ? 150 : link.kind === "relation" ? 70 : 85));

    function repaint() {
      // Re-setting an accessor is how force-graph is told to draw a frame.
      graph.nodeRelSize(1);
    }

    fit.current = (ms) => {
      covered.current = coveredCorner(element, live.current.overlay?.current);
      const frame = frameNodes(
        graph.graphData().nodes.map((node) => ({ x: node.x ?? 0, y: node.y ?? 0, r: radius(node) })),
        {
          width: graph.width(),
          height: graph.height(),
          padding: fitPadding(element),
          corner: covered.current,
          minZoom: MIN_ZOOM,
          maxZoom: MAX_ZOOM,
        },
      );
      if (!frame) return;
      graph.centerAt(frame.x, frame.y, ms);
      graph.zoom(frame.zoom, ms);
    };

    function drawLabels(ctx: CanvasRenderingContext2D, scale: number) {
      const colors = palette.current;
      const { selectedId, focusId } = live.current;
      const size = LABEL_PX / Math.max(scale, 0.75);
      ctx.font = `500 ${size}px system-ui, -apple-system, "Segoe UI", sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      ctx.lineJoin = "round";

      const priority = (node: MapNode) =>
        (node.id === hovered.current ? 1e6 : 0) +
        (node.id === selectedId || node.id === focusId ? 1e5 : 0) +
        (node.kind === "document" ? 1e4 : 0) +
        (node.documents ?? 0) * 100 +
        node.weight;

      // Most important first. A label goes under its node; if one already placed
      // is in the way it goes above instead, and if that is taken too it is skipped.
      type Box = [left: number, top: number, right: number, bottom: number];
      const placed: Box[] = [];
      const pad = 2 / scale;
      const touch = (a: Box, b: Box) =>
        a[0] < b[2] + pad && a[2] > b[0] - pad && a[1] < b[3] + pad && a[3] > b[1] - pad;

      // The corner under the overlay is taken as well. A label it crowds out
      // may go beside its node, where no other label is put.
      const corner = covered.current;
      let hidden: Box | null = null;
      if (corner) {
        const from = graph.screen2GraphCoords(0, graph.height() - corner.height);
        const to = graph.screen2GraphCoords(corner.width, graph.height());
        hidden = [from.x, from.y, to.x, to.y];
      }
      const isHidden = (box: Box) => hidden !== null && touch(box, hidden);
      const isFree = (box: Box) => !isHidden(box) && !placed.some((other) => touch(box, other));

      for (const node of [...graph.graphData().nodes].sort((a, b) => priority(b) - priority(a))) {
        if (!isLit(node.id)) continue;
        const forced = priority(node) >= 1e5;
        if (!forced && node.kind === "entity" && scale < 0.7) continue;

        const text =
          node.label.length > LABEL_MAX ? `${node.label.slice(0, LABEL_MAX - 1)}…` : node.label;
        const width = ctx.measureText(text).width;
        const x = node.x ?? 0;
        const y = node.y ?? 0;
        const gap = radius(node) + 3 / scale;
        const below: Box = [x - width / 2, y + gap, x + width / 2, y + gap + size];
        const above: Box = [x - width / 2, y - gap - size, x + width / 2, y - gap];
        const beside: Box = [x + gap, y - size / 2, x + gap + width, y + size / 2];

        const spots = isHidden(below) || isHidden(above) ? [below, above, beside] : [below, above];
        const spot = spots.find(isFree) ?? (forced ? below : undefined);
        if (!spot) continue;
        placed.push(spot);

        // A halo in the surface colour keeps text readable over links.
        const middle = (spot[0] + spot[2]) / 2;
        ctx.lineWidth = 3 / scale;
        ctx.strokeStyle = colors.surface;
        ctx.strokeText(text, middle, spot[1]);
        ctx.fillStyle = node.kind === "document" || forced ? colors.ink : colors.ink2;
        ctx.fillText(text, middle, spot[1]);
      }
    }

    let refit: ReturnType<typeof setTimeout> | undefined;
    const observer = new ResizeObserver(([entry]) => {
      if (!entry) return;
      graph.width(entry.contentRect.width).height(entry.contentRect.height);
      // Keep the graph framed when the panel changes size.
      clearTimeout(refit);
      refit = setTimeout(() => fit.current(200), 150);
    });
    observer.observe(element);

    instance.current = graph;
    return () => {
      clearTimeout(refit);
      observer.disconnect();
      fit.current = () => undefined;
      graph._destructor();
      instance.current = null;
      element.replaceChildren();
    };
  }, []);

  // New data: keep the position of every node that stays, so the map morphs
  // instead of jumping.
  useEffect(() => {
    const graph = instance.current;
    if (!graph) return;
    const previous = new Map(graph.graphData().nodes.map((node) => [node.id, node]));
    const nodes: MapNode[] = props.graph.nodes.map((node) => {
      const old = previous.get(node.id);
      return old ? { ...node, x: old.x, y: old.y, vx: old.vx, vy: old.vy } : { ...node };
    });
    const links: MapLink[] = props.graph.edges.map((edge) => ({ ...edge }));

    const adjacency = new Map<string, Set<string>>();
    for (const edge of props.graph.edges) {
      if (!adjacency.has(edge.source)) adjacency.set(edge.source, new Set());
      if (!adjacency.has(edge.target)) adjacency.set(edge.target, new Set());
      adjacency.get(edge.source)!.add(edge.target);
      adjacency.get(edge.target)!.add(edge.source);
    }
    neighbours.current = adjacency;
    hovered.current = null;
    fitPending.current = true;
    graph.graphData({ nodes, links });

    // Frame the new view straight away, from the warm-up layout; the fit when
    // the simulation stops then only has to make a small correction.
    const early = setTimeout(() => fit.current(300), 250);
    return () => clearTimeout(early);
  }, [props.graph]);

  // Selection, focus and theme only change how things are drawn.
  useEffect(() => {
    palette.current = readPalette();
    instance.current?.nodeRelSize(1);
  }, [props.selectedId, props.focusId, props.themeKey]);

  return (
    <div
      ref={container}
      role="img"
      aria-label="Map of documents and the entities that connect them. The list view has the same content as text."
      className="absolute inset-0 overflow-hidden"
    />
  );
}

function radius(node: GraphNode): number {
  return node.kind === "document"
    ? 6 + Math.min(Math.sqrt(node.weight), 5)
    : 4 + Math.min(Math.sqrt(node.weight) * 1.3, 7);
}

function endId(end: MapLink["source"]): string {
  return typeof end === "object" ? String(end.id) : String(end);
}

/** The hover card. Built from DOM nodes: names come from documents and are not trusted as HTML. */
function tooltip(node: GraphNode): HTMLElement {
  const root = document.createElement("div");
  const name = document.createElement("strong");
  name.textContent = node.label;
  const detail = document.createElement("div");
  detail.textContent =
    node.kind === "document"
      ? `${node.type ?? "document"} · ${plural(node.weight, "passage")}`
      : `${node.type ?? "entity"} · ${plural(node.weight, "mention")} in ${plural(node.documents ?? 0, "document")}`;
  const hint = document.createElement("div");
  hint.textContent = "Click for details, double-click to explore";
  hint.style.opacity = "0.7";
  root.append(name, detail, hint);
  return root;
}

function readPalette(): Palette {
  const style = getComputedStyle(document.documentElement);
  const read = (name: string) => style.getPropertyValue(name).trim();
  return {
    surface: read("--surface"),
    ink: read("--ink"),
    ink2: read("--ink-2"),
    line2: read("--line-2"),
    group: { who: read("--series-1"), what: read("--series-2"), topic: read("--series-3") },
  };
}

function withAlpha(hex: string, alpha: number): string {
  const value = Number.parseInt(hex.slice(1), 16);
  return `rgb(${(value >> 16) & 255} ${(value >> 8) & 255} ${value & 255} / ${alpha})`;
}

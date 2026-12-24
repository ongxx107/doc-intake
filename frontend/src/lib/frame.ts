// Framing the map: the zoom and position that show every node at once.

/** A node as framing sees it: a disc in the graph's own coordinates. */
export interface Disc {
  x: number;
  y: number;
  r: number;
}

/** How far something laid over the canvas reaches in from its bottom-left corner, in pixels. */
export interface Corner {
  width: number;
  height: number;
}

export interface FrameOptions {
  /** The canvas, in pixels. */
  width: number;
  height: number;
  /** Room to leave between the nodes and the edge of the canvas. */
  padding: number;
  /** The part of the canvas that is covered, if any. */
  corner?: Corner | null;
  minZoom: number;
  maxZoom: number;
}

export interface Frame {
  /** Pixels per graph unit. */
  zoom: number;
  /** The graph point shown in the middle of the canvas. */
  x: number;
  y: number;
}

const EPSILON = 1e-6;

/**
 * The frame that shows every node, as large as it can be, with none of them
 * under the covered corner.
 *
 * A node is clear of the corner when it is right of it or above it. Moving the
 * graph right and up only ever helps, and so does zooming out, so the largest
 * zoom that works is the largest one that works with the graph pushed into the
 * top right. At that zoom the graph then sits as near the middle as it can.
 *
 * If the corner cannot be avoided (it leaves no room, or the zoom would go
 * under the minimum), the nodes are centred as if it were not there.
 */
export function frameNodes(nodes: readonly Disc[], options: FrameOptions): Frame | null {
  if (nodes.length === 0) return null;
  const { width, height, padding, corner, minZoom, maxZoom } = options;

  let left = Infinity;
  let right = -Infinity;
  let top = Infinity;
  let bottom = -Infinity;
  for (const { x, y, r } of nodes) {
    left = Math.min(left, x - r);
    right = Math.max(right, x + r);
    top = Math.min(top, y - r);
    bottom = Math.max(bottom, y + r);
  }
  const centred = (zoom: number): Frame => ({ zoom, x: (left + right) / 2, y: (top + bottom) / 2 });

  // The largest zoom at which the nodes fit between the paddings.
  const fit = Math.min(
    (width - 2 * padding) / Math.max(right - left, EPSILON),
    (height - 2 * padding) / Math.max(bottom - top, EPSILON),
  );
  const zoom = Math.min(Math.max(fit, minZoom), maxZoom);
  if (!corner || corner.width <= 0 || corner.height <= 0) return centred(zoom);

  // What is left of the padded canvas to the right of the corner, and above it.
  const edgeX = corner.width;
  const edgeY = height - corner.height;
  const roomX = width - padding - edgeX;
  const roomY = edgeY - padding;

  // With the graph in the top right, a node is right of the corner up to one
  // zoom and above it up to another; the larger of the two is its limit.
  let limit = Infinity;
  for (const { x, y, r } of nodes) {
    limit = Math.min(
      limit,
      Math.max(
        roomX / Math.max(right - (x - r), EPSILON),
        roomY / Math.max(y + r - top, EPSILON),
      ),
    );
  }
  const clear = Math.min(zoom, limit);
  if (clear < minZoom || clear > fit) return centred(zoom);

  // Where the graph may sit at this zoom, as the screen position of its origin.
  const maxX = width - padding - clear * right;
  const minY = padding - clear * top;
  const midX = width / 2 - (clear * (left + right)) / 2;
  const midY = height / 2 - (clear * (top + bottom)) / 2;

  // Each node asks for the origin to be at least this far right, or else at
  // most this far down.
  const asks = nodes
    .map(({ x, y, r }) => ({ x: edgeX - clear * (x - r), y: edgeY - clear * (y + r) }))
    .sort((a, b) => b.x - a.x);

  // Try each distance to the right that satisfies one more node, furthest
  // first, and move up just enough for the nodes it leaves unsatisfied. The
  // nearest of those to the middle wins.
  const stops = [maxX, ...asks.map((ask) => ask.x).filter((x) => x > midX && x < maxX), midX];
  let best = { x: maxX, y: minY, distance: Infinity };
  let ceiling = Infinity;
  let next = 0;
  for (const x of stops) {
    for (let ask = asks[next]; ask && ask.x > x + EPSILON; ask = asks[++next]) {
      ceiling = Math.min(ceiling, ask.y);
    }
    const y = Math.min(midY, ceiling);
    if (y < minY - EPSILON) break; // Further left only asks for more height.
    const distance = (x - midX) ** 2 + (y - midY) ** 2;
    if (distance < best.distance) best = { x, y, distance };
  }

  const middle = centred(clear);
  return {
    zoom: clear,
    x: middle.x - (best.x - midX) / clear,
    y: middle.y - (best.y - midY) / clear,
  };
}

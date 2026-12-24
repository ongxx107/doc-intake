import { describe, expect, it } from "vitest";

import { frameNodes, type Corner, type Disc, type Frame, type FrameOptions } from "./frame";

const canvas = (width: number, height: number, corner?: Corner): FrameOptions => ({
  width,
  height,
  padding: 50,
  corner,
  minZoom: 0.3,
  maxZoom: 6,
});

/** Where a node ends up on the canvas: its box, in pixels. */
function onScreen(node: Disc, frame: Frame, { width, height }: FrameOptions) {
  const x = (node.x - frame.x) * frame.zoom + width / 2;
  const y = (node.y - frame.y) * frame.zoom + height / 2;
  const r = node.r * frame.zoom;
  return { left: x - r, right: x + r, top: y - r, bottom: y + r };
}

function isCovered(node: Disc, frame: Frame, options: FrameOptions): boolean {
  const { corner, height } = options;
  if (!corner) return false;
  const box = onScreen(node, frame, options);
  return box.left < corner.width - 1e-3 && box.bottom > height - corner.height + 1e-3;
}

function isInside(node: Disc, frame: Frame, options: FrameOptions): boolean {
  const { width, height, padding } = options;
  const box = onScreen(node, frame, options);
  return (
    box.left >= padding - 1e-3 &&
    box.right <= width - padding + 1e-3 &&
    box.top >= padding - 1e-3 &&
    box.bottom <= height - padding + 1e-3
  );
}

describe("frameNodes", () => {
  it("has nothing to frame in an empty graph", () => {
    expect(frameNodes([], canvas(800, 600))).toBeNull();
  });

  it("fits the nodes between the paddings and centres them", () => {
    const nodes = [
      { x: 0, y: 0, r: 10 },
      { x: 400, y: 200, r: 10 },
    ];
    // 420 by 220 graph units into 700 by 500 pixels: the width decides.
    expect(frameNodes(nodes, canvas(800, 600))).toEqual({ zoom: 700 / 420, x: 200, y: 100 });
  });

  it("shows a lone node in the middle at the largest zoom", () => {
    expect(frameNodes([{ x: 30, y: -20, r: 8 }], canvas(800, 600))).toEqual({ zoom: 6, x: 30, y: -20 });
  });

  it("stays at the smallest zoom, centred, when the graph is too large to fit", () => {
    const nodes = [
      { x: 0, y: 0, r: 10 },
      { x: 9000, y: 0, r: 10 },
    ];
    const corner = { width: 150, height: 150 };
    expect(frameNodes(nodes, canvas(800, 600, corner))).toEqual({ zoom: 0.3, x: 4500, y: 0 });
  });

  it("leaves the frame alone when no node would be under the corner", () => {
    const nodes = [
      { x: 0, y: 0, r: 10 },
      { x: 400, y: 200, r: 10 },
    ];
    const corner = { width: 150, height: 150 };
    expect(frameNodes(nodes, canvas(800, 600, corner))).toEqual(frameNodes(nodes, canvas(800, 600)));
  });

  it("slides the graph aside, at the same zoom, when there is room to spare", () => {
    const nodes = [
      { x: 0, y: 300, r: 10 },
      { x: 200, y: 0, r: 10 },
      { x: 400, y: 300, r: 10 },
    ];
    const options = canvas(1000, 600, { width: 250, height: 150 });
    const plain = frameNodes(nodes, { ...options, corner: null })!;
    expect(isCovered(nodes[0]!, plain, options)).toBe(true);

    const frame = frameNodes(nodes, options)!;
    expect(frame.zoom).toBe(plain.zoom);
    expect(frame.y).toBe(plain.y);
    // Moved right by just enough for the node to touch the corner's edge.
    expect(onScreen(nodes[0]!, frame, options).left).toBeCloseTo(250, 6);
    expect(nodes.every((node) => isInside(node, frame, options))).toBe(true);
  });

  it("zooms out only as far as it must when there is no room to slide", () => {
    const nodes = [
      { x: 0, y: 300, r: 10 },
      { x: 400, y: 0, r: 10 },
      { x: 400, y: 300, r: 10 },
    ];
    const options = canvas(600, 600, { width: 200, height: 200 });
    const plain = frameNodes(nodes, { ...options, corner: null })!;
    expect(isCovered(nodes[0]!, plain, options)).toBe(true);

    const frame = frameNodes(nodes, options)!;
    // 350 pixels above the corner for the 320 units down to the lowest node.
    expect(frame.zoom).toBeCloseTo(350 / 320, 9);
    expect(frame.zoom).toBeLessThan(plain.zoom);
    expect(onScreen(nodes[0]!, frame, options).bottom).toBeCloseTo(400, 6);
    expect(nodes.every((node) => isInside(node, frame, options))).toBe(true);
  });

  it("ignores a corner that leaves no room at all", () => {
    const nodes = [
      { x: 0, y: 300, r: 10 },
      { x: 400, y: 0, r: 10 },
    ];
    const options = canvas(600, 600, { width: 600, height: 600 });
    expect(frameNodes(nodes, options)).toEqual(frameNodes(nodes, { ...options, corner: null }));
  });

  it("keeps every node in view and out from under the corner, whatever the layout", () => {
    const random = seeded(20261224);
    const between = (low: number, high: number) => low + random() * (high - low);

    for (let round = 0; round < 300; round++) {
      const nodes: Disc[] = Array.from({ length: 1 + Math.floor(random() * 60) }, () => ({
        x: between(-500, 500),
        y: between(-400, 400),
        r: between(4, 11),
      }));
      const options: FrameOptions = {
        width: between(260, 1400),
        height: between(300, 900),
        padding: between(28, 80),
        corner: { width: between(100, 180), height: between(100, 180) },
        minZoom: 0.01,
        maxZoom: 100,
      };
      const frame = frameNodes(nodes, options)!;
      const plain = frameNodes(nodes, { ...options, corner: null })!;

      expect(nodes.filter((node) => !isInside(node, frame, options))).toEqual([]);
      expect(nodes.filter((node) => isCovered(node, frame, options))).toEqual([]);
      expect(frame.zoom).toBeLessThanOrEqual(plain.zoom);
      // Never smaller than fitting the graph beside the corner or above it.
      const beside = (options.width - options.padding - options.corner!.width) / (options.width - 2 * options.padding);
      const above = (options.height - options.padding - options.corner!.height) / (options.height - 2 * options.padding);
      expect(frame.zoom).toBeGreaterThanOrEqual(plain.zoom * Math.max(beside, above) - 1e-9);
    }
  });
});

/** A small repeatable random number generator (mulberry32). */
function seeded(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

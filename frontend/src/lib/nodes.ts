// Graph node ids carry their kind: "doc:<uuid>" or "ent:<uuid>".

export type NodeKind = "document" | "entity";

export const documentNode = (id: string) => `doc:${id}`;
export const entityNode = (id: string) => `ent:${id}`;

export function parseNode(nodeId: string): { kind: NodeKind; id: string } {
  return { kind: nodeId.startsWith("doc:") ? "document" : "entity", id: nodeId.slice(4) };
}

/**
 * Entity types are shown in three colour groups, not nine colours.
 *
 * On a map any node can end up beside any other, and no palette keeps nine
 * hues apart for colour-blind readers under that condition; three can be. The
 * exact type is always given in words wherever an entity is named.
 */
export type EntityGroup = "who" | "what" | "topic";

export const ENTITY_GROUPS: Record<EntityGroup, { label: string; color: string }> = {
  who: { label: "People & organisations", color: "var(--series-1)" },
  what: { label: "Products & technology", color: "var(--series-2)" },
  topic: { label: "Topics, places & events", color: "var(--series-3)" },
};

export function groupOf(type: string | null | undefined): EntityGroup {
  switch (type) {
    case "person":
    case "organization":
      return "who";
    case "product":
    case "technology":
      return "what";
    default:
      return "topic";
  }
}

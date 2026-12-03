/*
 * Places an entity diagram in columns by relationship, left to right: a target sits one
 * column past its furthest source. The old screen pinned nodes to a 3-column percentage
 * grid and stretched the lines (`preserveAspectRatio="none"`), so a real model — which
 * has no authored coordinates — crossed itself. Heights follow the card the screen draws
 * (header plus one row per column) so a taller card does not cover the one below it.
 */

export const NODE_W = 220;

const HEADER_H = 43;
const ROW_H = 22;
const COL_GAP = 64;
const ROW_GAP = 28;
const PAD = 24;

export function nodeHeight(columnCount: number): number {
  return HEADER_H + Math.max(columnCount, 0) * ROW_H;
}

export interface EntityLayoutNode {
  key: string;
  x: number;
  y: number;
  height: number;
}

export interface EntityLayoutEdge {
  from: string;
  to: string;
  cardinality: string;
  pending: boolean;
  /** SVG path, in the same pixel space as the nodes. */
  d: string;
  labelX: number;
  labelY: number;
}

export interface EntityLayout {
  nodes: EntityLayoutNode[];
  edges: EntityLayoutEdge[];
  width: number;
  height: number;
}

interface LayoutEntity {
  key: string;
  columns: string[];
}

interface LayoutRelation {
  from: string;
  to: string;
  cardinality: string;
  pending: boolean;
}

export function layoutEntities(
  entities: LayoutEntity[],
  relationships: LayoutRelation[],
): EntityLayout {
  if (entities.length === 0) return { nodes: [], edges: [], width: 0, height: 0 };

  const keys = new Set(entities.map((entity) => entity.key));
  const edges = relationships.filter(
    (relation) => keys.has(relation.from) && keys.has(relation.to),
  );
  const inputs = new Map<string, string[]>();
  for (const edge of edges) inputs.set(edge.to, [...(inputs.get(edge.to) ?? []), edge.from]);

  // Column = longest path from a root. A cycle is cut by `seen`, so it cannot recurse forever.
  const column = new Map<string, number>();
  const columnOf = (id: string, seen: Set<string>): number => {
    const known = column.get(id);
    if (known !== undefined) return known;
    if (seen.has(id)) return 0;
    seen.add(id);
    const parents = inputs.get(id) ?? [];
    const rank = parents.length
      ? Math.max(...parents.map((parent) => columnOf(parent, seen) + 1))
      : 0;
    seen.delete(id);
    column.set(id, rank);
    return rank;
  };
  for (const entity of entities) columnOf(entity.key, new Set());

  const heightOf = new Map(
    entities.map((entity) => [entity.key, nodeHeight(entity.columns.length)]),
  );
  const order = new Map(entities.map((entity, index) => [entity.key, index]));
  const maxColumn = Math.max(...column.values());
  const y = new Map<string, number>();

  for (let rank = 0; rank <= maxColumn; rank++) {
    const wanted = entities
      .filter((entity) => column.get(entity.key) === rank)
      .map((entity) => {
        const parents = (inputs.get(entity.key) ?? []).filter((parent) => y.has(parent));
        const height = heightOf.get(entity.key) as number;
        const target = parents.length
          ? parents.reduce(
              (sum, parent) =>
                sum + (y.get(parent) as number) + (heightOf.get(parent) as number) / 2,
              0,
            ) /
              parents.length -
            height / 2
          : (order.get(entity.key) as number) * (nodeHeight(1) + ROW_GAP);
        return { key: entity.key, target };
      });
    wanted.sort(
      (a, b) => a.target - b.target || (order.get(a.key) as number) - (order.get(b.key) as number),
    );
    let floor = 0;
    for (const item of wanted) {
      const placed = Math.max(item.target, floor);
      y.set(item.key, placed);
      floor = placed + (heightOf.get(item.key) as number) + ROW_GAP;
    }
  }

  const minY = Math.min(...entities.map((entity) => y.get(entity.key) as number));
  const nodes: EntityLayoutNode[] = entities.map((entity) => ({
    key: entity.key,
    x: PAD + (column.get(entity.key) as number) * (NODE_W + COL_GAP),
    y: PAD + (y.get(entity.key) as number) - minY,
    height: heightOf.get(entity.key) as number,
  }));
  const at = new Map(nodes.map((node) => [node.key, node]));

  const placedEdges: EntityLayoutEdge[] = edges.map((edge) => {
    const source = at.get(edge.from) as EntityLayoutNode;
    const target = at.get(edge.to) as EntityLayoutNode;
    const y1 = source.y + source.height / 2;
    const y2 = target.y + target.height / 2;
    let d: string;
    let labelX: number;
    let labelY: number;
    if (source.x === target.x) {
      const rail = source.x + NODE_W + 20;
      const fromY = target.y > source.y ? source.y + source.height : source.y;
      const toY = target.y > source.y ? target.y : target.y + target.height;
      d = `M ${source.x + NODE_W} ${fromY} H ${rail} V ${toY} H ${target.x + NODE_W}`;
      labelX = rail;
      labelY = (fromY + toY) / 2;
    } else if (source.x < target.x) {
      const bend = target.x - COL_GAP / 2;
      d =
        y1 === y2
          ? `M ${source.x + NODE_W} ${y1} H ${target.x}`
          : `M ${source.x + NODE_W} ${y1} H ${bend} V ${y2} H ${target.x}`;
      labelX = y1 === y2 ? (source.x + NODE_W + target.x) / 2 : bend;
      labelY = (y1 + y2) / 2;
    } else {
      const bend = source.x + NODE_W + COL_GAP / 2;
      d = `M ${source.x + NODE_W} ${y1} H ${bend} V ${y2} H ${target.x + NODE_W}`;
      labelX = bend;
      labelY = (y1 + y2) / 2;
    }
    return {
      from: edge.from,
      to: edge.to,
      cardinality: edge.cardinality,
      pending: edge.pending,
      d,
      labelX,
      labelY,
    };
  });

  return {
    nodes,
    edges: placedEdges,
    width: Math.max(...nodes.map((node) => node.x + NODE_W)) + PAD,
    height: Math.max(...nodes.map((node) => node.y + node.height)) + PAD,
  };
}

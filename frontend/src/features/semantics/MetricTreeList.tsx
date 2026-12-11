import type { ReactNode } from 'react';
import type { MetricIdentity } from '../../lib/v1/metrics';
import type { CatalogMetric } from '../../lib/v1/metricCatalog';

/*
 * The catalog "Theo cây" (AN-07, after Elton's input and output metrics): each outcome metric —
 * one whose own formula adds or divides other metrics — above the metrics it is made of, the
 * rest after. Only a metric's own formula makes a branch: a product is a ratio read the other
 * way (revenue = orders × order value because order value = revenue / orders), and following
 * both would loop.
 */
export interface TreeNode {
  metric: CatalogMetric;
  /** "+" or "/": how the children make this metric; empty for a leaf. */
  sign: string;
  children: TreeNode[];
}

export function outcomes(
  metrics: CatalogMetric[],
  identities: MetricIdentity[],
): { roots: TreeNode[]; rest: CatalogMetric[] } {
  const byCode = new Map(metrics.map((m) => [m.code, m]));
  const own = new Map(
    identities.filter((i) => i.kind !== 'product').map((i) => [i.metric.code, i] as const),
  );
  const inSum = new Set(
    identities.filter((i) => i.kind === 'sum').flatMap((i) => i.parts.map((p) => p.code)),
  );
  const placed = new Set<string>();
  const node = (code: string, path: Set<string>): TreeNode | null => {
    const metric = byCode.get(code);
    if (!metric) return null;
    placed.add(code);
    const identity = own.get(code);
    if (!identity || path.has(code)) return { metric, sign: '', children: [] };
    const next = new Set(path).add(code);
    return {
      metric,
      sign: identity.kind === 'sum' ? '+' : '/',
      children: identity.parts
        .map((p) => node(p.code, next))
        .filter((n): n is TreeNode => n !== null),
    };
  };
  // An outcome is a metric with its own formula over others that is not itself a part of a sum:
  // revenue is a root, Internet revenue sits under it.
  const roots = metrics
    .filter((m) => own.has(m.code) && !inSum.has(m.code))
    .map((m) => node(m.code, new Set()))
    .filter((n): n is TreeNode => n !== null);
  return { roots, rest: metrics.filter((m) => !placed.has(m.code)) };
}

export function MetricTreeList({
  metrics,
  identities,
  render,
}: {
  metrics: CatalogMetric[];
  identities: MetricIdentity[];
  /** The catalog's own card for a metric, so a node selects as a list row does. */
  render: (metric: CatalogMetric) => ReactNode;
}) {
  const { roots, rest } = outcomes(metrics, identities);
  return (
    <div className="flex flex-col gap-da-md">
      {roots.length > 0 && (
        <ul aria-label="Cây chỉ số" className="flex flex-col">
          {roots.map((n) => (
            <Branch key={n.metric.id} node={n} render={render} />
          ))}
        </ul>
      )}
      {rest.length > 0 && (
        <div className="flex flex-col gap-da-xs">
          <p className="m-0 px-da-sm text-muted-foreground da-caption">Chỉ số khác</p>
          <ul aria-label="Chỉ số khác" className="flex flex-col">
            {rest.map((m) => render(m))}
          </ul>
        </div>
      )}
    </div>
  );
}

function Branch({ node, render }: { node: TreeNode; render: (m: CatalogMetric) => ReactNode }) {
  return (
    <>
      {render(node.metric)}
      {node.children.length > 0 && (
        <li className="list-none">
          <ul
            aria-label={`Thành phần của ${node.metric.name}`}
            className="ml-da-lg flex flex-col border-l border-border pl-da-sm"
          >
            <li className="list-none px-da-sm text-muted-foreground da-caption">
              {node.sign === '+' ? 'Cộng từ' : 'Chia từ'}
            </li>
            {node.children.map((child) => (
              <Branch key={`${node.metric.id}-${child.metric.id}`} node={child} render={render} />
            ))}
          </ul>
        </li>
      )}
    </>
  );
}

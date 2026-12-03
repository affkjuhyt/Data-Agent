import { describe, expect, it } from 'vitest';
import { layoutEntities } from './entityLayout';

const node = (key: string, columns: string[] = ['id']) => ({ key, columns });
const rel = (from: string, to: string, cardinality = '1 — n', pending = false) => ({
  from,
  to,
  cardinality,
  pending,
});

describe('layoutEntities', () => {
  it('places a chain in columns from source to target', () => {
    const layout = layoutEntities(
      [node('customer'), node('account'), node('payment')],
      [rel('customer', 'account'), rel('account', 'payment')],
    );
    const at = Object.fromEntries(layout.nodes.map((n) => [n.key, n]));
    expect(at.customer.x).toBeLessThan(at.account.x);
    expect(at.account.x).toBeLessThan(at.payment.x);
    expect(layout.edges).toHaveLength(2);
  });

  it('stacks every source of one entity in a single column without overlap', () => {
    const layout = layoutEntities(
      [
        node('customer', ['customer_id', 'segment', 'region']),
        node('product', ['product_id']),
        node('loan', ['loan_id', 'balance']),
      ],
      [rel('customer', 'loan'), rel('product', 'loan')],
    );
    const at = Object.fromEntries(layout.nodes.map((n) => [n.key, n]));
    expect(at.customer.x).toBe(at.product.x);
    expect(at.loan.x).toBeGreaterThan(at.customer.x);
    expect(at.customer.height).toBeGreaterThan(at.product.height);
    const [top, bottom] = [at.customer, at.product].sort((a, b) => a.y - b.y);
    expect(top.y + top.height).toBeLessThanOrEqual(bottom.y);
  });

  it('drops an edge whose other end is not an entity', () => {
    const layout = layoutEntities([node('customer')], [rel('customer', 'loan')]);
    expect(layout.edges).toEqual([]);
    expect(layout.nodes.map((n) => n.key)).toEqual(['customer']);
  });

  it('keeps a pending relationship on its edge', () => {
    const layout = layoutEntities(
      [node('collateral'), node('loan')],
      [rel('collateral', 'loan', 'n — 1', true)],
    );
    expect(layout.edges[0]).toMatchObject({ pending: true, cardinality: 'n — 1' });
    expect(layout.edges[0].d).toMatch(/^M /);
  });
});

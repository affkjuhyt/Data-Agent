/** The catalog "Theo cây" (AN-07): outcomes above the metrics they are made of, no loops. */
import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { MetricIdentity } from '../../lib/v1/metrics';
import type { CatalogMetric } from '../../lib/v1/metricCatalog';
import { MetricTreeList, outcomes } from './MetricTreeList';

const metric = (code: string, name: string): CatalogMetric => ({
  id: `id-${code}`,
  code,
  version: 1,
  name,
  status: 'certified',
  owner_name: '',
  usage_text: '',
});
const node = (m: CatalogMetric) => ({ metric_id: m.id, code: m.code, name: m.name });
const total = metric('DOANH_THU', 'Doanh thu');
const online = metric('DT_INTERNET', 'Doanh thu Internet');
const resale = metric('DT_DAI_LY', 'Doanh thu đại lý');
const orders = metric('SO_DON', 'Số đơn');
const aov = metric('GIA_TRI_DON', 'Giá trị đơn');
const stock = metric('TON_KHO', 'Tồn kho');
const metrics = [total, online, resale, orders, aov, stock];
const identities: MetricIdentity[] = [
  { kind: 'sum', text: '', metric: node(total), parts: [node(online), node(resale)] },
  { kind: 'ratio', text: '', metric: node(aov), parts: [node(online), node(orders)] },
  // The same ratio read the other way: not a branch, or online → aov → online would loop.
  { kind: 'product', text: '', metric: node(online), parts: [node(orders), node(aov)] },
];

describe('outcomes', () => {
  it('puts outcomes above their parts and keeps the rest after', () => {
    const { roots, rest } = outcomes(metrics, identities);
    expect(roots.map((r) => [r.metric.code, r.sign, r.children.map((c) => c.metric.code)])).toEqual(
      [
        ['DOANH_THU', '+', ['DT_INTERNET', 'DT_DAI_LY']],
        ['GIA_TRI_DON', '/', ['DT_INTERNET', 'SO_DON']],
      ],
    );
    // Internet revenue has a product identity of its own but is a part of a sum: not a root.
    expect(roots[0].children[0].children).toEqual([]);
    expect(rest.map((m) => m.code)).toEqual(['TON_KHO']);
  });
});

describe('MetricTreeList', () => {
  it('lists each outcome with its parts under it', () => {
    render(
      <MetricTreeList
        metrics={metrics}
        identities={identities}
        render={(m) => <li key={m.id}>{m.name}</li>}
      />,
    );
    const parts = screen.getByRole('list', { name: 'Thành phần của Doanh thu' });
    expect(within(parts).getByText('Cộng từ')).toBeInTheDocument();
    expect(within(parts).getByText('Doanh thu đại lý')).toBeInTheDocument();
    expect(
      within(screen.getByRole('list', { name: 'Chỉ số khác' })).getByText('Tồn kho'),
    ).toBeInTheDocument();
  });
});

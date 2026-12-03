/** "Cây chỉ số" (AN-07): what a metric is made of and part of, each other metric one click away. */
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { MetricIdentity } from '../../lib/v1/metrics';
import { MetricTree } from './MetricTree';

const node = (code: string, name: string) => ({ metric_id: `id-${code}`, code, name });
const revenue = node('DOANH_THU_INTERNET', 'Doanh thu Internet');
const orders = node('SO_DON', 'Số đơn Internet');
const orderValue = node('GIA_TRI_DON', 'Giá trị đơn bình quân');
const total = node('DOANH_THU', 'Doanh thu');
const channel = node('DOANH_THU_DAI_LY', 'Doanh thu đại lý');

const madeOf: MetricIdentity[] = [
  {
    kind: 'product',
    text: 'Doanh thu Internet = Số đơn Internet × Giá trị đơn bình quân',
    metric: revenue,
    parts: [orders, orderValue],
  },
];
const partOf: MetricIdentity[] = [
  {
    kind: 'sum',
    text: 'Doanh thu = Doanh thu Internet + Doanh thu đại lý',
    metric: total,
    parts: [revenue, channel],
  },
];

describe('MetricTree', () => {
  it('says what the metric is made of and part of, and opens the other metrics', () => {
    const onOpen = vi.fn();
    render(<MetricTree madeOf={madeOf} partOf={partOf} onOpen={onOpen} />);
    const tree = screen.getByRole('region', { name: 'Cây chỉ số' });
    expect(tree).toHaveTextContent('Được tạo thành từ');
    expect(tree).toHaveTextContent('Doanh thu Internet = Số đơn Internet × Giá trị đơn bình quân');
    expect(tree).toHaveTextContent('Là thành phần của');
    fireEvent.click(screen.getByRole('button', { name: 'Giá trị đơn bình quân' }));
    expect(onOpen).toHaveBeenCalledWith('id-GIA_TRI_DON');
    // On the "part of" side the link is the larger metric, not this one again.
    fireEvent.click(screen.getByRole('button', { name: 'Doanh thu' }));
    expect(onOpen).toHaveBeenLastCalledWith('id-DOANH_THU');
    expect(screen.queryByRole('button', { name: 'Doanh thu Internet' })).toBeNull();
  });

  it('is not shown for a metric no definition links to another', () => {
    const { container } = render(<MetricTree madeOf={[]} partOf={[]} onOpen={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });
});

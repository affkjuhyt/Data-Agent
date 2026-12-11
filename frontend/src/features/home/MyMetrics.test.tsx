/** "Chỉ số của bạn": a card opens its definition, asks its number, and asks why it moved. */
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { MyMetric } from '../../lib/v1/home';
import { MyMetrics } from './MyMetrics';

const metric: MyMetric = {
  metric_id: 'm-rev',
  label: 'Doanh thu',
  short_label: 'Doanh thu',
  value: '120 USD',
  certified: true,
  delta: { text: '20% so với tháng 2013-11', direction: 'up', good: true },
  note: 'Tháng 2013-12',
  series: [100, 120],
  why: 'Vì sao Doanh thu tháng 12/2013 tăng so với tháng 11/2013?',
};

describe('MyMetrics', () => {
  it('opens the definition, and asks why a metric moved only for one that moved', () => {
    const onOpen = vi.fn();
    const onAsk = vi.fn();
    render(
      <MyMetrics
        metrics={[metric, { ...metric, metric_id: 'm-flat', label: 'Số đơn', why: null }]}
        onOpen={onOpen}
        onAsk={onAsk}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Xem định nghĩa Doanh thu' }));
    expect(onOpen).toHaveBeenCalledWith('m-rev');
    const why = screen.getAllByRole('button', { name: 'Vì sao thay đổi?' });
    expect(why).toHaveLength(1);
    fireEvent.click(why[0]);
    expect(onAsk).toHaveBeenCalledWith(metric.why);
  });
});

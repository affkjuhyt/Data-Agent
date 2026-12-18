/** The phone's home (AN-07): a question in one line, and a metric card that asks what moved it. */
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { MyHome } from '../../lib/v1/home';
import { MobileHome } from './MobileHome';

const home = {
  metrics: [
    {
      metric_id: 'm1',
      label: 'Doanh thu Internet',
      short_label: 'Doanh thu',
      value: '1,84 tỷ',
      delta: { direction: 'down', text: '−8% so với tháng trước', good: false, warning: true },
    },
  ],
  briefing: null,
  data_note: '',
} as unknown as MyHome;

describe('MobileHome', () => {
  it('asks from the question bar and from a metric card', () => {
    const onAsk = vi.fn();
    render(
      <MobileHome
        name="Yến"
        home={home}
        inbox={[]}
        runs={[]}
        onOpenInbox={() => {}}
        onRuns={() => {}}
        onAsk={onAsk}
        suggestions={['Doanh thu tuần này?', 'Top 5 sản phẩm?', 'Tồn kho?']}
      />,
    );
    const field = screen.getByLabelText('Câu hỏi');
    expect(field).toHaveAttribute('placeholder', 'Doanh thu kỳ gần nhất là bao nhiêu?');
    fireEvent.change(field, { target: { value: 'Đơn hàng hôm qua?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Hỏi' }));
    expect(onAsk).toHaveBeenLastCalledWith('Đơn hàng hôm qua?');
    // Two of the viewer's recent questions fit a phone. A chip asks its text and does not
    // replace what was typed.
    expect(screen.queryByRole('button', { name: 'Tồn kho?' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Doanh thu tuần này?' }));
    expect(onAsk).toHaveBeenLastCalledWith('Doanh thu tuần này?');
    expect(field).toHaveValue('Đơn hàng hôm qua?');
    fireEvent.click(screen.getByRole('button', { name: 'Hỏi vì sao Doanh thu thay đổi' }));
    expect(onAsk).toHaveBeenLastCalledWith('Doanh thu Internet kỳ này thay đổi thế nào, vì sao?');
  });

  it('asks about the months the card shows when it knows them', () => {
    const onAsk = vi.fn();
    const why = 'Vì sao Doanh thu Internet tháng 12/2013 tăng so với tháng 11/2013?';
    render(
      <MobileHome
        name="Yến"
        home={{ ...home, metrics: [{ ...home.metrics[0], why }] }}
        inbox={[]}
        runs={[]}
        onOpenInbox={() => {}}
        onRuns={() => {}}
        onAsk={onAsk}
        suggestions={[]}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Hỏi vì sao Doanh thu thay đổi' }));
    expect(onAsk).toHaveBeenLastCalledWith(why);
  });
});

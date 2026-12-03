import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Waterfall } from './Waterfall';

const start = { label: 'Đầu kỳ', value: 1.62, value_text: '1,62' };
const down = { label: 'Giá', value: -0.22, value_text: '−0,22' };
const up = { label: 'Lãi', value: 0.1, value_text: '+0,10' };
const end = { label: 'Cuối kỳ', value: 1.5, value_text: '1,50' };

describe('Waterfall', () => {
  it('draws totals, rises and falls with the chart tokens', () => {
    const { container } = render(<Waterfall start={start} steps={[down, up]} end={end} />);
    const figure = screen.getByRole('figure', {
      name: 'Thác đóng góp từ Đầu kỳ 1,62 đến Cuối kỳ 1,50',
    });
    expect(figure.querySelector('.recharts-wrapper')).not.toBeNull();
    const fills = [...container.querySelectorAll('.recharts-bar-rectangle path')]
      .map((node) => node.getAttribute('fill'))
      .filter((fill) => fill && fill !== 'transparent' && fill !== 'none');
    expect(fills).toEqual(['var(--chart-6)', 'var(--chart-2)', 'var(--chart-3)', 'var(--chart-6)']);
    expect(screen.getByText('1,62')).toBeInTheDocument();
    expect(screen.getByText('Giá')).toBeInTheDocument();
  });
});

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Overlay } from './ExternalFactorsView';

describe('Overlay', () => {
  it('draws both indexed series on one Recharts scale', () => {
    const { container } = render(
      <Overlay
        overlay={{
          title: 'Lãi suất và nợ xấu',
          factor_label: 'Lãi suất',
          metric_label: 'Nợ xấu',
          factor: [0.2, 0.8],
          metric: [0.4, 0.6],
          note: 'Đi cùng nhau.',
        }}
      />,
    );
    const figure = screen.getByRole('figure', {
      name: 'Lãi suất và Nợ xấu, chỉ số hoá cùng thang',
    });
    expect(figure.querySelector('.recharts-wrapper')).not.toBeNull();
    const strokes = [...container.querySelectorAll('.recharts-line-curve')].map((node) =>
      node.getAttribute('stroke'),
    );
    expect(strokes).toEqual(['var(--chart-2)', 'var(--chart-3)']);
    expect(screen.getByText('Lãi suất')).toBeInTheDocument();
    expect(screen.getByText('Đi cùng nhau.')).toBeInTheDocument();
  });
});

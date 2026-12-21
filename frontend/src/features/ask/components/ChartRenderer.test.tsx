import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ChartRenderer, yAxisOf } from './ChartRenderer';

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
    width: 400,
    height: 220,
    top: 0,
    left: 0,
    bottom: 220,
    right: 400,
    x: 0,
    y: 0,
    toJSON: () => ({}),
  });
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
});

const spec = {
  chart_type: 'bar' as const,
  title: 'Doanh thu',
  x_key: 'Năm',
  y_keys: ['Doanh thu'],
  data: [
    { Năm: '2013', 'Doanh thu': 100 },
    { Năm: '2014', 'Doanh thu': 120 },
  ],
};

describe('ChartRenderer', () => {
  it('keeps the plot in the tab order and shows the token focus ring', () => {
    render(<ChartRenderer spec={spec} />);
    const plot = screen.getByRole('application');
    expect(plot).toHaveAttribute('tabindex', '0');
    const frame = plot.closest('div.h-\\[220px\\]');
    expect(frame?.className).toContain('[&_:focus-visible]:shadow-[var(--focus-ring)]');
    expect(frame?.className).not.toContain('[&_*:focus]:outline-none');
  });

  it('DA-01: puts a second unit on its own axis on the right, and only then', () => {
    const composed = {
      chart_type: 'composed' as const,
      title: '',
      x_key: 'Tháng',
      y_keys: ['Doanh thu', 'Biên lợi nhuận'],
      data: [{ Tháng: '2013-01', 'Doanh thu': 900, 'Biên lợi nhuận': 4 }],
    };
    const dual = {
      ...composed,
      series: [
        { key: 'Doanh thu', type: 'bar' as const },
        { key: 'Biên lợi nhuận', type: 'line' as const, axis: 'right' as const },
      ],
    };
    expect(yAxisOf(dual, 'Doanh thu')).toBe('left');
    expect(yAxisOf(dual, 'Biên lợi nhuận')).toBe('right');
    const one = { ...composed, series: dual.series.map(({ key, type }) => ({ key, type })) };
    expect(yAxisOf(one, 'Biên lợi nhuận')).toBeUndefined();
    expect(yAxisOf({ ...dual, chart_type: 'bar' }, 'Biên lợi nhuận')).toBeUndefined();
    render(<ChartRenderer spec={dual} />);
    expect(screen.getByRole('application')).toBeInTheDocument();
  });

  it("a document's chart is drawn finished, so a print taken at once has every bar and line", () => {
    const bars = render(<ChartRenderer spec={spec} width={640} />);
    expect(bars.container.querySelectorAll('.recharts-bar-rectangle path')).toHaveLength(2);
    bars.unmount();
    const line = render(<ChartRenderer spec={{ ...spec, chart_type: 'line' }} width={640} />);
    // Drawing in, a line is dashed from nothing to its length.
    expect(line.container.querySelector('.recharts-line-curve')).not.toHaveAttribute(
      'stroke-dasharray',
    );
  });
});

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ExternalFactorsView, Overlay } from './ExternalFactorsView';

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

describe('ExternalFactorsView', () => {
  const form = {
    skill_id: 'sk',
    name: 'Tìm yếu tố bên ngoài',
    version: 1,
    kind: 'external_factors',
    params: [],
  };
  const run = (external: Record<string, unknown>) =>
    ({
      id: 'run',
      skill_id: 'sk',
      version: 1,
      kind: 'external_factors',
      params: {},
      ran_at: '2026-10-01T00:00:00Z',
      decomposition: null,
      outcome: null,
      external: {
        title: 'Yếu tố bên ngoài của Tỷ lệ nợ xấu',
        scope_text: 'So 2 chuỗi',
        factors: [],
        method_note: 'Pearson, BH',
        ...external,
      },
    }) as never;

  it('AC-03-02-04 labels old data, AC-03-02-03 names a series left out and why, AC-03-02-02 says nothing was found', () => {
    render(
      <ExternalFactorsView
        form={form as never}
        run={run({
          stale: true,
          excluded: [{ name: 'CPI lương thực', reason: 'Thiếu dữ liệu 9/36 kỳ (25%), quá 20%.' }],
          summary:
            'Không tìm thấy yếu tố bên ngoài giải thích được biến động này. Thử phân rã Tỷ lệ nợ xấu theo các chiều nội bộ.',
        })}
        loading={false}
        metric={undefined}
        busy={false}
        onChangeMetric={() => {}}
        addButton={null}
      />,
    );
    expect(screen.getByText(/Dữ liệu cũ/)).toBeInTheDocument();
    expect(screen.getByText(/Bỏ qua CPI lương thực: Thiếu dữ liệu 9\/36 kỳ/)).toBeInTheDocument();
    expect(screen.getByText(/Thử phân rã Tỷ lệ nợ xấu theo các chiều nội bộ/)).toBeInTheDocument();
  });
});

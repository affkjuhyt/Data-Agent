import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { type Readiness, scoreReadiness } from '../../lib/v1/readiness';
import { ReadinessCard } from './ReadinessCard';

const thin: Readiness = {
  tables: { enabled: 10, described: 4 },
  metrics: { certified: 2, draft: 3 },
  notes: 0,
  examples: { verified: 10, waiting: 0 },
  dictionaryWaiting: 6,
};

describe('Độ sẵn sàng cho AI (AN-07)', () => {
  it('scores each part against its bar and says what to do next', () => {
    const { items, overall } = scoreReadiness(thin);
    const by = Object.fromEntries(items.map((i) => [i.key, i]));
    expect(by.tables.score).toBeCloseTo(0.4);
    expect(by.tables.next).toBe('Duyệt 6 bản mô tả AI đã soạn trong mục Chờ bạn.');
    expect(by.metrics.next).toMatch(/Chứng nhận các chỉ số nháp/);
    expect(by.notes.score).toBe(0);
    expect(by.examples.next).toBeNull();
    expect(overall).toBeCloseTo((0.4 + 0.4 + 0 + 1) / 4);
  });

  it('opens where the next step is done', () => {
    const onOpen = vi.fn();
    render(<ReadinessCard readiness={thin} onOpen={onOpen} />);
    expect(screen.getByRole('heading', { name: 'Độ sẵn sàng của dữ liệu' })).toBeInTheDocument();
    expect(screen.getByText('45%')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Ghi mục tiêu, mùa vụ/ }));
    expect(onOpen).toHaveBeenCalledWith('notes');
    expect(screen.getByRole('meter', { name: 'Câu hỏi mẫu đã duyệt' })).toHaveAttribute(
      'aria-valuenow',
      '100',
    );
  });
});

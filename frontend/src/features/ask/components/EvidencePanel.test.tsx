import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import type { AskMessage } from '../types';

const getAnswerLineage = vi.fn();
vi.mock('../../../lib/v1/questions', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/v1/questions')>()),
  getAnswerLineage: (id: string) => getAnswerLineage(id),
}));

const { EvidencePanel } = await import('./EvidencePanel');

const figure = (newer: number | null, metricId = 'm-1') => ({
  figure_key: 'F1',
  figure: { key: 'F1', value: '10' },
  metric_version: {
    id: 'v-1',
    metric_id: metricId,
    version: 1,
    display_name: 'Doanh thu',
    status: 'superseded',
    certified_by: null,
    certified_at: null,
  },
  query_run: null,
  compute_run_id: null,
  receipt_figure: null,
  newer_version: newer,
});

const message: AskMessage = {
  id: 'b-1',
  answerId: 'a-1',
  role: 'assistant',
  content: 'Doanh thu là 10.',
  timestamp: '2026-12-10T08:00:00Z',
  status: 'done',
};

describe('EvidencePanel', () => {
  afterEach(() => getAnswerLineage.mockReset());

  it('AC-01-02-05 says a metric was certified anew since the answer', async () => {
    getAnswerLineage.mockResolvedValue({
      answer_id: 'a-1',
      lineage_hash: null,
      plan: null,
      figures: [figure(2), { ...figure(2), figure_key: 'F2' }],
    });
    render(<EvidencePanel message={message} />);
    expect(await screen.findByText('Đã có định nghĩa mới: Doanh thu v2')).toBeTruthy();
    expect(getAnswerLineage).toHaveBeenCalledWith('a-1');
    // One line per metric, however many of its figures the answer holds.
    expect(screen.getAllByText(/Đã có định nghĩa mới/)).toHaveLength(1);
  });

  it('says nothing when the definitions are the ones in force', async () => {
    getAnswerLineage.mockResolvedValue({
      answer_id: 'a-1',
      lineage_hash: null,
      plan: null,
      figures: [figure(null)],
    });
    render(<EvidencePanel message={message} />);
    await waitFor(() => expect(getAnswerLineage).toHaveBeenCalled());
    expect(screen.queryByText(/Đã có định nghĩa mới/)).toBeNull();
  });

  it('does not read the lineage while the answer is still streaming', () => {
    render(<EvidencePanel message={{ ...message, status: 'streaming' }} />);
    expect(getAnswerLineage).not.toHaveBeenCalled();
  });
});

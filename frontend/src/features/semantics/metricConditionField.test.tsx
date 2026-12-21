/** DF-28 pha 2B: the metric create dialog offers a business-condition picker (Đ2). */
import { render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { CreateMetricDialog } from './CreateMetricDialog';

const server = setupServer(
  http.get('*/v1/datasets', () => HttpResponse.json({ items: [], next_page_token: '' })),
  http.get('*/v1/business-conditions', () =>
    HttpResponse.json({
      items: [
        {
          id: 'bc1',
          data_space_id: 'ds',
          code: 'KICH_BAN_THUC_TE',
          display_name: 'Kịch bản: Thực tế',
          description: null,
          current_version: 1,
          status: 'active',
          created_at: '2026-12-01T00:00:00Z',
          updated_at: '2026-12-01T00:00:00Z',
        },
      ],
      next_page_token: '',
    }),
  ),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

describe('CreateMetricDialog business-condition picker', () => {
  it('shows the Hạn định nghiệp vụ field when open', async () => {
    render(<CreateMetricDialog open onClose={() => {}} onCreated={() => {}} />);
    // MultiSelect renders a hidden a11y span with the same label as the Field, so the label
    // text is not unique; the placeholder is, and proves the picker mounted.
    expect(await screen.findByText('Không áp hạn định nào')).toBeInTheDocument();
    expect(screen.getAllByText('Hạn định nghiệp vụ').length).toBeGreaterThan(0);
  });
});

/**
 * DF-28 pha 2B: the business-condition manage page against the v1 mock — lists, creates via the
 * tree dialog, and shows the 409 when a condition in use is retired.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import BusinessConditionsPage from './BusinessConditionsPage';

const LIST = {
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
};

const DETAIL = {
  ...LIST.items[0],
  versions: [
    {
      id: 'v1',
      business_condition_id: 'bc1',
      version: 1,
      display_name: 'v1',
      tree: { op: 'leaf', leaf: { dimension: 'kich_ban', op: '=', values: ['Actual'] } },
      status: 'certified',
      certified_by: 'u',
      certified_at: '2026-12-01T00:00:00Z',
      valid_from: '2026-12-01T00:00:00Z',
      valid_to: null,
      proposal_id: null,
      created_at: '2026-12-01T00:00:00Z',
    },
  ],
  used_by_metric_ids: ['m1'],
};

const created = vi.fn();
const server = setupServer(
  http.get('*/v1/business-conditions', () => HttpResponse.json(LIST)),
  http.get('*/v1/business-conditions/:id', () => HttpResponse.json(DETAIL)),
  http.post('*/v1/business-conditions', async ({ request }) => {
    created(await request.json());
    return HttpResponse.json(DETAIL);
  }),
  http.delete('*/v1/business-conditions/:id', () =>
    HttpResponse.json(
      { code: 'conflict', detail: 'The condition is used by 1 metric(s); change them first.' },
      { status: 409 },
    ),
  ),
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  created.mockReset();
  server.resetHandlers();
});
afterAll(() => server.close());

const page = () =>
  render(
    <ToastProvider>
      <BusinessConditionsPage />
    </ToastProvider>,
  );

describe('BusinessConditionsPage', () => {
  it('lists conditions and shows how many metrics use the selected one', async () => {
    page();
    expect(await screen.findByText('Hạn định nghiệp vụ · 1')).toBeInTheDocument();
    expect((await screen.findAllByText('Kịch bản: Thực tế')).length).toBeGreaterThan(0);
    expect(await screen.findByText('1 chỉ số')).toBeInTheDocument();
  });

  it('creates a condition through the tree dialog', async () => {
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm hạn định' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Mã'), {
      target: { value: 'CHI_BAN_LE' },
    });
    fireEvent.change(within(dialog).getByLabelText('Tên'), { target: { value: 'Chỉ bán lẻ' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(created).toHaveBeenCalled());
    expect(created.mock.calls[0][0]).toMatchObject({
      code: 'CHI_BAN_LE',
      display_name: 'Chỉ bán lẻ',
    });
  });

  it('shows the 409 when retiring a condition in use', async () => {
    page();
    fireEvent.click(await screen.findByRole('button', { name: 'Ngừng dùng' }));
    expect(await screen.findByText(/Không ngừng được/)).toBeInTheDocument();
  });
});

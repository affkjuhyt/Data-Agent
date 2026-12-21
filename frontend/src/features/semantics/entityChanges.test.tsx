/**
 * UI-30: a steward creates, edits and retires entities on the model, each change waiting for
 * review, against the v1 mock (mocks/semanticLayer.ts).
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import type { EntityViewWire } from '../../lib/v1/semanticLayer';
import { createHandlers } from '../../mocks/handlers';
import EntityModelPage from './EntityModelPage';

const held = vi.hoisted(() => ({ capabilities: new Set<string>(), routeId: '' }));
vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({ navigate: vi.fn(), openRequest: vi.fn(), routeId: held.routeId }),
}));
vi.mock('../../components/shell/useCapabilities', () => ({
  useCapabilities: () => held.capabilities,
}));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  held.capabilities = new Set(['steward']);
  held.routeId = '';
  server.resetHandlers(...createHandlers());
});
afterAll(() => server.close());

const wrap = () =>
  render(
    <ToastProvider>
      <EntityModelPage />
    </ToastProvider>,
  );

const entity = (over: Partial<EntityViewWire>): EntityViewWire => ({
  id: `entity-${over.key}`,
  key: 'x',
  name: 'X',
  description: null,
  key_columns: ['id'],
  status: 'active',
  data_space_id: 'ds',
  primary_dataset: { id: `dataset-${over.key}`, name: `core.${over.key}` },
  relationships: [],
  pending_change: null,
  check_result: null,
  created_at: '2026-12-21T00:00:00Z',
  updated_at: '2026-12-21T00:00:00Z',
  ...over,
});

/** The model is exactly these entities, each read back as its own detail. */
function onlyEntities(...rows: EntityViewWire[]) {
  server.use(
    http.get('*/v1/entities', () => HttpResponse.json({ items: rows, next_page_token: '' })),
    http.get('*/v1/entities/:key', ({ params }) => {
      const row = rows.find((r) => r.key === params.key);
      return row
        ? HttpResponse.json({ ...row, dimensions: [], measures: [], metrics: [] })
        : undefined;
    }),
  );
}

describe('entity changes', () => {
  it('only a steward is offered "Tạo thực thể"', async () => {
    held.capabilities = new Set();
    const { unmount } = wrap();
    await screen.findByRole('heading', { level: 2, name: 'Khoản vay' });
    expect(screen.queryByRole('button', { name: 'Tạo thực thể' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Sửa' })).toBeNull();
    unmount();
    held.capabilities = new Set(['steward']);
    wrap();
    expect(await screen.findByRole('button', { name: 'Tạo thực thể' })).toBeInTheDocument();
  });

  it('creates a draft with the picked table and key columns', async () => {
    let sent: unknown;
    server.use(
      http.post('*/v1/entities', async ({ request }) => {
        sent = await request.clone().json();
      }),
      http.get('*/v1/datasets/dataset-0', () =>
        HttpResponse.json({
          id: 'dataset-0',
          columns: ['account_id', 'branch_id', 'opened_on'].map((name) => ({ name })),
        }),
      ),
    );
    wrap();
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo thực thể' }));
    const dialog = await screen.findByRole('dialog', { name: 'Tạo thực thể' });
    fireEvent.change(within(dialog).getByLabelText(/^Mã/), { target: { value: 'account' } });
    fireEvent.change(within(dialog).getByLabelText('Tên'), { target: { value: 'Tài khoản' } });
    fireEvent.change(within(dialog).getByLabelText('Mô tả'), {
      target: { value: 'Một tài khoản tiền gửi.' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi chờ duyệt' }));
    expect(await within(dialog).findByText('Chọn bảng.')).toBeInTheDocument();
    fireEvent.click(await within(dialog).findByRole('button', { name: 'Bảng' }));
    fireEvent.click(await screen.findByRole('option', { name: 'mart.dataset_0' }));
    fireEvent.click(await within(dialog).findByRole('checkbox', { name: 'account_id' }));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'opened_on' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi chờ duyệt' }));

    const node = await screen.findByRole('button', { name: /^Tài khoản/ });
    expect(sent).toEqual({
      code: 'account',
      name: 'Tài khoản',
      description: 'Một tài khoản tiền gửi.',
      primary_dataset_id: 'dataset-0',
      key_columns: ['account_id', 'opened_on'],
    });
    expect(node).toHaveClass('border-dashed');
    expect(within(node).getByText('nháp · chờ duyệt')).toBeInTheDocument();
    expect(await screen.findByRole('heading', { level: 2, name: 'Tài khoản' })).toBeInTheDocument();
  });

  it('an edit that changes nothing but trailing spaces of the description is no change', async () => {
    onlyEntities(entity({ key: 'account', name: 'Tài khoản', description: 'Tiền gửi. ' }));
    wrap();
    await screen.findByRole('heading', { level: 2, name: 'Tài khoản' });
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa' }));
    const dialog = await screen.findByRole('dialog', { name: 'Sửa thực thể Tài khoản' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi chờ duyệt' }));
    expect(await within(dialog).findByText('Chưa có gì thay đổi.')).toBeInTheDocument();
  });

  it("an active entity's failed check says why until a later change is accepted", async () => {
    const failed = { passed: false, reason: 'Khoá lặp ở 3 dòng.' };
    onlyEntities(
      entity({
        key: 'account',
        name: 'Tài khoản',
        check_result: { ...failed, checked_at: '2026-12-21T01:00:00Z' },
      }),
      entity({
        key: 'branch',
        name: 'Quầy',
        check_result: { ...failed, checked_at: '2026-12-20T01:00:00Z' },
      }),
    );
    wrap();
    expect(
      await screen.findByText('Thay đổi gần nhất không được gửi duyệt: Khoá lặp ở 3 dòng.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Gửi duyệt lại' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: /^Quầy/ }));
    await screen.findByRole('heading', { level: 2, name: 'Quầy' });
    expect(screen.queryByText(/không được gửi duyệt/)).toBeNull();
  });

  it('a draft is retired at once', async () => {
    let asked = '';
    onlyEntities(entity({ key: 'account', name: 'Tài khoản', status: 'draft' }));
    server.use(
      http.post('*/v1/entities/:action', ({ params }) => {
        asked = String(params.action);
        return HttpResponse.json(entity({ key: 'account', status: 'retired' }));
      }),
    );
    wrap();
    await screen.findByRole('heading', { level: 2, name: 'Tài khoản' });
    fireEvent.click(await screen.findByRole('button', { name: 'Ngừng dùng' }));
    const dialog = await screen.findByRole('dialog', { name: 'Ngừng dùng Tài khoản' });
    expect(within(dialog).getByText(/được ngừng dùng ngay/)).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Lý do'), { target: { value: 'Sai mã.' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Ngừng dùng' }));
    expect(await screen.findByText('Đã ngừng dùng bản nháp Tài khoản.')).toBeInTheDocument();
    expect(asked).toBe('account:retire');
  });

  it('says in words why an entity in use cannot be retired', async () => {
    wrap();
    await screen.findByRole('heading', { level: 2, name: 'Khoản vay' });
    expect(await screen.findByText(/^Không ngừng dùng được: Đang có 3 chiều/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ngừng dùng' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('edits an entity in use: table and key locked, only the changed field sent with If-Match', async () => {
    let sent: { ifMatch: string | null; body: unknown } | undefined;
    server.use(
      http.patch('*/v1/entities/:key', async ({ request }) => {
        sent = { ifMatch: request.headers.get('If-Match'), body: await request.clone().json() };
      }),
    );
    wrap();
    await screen.findByRole('heading', { level: 2, name: 'Khoản vay' });
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa' }));
    const dialog = await screen.findByRole('dialog', { name: 'Sửa thực thể Khoản vay' });
    expect(
      within(dialog).getByText(/Đang có 3 chiều, \d+ measure và 0 chỉ số/),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Bảng' })).toBeDisabled();
    expect(await within(dialog).findByRole('checkbox', { name: 'loan_id' })).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText('Tên'), { target: { value: 'Khoản tín dụng' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Gửi chờ duyệt' }));

    expect(await screen.findByText('Đã gửi thay đổi, đang chờ duyệt.')).toBeInTheDocument();
    expect(sent?.body).toEqual({ name: 'Khoản tín dụng' });
    expect(sent?.ifMatch).toBeTruthy();
    expect(await screen.findByText('Đang chờ duyệt: tên')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sửa' })).toHaveAttribute('aria-disabled', 'true');
  });

  it('retiring needs a reason, then waits with Sửa and Ngừng dùng off', async () => {
    wrap();
    fireEvent.click(await screen.findByRole('button', { name: /^Chi nhánh/ }));
    await screen.findByRole('heading', { level: 2, name: 'Chi nhánh' });
    fireEvent.click(await screen.findByRole('button', { name: 'Ngừng dùng' }));
    const dialog = await screen.findByRole('dialog', { name: 'Ngừng dùng Chi nhánh' });
    const send = within(dialog).getByRole('button', { name: 'Gửi đề xuất' });
    expect(send).toHaveAttribute('aria-disabled', 'true');
    fireEvent.change(within(dialog).getByLabelText('Lý do'), {
      target: { value: 'Gộp vào đơn vị.' },
    });
    fireEvent.click(send);

    expect(await screen.findByText('Đang chờ duyệt: ngừng dùng')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sửa' })).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByRole('button', { name: 'Ngừng dùng' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('a failed draft says why and is sent again; a retired entity is not drawn', async () => {
    let submitted = '';
    onlyEntities(
      entity({
        key: 'account',
        name: 'Tài khoản',
        status: 'draft',
        check_result: { passed: false, reason: 'Khoá lặp ở 12 dòng.' },
      }),
      entity({ key: 'old', name: 'Cũ', status: 'retired' }),
    );
    server.use(
      http.post('*/v1/entities/:action', ({ params }) => {
        submitted = String(params.action);
        return HttpResponse.json(entity({ key: 'account', status: 'draft' }), { status: 202 });
      }),
    );
    wrap();
    const node = await screen.findByRole('button', { name: /^Tài khoản/ });
    expect(node).toHaveClass('border-dashed');
    expect(within(node).getByText('nháp')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Cũ/ })).toBeNull();
    expect(
      await screen.findByText('Không gửi duyệt được: Khoá lặp ở 12 dòng.'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Gửi duyệt lại' }));
    await waitFor(() => expect(submitted).toBe('account:submit'));
  });

  it('/data/entities/<id> opens on that entity', async () => {
    held.routeId = 'entity-branch';
    wrap();
    expect(await screen.findByRole('heading', { level: 2, name: 'Chi nhánh' })).toBeInTheDocument();
  });
});

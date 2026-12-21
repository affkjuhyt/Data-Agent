/**
 * UI-36: a steward adds, edits and removes an entity's dimensions and measures, gathered and sent
 * as one change, against the v1 mock (mocks/semanticLayer.ts).
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import type { components } from '../../lib/v1/schema';
import type { EntityViewWire, PartOps } from '../../lib/v1/semanticLayer';
import { createHandlers } from '../../mocks/handlers';
import EntityModelPage from './EntityModelPage';

const held = vi.hoisted(() => ({ capabilities: new Set<string>() }));
vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({ navigate: vi.fn(), openRequest: vi.fn(), routeId: '' }),
}));
vi.mock('../../components/shell/useCapabilities', () => ({
  useCapabilities: () => held.capabilities,
}));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  held.capabilities = new Set(['steward']);
  server.resetHandlers(...createHandlers());
});
afterAll(() => server.close());

const wrap = () =>
  render(
    <ToastProvider>
      <EntityModelPage />
    </ToastProvider>,
  );

const region: components['schemas']['EntityDimension'] = {
  id: 'dim-vung',
  code: 'vung',
  name: 'Vùng',
  expression: 'region',
  is_time: false,
  parent_dimension_id: null,
  in_use: false,
  removable: true,
  used_by: [],
};

/** The model is this one entity, whose dimensions a parts write of a draft replaces. */
function oneEntity(over: Partial<EntityViewWire>, dimensions = [region]) {
  const row: EntityViewWire = {
    id: 'entity-account',
    key: 'account',
    name: 'Tài khoản',
    description: null,
    key_columns: ['id'],
    status: 'active',
    data_space_id: 'ds',
    primary_dataset: { id: 'dataset-account', name: 'core.account' },
    relationships: [],
    pending_change: null,
    check_result: null,
    created_at: '2026-12-21T00:00:00Z',
    updated_at: '2026-12-21T00:00:00Z',
    ...over,
  };
  const state = { dimensions };
  const detail = () => ({ ...row, dimensions: state.dimensions, measures: [], metrics: [] });
  server.use(
    http.get('*/v1/entities', () => HttpResponse.json({ items: [row], next_page_token: '' })),
    http.get('*/v1/entities/:key', () =>
      HttpResponse.json(detail(), { headers: { ETag: 'W/"1"' } }),
    ),
    http.post('*/v1/entities/:key/parts', async ({ request }) => {
      const body = (await request.json()) as PartOps;
      state.dimensions = [
        ...state.dimensions,
        ...body.dimensions.map((op) => ({ ...region, id: op.code, code: op.code, name: op.name! })),
      ];
      return HttpResponse.json(detail());
    }),
  );
}

describe('entity parts', () => {
  it('only a steward is offered add, edit and remove on both lists', async () => {
    held.capabilities = new Set();
    const { unmount } = wrap();
    await screen.findByRole('list', { name: 'Chiều' });
    expect(screen.queryByRole('button', { name: /^Thêm (chiều|measure)/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /^(Sửa|Bỏ) (chiều|measure) / })).toBeNull();
    unmount();
    held.capabilities = new Set(['steward']);
    wrap();
    expect(await screen.findByRole('button', { name: 'Thêm chiều' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Thêm measure' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sửa chiều Vùng' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Bỏ measure Số ngày quá hạn' })).toBeInTheDocument();
  });

  it('gathers ops in the tray and sends them at once with If-Match, then waits', async () => {
    let sent: { ifMatch: string | null; body: unknown } | undefined;
    server.use(
      http.post('*/v1/entities/:key/parts', async ({ request }) => {
        sent = { ifMatch: request.headers.get('If-Match'), body: await request.clone().json() };
      }),
    );
    wrap();
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm chiều' }));
    let dialog = await screen.findByRole('dialog', { name: 'Thêm chiều' });
    fireEvent.change(within(dialog).getByLabelText(/^Mã/), { target: { value: 'branch_code' } });
    fireEvent.change(within(dialog).getByLabelText('Tên'), { target: { value: 'Mã chi nhánh' } });
    fireEvent.change(within(dialog).getByLabelText(/^Biểu thức/), {
      target: { value: 'branch_id' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm vào khay' }));

    fireEvent.click(screen.getByRole('button', { name: 'Sửa chiều Vùng' }));
    dialog = await screen.findByRole('dialog', { name: 'Sửa chiều Vùng' });
    fireEvent.change(within(dialog).getByLabelText('Tên'), { target: { value: 'Miền' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm vào khay' }));
    fireEvent.click(screen.getByRole('button', { name: 'Bỏ measure Số ngày quá hạn' }));

    const tray = screen.getByRole('region', { name: 'Thay đổi chưa gửi' });
    expect(
      within(tray)
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual([
      'Thêm chiều branch_code: Mã chi nhánh = branch_idHoàn tác',
      'Sửa chiều region: tênHoàn tác',
      'Bỏ measure overdue_daysHoàn tác',
    ]);
    fireEvent.click(within(tray).getByRole('button', { name: 'Gửi duyệt' }));

    expect(
      await screen.findByText('Đã gửi thay đổi chiều, measure; đang chờ duyệt.'),
    ).toBeInTheDocument();
    expect(sent?.ifMatch).toBeTruthy();
    expect(sent?.body).toEqual({
      dimensions: [
        {
          op: 'add',
          code: 'branch_code',
          name: 'Mã chi nhánh',
          expression: 'branch_id',
          is_time: false,
        },
        { op: 'update', code: 'region', name: 'Miền', before: { name: 'Vùng' } },
      ],
      measures: [{ op: 'remove', code: 'overdue_days' }],
    });
    const waiting = await screen.findByRole('region', { name: 'Thay đổi đang chờ duyệt' });
    expect(within(waiting).getByText('Bỏ measure overdue_days')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Thay đổi chưa gửi' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Thêm chiều' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    expect(screen.getByRole('button', { name: 'Sửa chiều Vùng' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('a measure a certified metric uses keeps its expression and cannot be removed', async () => {
    wrap();
    const remove = await screen.findByRole('button', { name: 'Bỏ measure Dư nợ' });
    expect(remove).toHaveAttribute('aria-disabled', 'true');
    expect(
      screen.getByText(
        'Không bỏ được: chỉ số LOAN_BALANCE v2 (đã chứng nhận); chỉ số NPL_RATIO v4 (đã chứng nhận)',
      ),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Sửa measure Dư nợ' }));
    const dialog = await screen.findByRole('dialog', { name: 'Sửa measure Dư nợ' });
    expect(
      within(dialog).getByText(
        'Chỉ số LOAN_BALANCE, NPL_RATIO dùng measure này — tạo measure mới rồi phiên bản chỉ số mới',
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getByLabelText(/^Biểu thức/)).toBeDisabled();
    expect(within(dialog).getByRole('button', { name: 'Phép gộp' })).toBeDisabled();
    expect(within(dialog).getByLabelText('Tên')).toBeEnabled();
    expect(within(dialog).getByLabelText('Đơn vị')).toBeEnabled();
  });

  it("a draft's parts are saved at once", async () => {
    oneEntity({ status: 'draft' });
    wrap();
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm chiều' }));
    const dialog = await screen.findByRole('dialog', { name: 'Thêm chiều' });
    fireEvent.change(within(dialog).getByLabelText(/^Mã/), { target: { value: 'loai' } });
    fireEvent.change(within(dialog).getByLabelText('Tên'), { target: { value: 'Loại' } });
    fireEvent.change(within(dialog).getByLabelText(/^Biểu thức/), { target: { value: 'kind' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm vào khay' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    expect(await screen.findByText('Đã lưu chiều và measure của bản nháp.')).toBeInTheDocument();
    const list = await screen.findByRole('list', { name: 'Chiều' });
    await waitFor(() => expect(within(list).getByText('Loại')).toBeInTheDocument());
  });

  it('a waiting change of the parts lists its ops with every action off', async () => {
    oneEntity({
      pending_change: {
        action: 'parts',
        fields: { dimensions: [{ op: 'remove', code: 'vung' }], measures: [] },
        requested_at: '2026-12-21T01:00:00Z',
      },
    });
    wrap();
    const waiting = await screen.findByRole('region', { name: 'Thay đổi đang chờ duyệt' });
    expect(within(waiting).getByText('Bỏ chiều vung')).toBeInTheDocument();
    expect(screen.getByText('Đang chờ duyệt: chiều, measure')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Bỏ chiều Vùng' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it("a failed check of the parts' expressions says why", async () => {
    oneEntity({
      check_result: {
        passed: false,
        reason: 'Biểu thức của chiều loai không chạy được.',
        checked_at: '2026-12-21T02:00:00Z',
      },
    });
    wrap();
    expect(
      await screen.findByText(
        'Thay đổi gần nhất không được gửi duyệt: Biểu thức của chiều loai không chạy được.',
      ),
    ).toBeInTheDocument();
  });
});

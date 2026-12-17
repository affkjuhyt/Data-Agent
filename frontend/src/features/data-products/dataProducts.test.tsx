/**
 * P06 second half against the v1 mock: the product catalog with its filters and drawer tabs, a
 * mart published into a product (a breaking change goes to approval) and its agent suggestion,
 * and the quality rules with a new rule.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import DataMartPage, { STAR_SLOT_HEIGHT, starLayout } from './DataMartPage';
import DataProductsPage from './DataProductsPage';
import QualityRulesPage from './QualityRulesPage';

const navigate = vi.fn();
let routeId: string | undefined;
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId }) }));

// Data stewards by default; a test that is a reader empties it.
const held = vi.hoisted(() => ({ capabilities: new Set(['admin_data']) as Set<string> }));
vi.mock('../../components/shell/useCapabilities', () => ({
  useCapabilities: () => held.capabilities,
}));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  routeId = undefined;
  server.resetHandlers(...createHandlers());
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);

describe('DataProductsPage', () => {
  it('lists the products, filters them, and opens the first in the drawer', async () => {
    wrap(<DataProductsPage />);
    expect(await screen.findByRole('tab', { name: 'Của tôi (6)' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Đang được dùng (5)' })).toBeInTheDocument();
    expect(screen.getByText('Thay đổi phá vỡ')).toBeInTheDocument();
    expect(screen.getByText('sales_margin · v2.3 → v3')).toBeInTheDocument();

    const drawer = screen.getByRole('complementary', { name: 'Chi tiết sản phẩm dữ liệu' });
    expect(await within(drawer).findByText('cost_price')).toBeInTheDocument();
    expect(within(drawer).getByText('sales_margin · v2.3 → v3 (nháp)')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Chờ xuất bản (1)' }));
    expect(screen.getByText('Dự báo dòng tiền 13 tuần')).toBeInTheDocument();
    expect(screen.queryByText('Doanh thu thuần theo ngày')).not.toBeInTheDocument();

    fireEvent.click(within(drawer).getByRole('button', { name: 'Đóng' }));
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
  });

  it('opens the product the route names, and follows the route when it changes', async () => {
    routeId = 'dp-net-revenue';
    const view = wrap(<DataProductsPage />);
    const drawer = await screen.findByRole('complementary', { name: 'Chi tiết sản phẩm dữ liệu' });
    expect(
      await within(drawer).findByRole('heading', { name: 'Doanh thu thuần theo ngày' }),
    ).toBeInTheDocument();
    routeId = 'dp-ar-aging';
    view.rerender(
      <ToastProvider>
        <DataProductsPage />
      </ToastProvider>,
    );
    expect(
      await within(screen.getByRole('complementary')).findByRole('heading', {
        name: 'Công nợ phải thu',
      }),
    ).toBeInTheDocument();
  });

  it('walks the drawer tabs and drafts the next version', async () => {
    wrap(<DataProductsPage />);
    const drawer = await screen.findByRole('complementary');
    fireEvent.click(await within(drawer).findByRole('button', { name: 'Xem ảnh hưởng' }));
    expect(within(drawer).getByText('Kế hoạch tài chính')).toBeInTheDocument();
    expect(
      within(drawer).getByText('12 Data Space · 3 sẽ bị ảnh hưởng nếu phát hành v3'),
    ).toBeInTheDocument();

    fireEvent.click(within(drawer).getByRole('tab', { name: 'Phiên bản' }));
    expect(within(drawer).getByText('Còn hỗ trợ')).toBeInTheDocument();
    fireEvent.click(within(drawer).getByRole('tab', { name: 'Chất lượng' }));
    expect(
      within(drawer).getByText('Độ mới: cập nhật trước 07:00 · 30/30 ngày'),
    ).toBeInTheDocument();

    fireEvent.click(within(drawer).getByRole('tab', { name: 'Contract' }));
    fireEvent.click(within(drawer).getByRole('button', { name: 'Tạo bản v3 nháp' }));
    expect(await screen.findByText('Đã tạo bản nháp · mở để chỉnh sửa')).toBeInTheDocument();
    await waitFor(() =>
      expect(
        within(drawer).queryByRole('button', { name: 'Tạo bản v3 nháp' }),
      ).not.toBeInTheDocument(),
    );
  });
});

describe('ImportCatalogDialog', () => {
  it('requests use of products from another Data Space and flags PII', async () => {
    wrap(<DataProductsPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Nhập từ catalog' }));
    const dialog = screen.getByRole('dialog', { name: 'Nhập sản phẩm từ catalog' });
    expect(
      within(dialog).getByText('Dùng sản phẩm dữ liệu của Data Space khác; quyền theo chủ sở hữu.'),
    ).toBeInTheDocument();
    const submit = within(dialog).getByRole('button', { name: 'Yêu cầu dùng' });
    expect(submit).toHaveAttribute('aria-disabled', 'true');

    fireEvent.click(
      await within(dialog).findByRole('checkbox', {
        name: 'net_revenue · Kinh doanh bán lẻ · v4.1',
      }),
    );
    expect(within(dialog).queryByText(/chứa PII/)).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'customer_360 · CRM · v2.0' }));
    expect(
      within(dialog).getByText('customer_360 chứa PII; quyền đọc cần chủ sở hữu CRM duyệt.'),
    ).toBeInTheDocument();

    // The target defaults to the first Data Space; pick it explicitly by role, whatever its name.
    const target = within(dialog).getByRole('button', { name: 'Dùng cho' });
    await waitFor(() => expect(target).not.toBeDisabled());
    fireEvent.click(target);
    fireEvent.click(screen.getAllByRole('option')[0]);

    fireEvent.click(submit);
    expect(await screen.findByText('Đã gửi 2 yêu cầu dùng cho chủ sở hữu')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

const wire = (over: Record<string, unknown> = {}) => ({
  id: 'mart-credit-risk',
  data_space_id: 'ds-rui-ro-tin-dung',
  name: 'mart.credit_risk',
  fact_dataset_id: 'ds-fact-loan-daily',
  grain: 'một khoản vay mỗi ngày',
  measures: [{ name: 'outstanding_amt', agg: 'sum' }],
  dimensions: [{ name: 'dim_branch', key: 'branch_key' }],
  relations: [] as { from: string; to: string }[],
  checks: [] as unknown[],
  suggested_dimensions: null,
  relation_check_passed: true,
  status: 'draft',
  created_at: '2026-10-01T00:00:00Z',
  updated_at: '2026-10-10T06:20:00+07:00',
  ...over,
});

describe('DataMartPage', () => {
  it('draws the mart, reviews its contract, and sends a breaking change for approval', async () => {
    let contract: unknown;
    server.use(
      // Read the contract the screen commits to, then let the mock create the product.
      http.post('*/v1/data-products', async ({ request }) => {
        contract = ((await request.clone().json()) as { contract: unknown }).contract;
        return undefined;
      }),
    );
    wrap(<DataMartPage />);
    expect(await screen.findByRole('heading', { name: 'mart.credit_risk' })).toBeInTheDocument();
    expect(screen.getAllByText('fact_loan_daily').length).toBeGreaterThan(0);
    expect(screen.queryByText('UC-06-06')).not.toBeInTheDocument();

    const profile = screen.getByRole('complementary', { name: 'Hồ sơ data mart' });
    expect(within(profile).getByText('một khoản vay mỗi ngày')).toBeInTheDocument();
    expect(within(profile).getByText('Nháp')).toBeInTheDocument();
    expect(within(profile).getByText('Đã kiểm tra liên kết')).toBeInTheDocument();
    expect(within(profile).getByText(/Thay đổi phá vỡ/)).toBeInTheDocument();
    expect(within(profile).getByRole('link', { name: /fact_loan_daily/ })).toHaveAttribute(
      'href',
      '/data/table/ds-fact-loan-daily',
    );

    const list = screen.getByRole('navigation', { name: 'Data mart' });
    expect(within(list).getByRole('link', { name: /mart\.credit_risk/ })).toHaveAttribute(
      'aria-current',
      'page',
    );

    fireEvent.click(screen.getByRole('button', { name: /dim_date/ }));
    expect(within(profile).getByRole('heading', { name: 'Đang chọn' })).toBeInTheDocument();
    expect(within(profile).getByText('ngày, tháng, quý, năm')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Kiểm tra' }));
    const check = screen.getByRole('dialog', { name: 'Kiểm tra liên kết' });
    expect(within(check).getByText('Đã kiểm tra liên kết')).toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalledWith('data', 'QUALITY');
    fireEvent.click(within(check).getByRole('button', { name: 'Đóng' }));

    fireEvent.click(screen.getByRole('button', { name: 'Phát hành sản phẩm dữ liệu' }));
    const publish = screen.getByRole('dialog', { name: 'Phát hành sản phẩm dữ liệu' });
    expect(
      within(publish).getByText('2.0 · thay đổi phá vỡ: bỏ cột branch_name'),
    ).toBeInTheDocument();
    expect(within(publish).getByText('date_key')).toBeInTheDocument();
    expect(within(publish).getByText('outstanding_amt')).toBeInTheDocument();
    fireEvent.click(within(publish).getByRole('button', { name: 'Xác nhận phát hành' }));
    expect(
      await screen.findByText('Đã gửi chứng nhận credit_risk_retail v2.0 · chờ chủ sở hữu'),
    ).toBeInTheDocument();
    // The mart's own keys and measures, typed from the fact table: no made-up columns.
    expect(contract).toEqual({
      columns: [
        { name: 'date_key', type: 'integer' },
        { name: 'branch_key', type: 'integer' },
        { name: 'product_key', type: 'integer' },
        { name: 'customer_key', type: 'integer' },
        { name: 'outstanding_amt', type: 'decimal' },
        { name: 'provision_amt', type: 'decimal' },
      ],
    });
  });

  it('lists every mart in the space and opens the one you pick', async () => {
    server.use(
      http.get('*/v1/marts', () =>
        HttpResponse.json({
          items: [
            wire(),
            wire({
              id: 'mart-sales',
              name: 'mart.sales',
              status: 'active',
              relation_check_passed: false,
              fact_dataset_id: 'ds-sales',
            }),
          ],
          next_page_token: '',
        }),
      ),
    );
    wrap(<DataMartPage />);
    const list = await screen.findByRole('navigation', { name: 'Data mart' });
    expect(within(list).getByText(/Đang dùng/)).toBeInTheDocument();
    fireEvent.click(within(list).getByRole('link', { name: /mart\.sales/ }));
    expect(navigate).toHaveBeenCalledWith('data', 'DATA_MARTS', 'mart-sales');
  });

  it('draws every dimension, past the six fixed slots', async () => {
    server.use(
      http.get('*/v1/marts/:id', () =>
        HttpResponse.json(
          wire({
            dimensions: Array.from({ length: 7 }, (_, i) => ({
              name: `dim_extra_${i + 1}`,
              key: `k_${i + 1}`,
            })),
            measures: [],
            status: 'active',
          }),
        ),
      ),
    );
    wrap(<DataMartPage />);
    expect(await screen.findByText('dim_extra_7')).toBeInTheDocument();
    const canvas = screen.getByRole('group', { name: 'Mô hình sao' });
    expect(canvas.className).toContain('overflow-auto');
  });

  it('keeps many dimensions apart on a smaller ellipse than one radius per dimension', () => {
    const layout = starLayout(20);
    const oldWidth = Math.round(Math.max(280, 48 * 20) * 2 + 180 + 48);
    expect(layout.width).toBeLessThan(oldWidth);
    for (let index = 0; index < layout.slots.length; index += 1) {
      const here = layout.slots[index];
      const next = layout.slots[(index + 1) % layout.slots.length];
      const stacked =
        Math.abs(here.left - next.left) < 180 && Math.abs(here.top - next.top) < STAR_SLOT_HEIGHT;
      expect(stacked).toBe(false);
    }
  });

  it('refuses to publish a mart whose relation check failed and names the key', async () => {
    server.use(
      http.get('*/v1/marts/:id', () =>
        HttpResponse.json(
          wire({
            relations: [{ from: 'branch_key', to: 'dim_branch.branch_key' }],
            checks: [
              {
                kind: 'relation',
                passed: false,
                failures: [
                  'branch_key → dim_branch.branch_key is not an active relationship of the fact',
                ],
                checked_at: '2026-10-10T06:20:00+07:00',
              },
            ],
            relation_check_passed: false,
          }),
        ),
      ),
    );
    wrap(<DataMartPage />);
    const profile = await screen.findByRole('complementary', { name: 'Hồ sơ data mart' });
    expect(within(profile).getByText('Kiểm tra liên kết thất bại')).toBeInTheDocument();
    expect(
      within(profile).getByText(
        'branch_key → dim_branch.branch_key không phải liên kết đang bật của bảng sự kiện.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Phát hành sản phẩm dữ liệu' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });

  it('creates a mart with the name, grain and measures you choose', async () => {
    let body: { name?: string; grain?: string; measures?: { name: string; agg?: string }[] } = {};
    server.use(
      http.get('*/v1/marts', () => HttpResponse.json({ items: [], next_page_token: '' })),
      http.get('*/v1/datasets', () =>
        HttpResponse.json({
          items: [
            {
              id: 'ds-fact',
              schema_name: 'mart',
              table_name: 'fact_sales',
              display_name: 'Doanh thu ngày',
            },
          ],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/datasets/:id', () =>
        HttpResponse.json({
          id: 'ds-fact',
          columns: [
            { name: 'amount', normalized_type: 'decimal', is_key: false },
            { name: 'qty', normalized_type: 'integer', is_key: false },
          ],
        }),
      ),
      http.post('*/v1/marts', async ({ request }) => {
        body = (await request.json()) as typeof body;
        return HttpResponse.json({ ...wire(), id: 'mart-new', name: body.name }, { status: 201 });
      }),
    );
    wrap(<DataMartPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo data mart' }));
    const dialog = screen.getByRole('dialog', { name: 'Tạo data mart từ bảng sự kiện' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Tên' }), {
      target: { value: 'Mart doanh thu' },
    });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Hạt' }), {
      target: { value: 'một dòng bán mỗi ngày' },
    });
    fireEvent.click(await within(dialog).findByRole('checkbox', { name: 'qty' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tạo mart' }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('data', 'DATA_MARTS', 'mart-new'));
    expect(body).toMatchObject({
      name: 'Mart doanh thu',
      grain: 'một dòng bán mỗi ngày',
      measures: [
        { name: 'amount', agg: 'sum' },
        { name: 'qty', agg: 'sum' },
      ],
    });
  });

  it('applies the agent suggestion from the dashed dimension', async () => {
    wrap(<DataMartPage />);
    fireEvent.click(await screen.findByRole('button', { name: /dim_officer: chiều agent gợi ý/ }));
    const dialog = screen.getByRole('dialog', { name: 'Agent đề xuất data mart' });
    expect(within(dialog).getByLabelText('provision_rate · dùng trong COST_OF_RISK')).toBeChecked();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Áp dụng' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(await screen.findByText('cán bộ tín dụng')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /chiều agent gợi ý/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'dim_officer' })).toBeInTheDocument();
  });
});

describe('QualityRulesPage', () => {
  it('lists the rules with their current result and adds one', async () => {
    wrap(<QualityRulesPage />);
    const summary = await screen.findByRole('region', { name: 'Tóm tắt chất lượng' });
    expect(within(summary).getByText('2 không đạt')).toBeInTheDocument();
    expect(within(summary).getByText('trên 5 quy tắc đang bật')).toBeInTheDocument();
    expect(screen.getByText('Vi phạm: 0,12%')).toBeInTheDocument();
    expect(
      screen.getByRole('img', { name: '7 ngày: 5 đạt, 0 cảnh báo, 2 vi phạm' }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Thêm quy tắc' }));
    const dialog = screen.getByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Bảng' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Thu hồi nợ' }));
    fireEvent.change(within(dialog).getByLabelText('Cột'), { target: { value: 'rate' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Kiểm tra' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Trong khoảng' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm quy tắc' }));
    expect(
      await within(dialog).findByText('Nhập giá trị nhỏ nhất và lớn nhất.'),
    ).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Nhỏ nhất'), { target: { value: '0' } });
    fireEvent.change(within(dialog).getByLabelText('Lớn nhất'), { target: { value: '25' } });
    fireEvent.click(within(dialog).getByLabelText('Cảnh báo'));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm quy tắc' }));
    expect(
      await screen.findByText('Đã tạo “Trong khoảng (Thu hồi nợ.rate)”, bạn là chủ sở hữu.'),
    ).toBeInTheDocument();
    expect(await screen.findByText('Thu hồi nợ.rate')).toBeInTheDocument();
  });

  it('shows a reader the board without the steward actions', async () => {
    held.capabilities = new Set(['ask']);
    wrap(<QualityRulesPage />);
    await screen.findByRole('region', { name: 'Tóm tắt chất lượng' });
    expect(screen.queryByRole('button', { name: 'Thêm quy tắc' })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Thao tác với / })).toBeNull();
    held.capabilities = new Set(['admin_data']);
  });

  it('turns a rule off after a confirm', async () => {
    let patched: unknown;
    server.events.on('request:start', async ({ request }) => {
      if (request.method === 'PATCH') patched = await request.clone().json();
    });
    wrap(<QualityRulesPage />);
    await screen.findByRole('region', { name: 'Tóm tắt chất lượng' });
    fireEvent.click(screen.getAllByRole('button', { name: /^Thao tác với / })[0]);
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Tắt quy tắc' }));
    const confirm = await screen.findByRole('alertdialog');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Tắt quy tắc' }));
    await waitFor(() => expect(patched).toEqual({ status: 'disabled' }));
    server.events.removeAllListeners();
  });
});

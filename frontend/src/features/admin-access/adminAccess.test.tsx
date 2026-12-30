/**
 * Quản trị · người, quyền và tuân thủ against the v1 mock: users and roles, a Data Space's
 * matrix and members, deciding access requests, policies, the audit log and DSRs.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import AccessRequestsPage from './AccessRequestsPage';
import AuditPage from './AuditPage';
import CreateDataSpacePage from './CreateDataSpacePage';
import DataSpacesPage from './DataSpacesPage';
import PermissionComparePage from './PermissionComparePage';
import PoliciesPage from './PoliciesPage';
import PrivacyPage from './PrivacyPage';
import { CreateDsrDialog } from './CreateDsrDialog';
import UsersPage from './UsersPage';

const navigate = vi.fn();
let routeId: string | undefined;
vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({ navigate, routeId }),
}));

const sent: { path: string; body: unknown }[] = [];
/** The X-Data-Space each path was last called with. */
const spaces = new Map<string, string | null>();
const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  routeId = undefined;
  sent.length = 0;
  spaces.clear();
  server.resetHandlers(
    // Record every write, then fall through to the stateful mock.
    http.all('*/v1/*', async ({ request }) => {
      spaces.set(
        new URL(request.url).pathname.replace(/^\/v1/, ''),
        request.headers.get('X-Data-Space'),
      );
      if (request.method !== 'GET')
        sent.push({
          path: new URL(request.url).pathname.replace(/^\/v1/, ''),
          body: request.headers.get('Content-Type') ? await request.clone().json() : undefined,
        });
      return undefined;
    }),
    ...createHandlers(),
  );
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);

describe('UsersPage', () => {
  it('lists people and agents with role, Data Space, scope and expiry, and what each role may do', async () => {
    wrap(<UsersPage />);
    expect(await screen.findByText('Đỗ Hải Yến')).toBeInTheDocument();
    expect(screen.getByText(/^412 người từ Active Directory · đồng bộ 06:00/)).toBeInTheDocument();
    expect(screen.getByText('3 chi nhánh Hà Nội')).toHaveClass('text-warning');
    expect(screen.getByText('31/12')).toBeInTheDocument();
    expect(screen.getByText('Agent Đối soát')).toBeInTheDocument();
    expect(await screen.findByText('Vai trò làm được gì')).toBeInTheDocument();
    const admin = screen.getByRole('row', { name: /Quản trị hệ thống/ });
    expect(within(admin).getAllByLabelText('Có')).toHaveLength(1);
  });

  it('keeps the directory sync and the invitation, which the api answers 501, disabled', async () => {
    wrap(<UsersPage />);
    await screen.findByText('Đỗ Hải Yến');
    for (const name of ['Đồng bộ AD', 'Thêm vào Data Space']) {
      const button = screen.getByRole('button', { name });
      expect(button).toHaveAttribute('aria-disabled', 'true');
      fireEvent.click(button);
    }
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(sent.map((s) => s.path)).not.toContain('/admin/directory:sync');
  });
});

describe('DataSpacesPage', () => {
  it('lists Data Spaces and opens one', async () => {
    wrap(<DataSpacesPage />);
    fireEvent.click(await screen.findByText('Kinh doanh bán lẻ'));
    expect(navigate).toHaveBeenCalledWith('admin', 'DATA_SPACES', 'ds-ban-le');
  });

  it('shows the permission matrix, members and pending requests, and adds a member', async () => {
    routeId = 'ds-rui-ro-tin-dung';
    const profiled = (value: string, count: number) => ({ value, count });
    server.use(
      http.get('*/v1/datasets', () =>
        HttpResponse.json({
          items: [{ id: 'ds-du-no', display_name: 'Dư nợ theo chi nhánh', table_name: 'du_no' }],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/datasets/ds-du-no', () =>
        HttpResponse.json({
          id: 'ds-du-no',
          columns: [
            {
              name: 'region',
              display_name: 'Vùng',
              pii_label: null,
              profile: { top_values: [profiled('Bắc', 412), profiled('Trung', 203)] },
            },
            {
              name: 'so_cccd',
              display_name: null,
              pii_label: 'national_id',
              profile: { top_values: [profiled('***', 1)] },
            },
          ],
        }),
      ),
    );
    wrap(<DataSpacesPage />);
    expect(
      await screen.findByRole('heading', { name: 'Rủi ro tín dụng · thành viên và quyền' }),
    ).toBeInTheDocument();
    const analyst = await screen.findByRole('row', { name: /Phân tích viên/ });
    expect(within(analyst).getAllByText('cần duyệt')).toHaveLength(3);
    expect(screen.getByText('không bao giờ')).toBeInTheDocument();
    expect(screen.getByText('Thành viên · 66')).toBeInTheDocument();
    expect(await screen.findByText('Người xem · Hết hạn 30/10')).toBeInTheDocument();
    expect(
      await screen.findByText(/1 yêu cầu quyền đang chờ: Agent Báo cáo · xuất PDF chi tiết/),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Thêm thành viên' }));
    const dialog = screen.getByRole('dialog', { name: 'Thêm thành viên Data Space' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Người hoặc nhóm' }));
    fireEvent.click(await screen.findByRole('option', { name: 'GRP_RISK_ANALYST · 24 người' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Vai trò' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Phân tích viên' }));
    // The scope comes from the space's own table: a column and the values its profile found.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Phạm vi dòng' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Chỉ các dòng có giá trị đã chọn' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lấy giá trị từ bảng' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Dư nợ theo chi nhánh' }));
    fireEvent.click(await within(dialog).findByRole('button', { name: 'Cột' }));
    // The personal-data column is not offered.
    expect(screen.queryByRole('option', { name: /so_cccd/ })).not.toBeInTheDocument();
    fireEvent.click(await screen.findByRole('option', { name: 'Vùng (region)' }));
    fireEvent.click(await within(dialog).findByRole('checkbox', { name: 'Bắc' }));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Trung' }));
    // A last day of access, so the grant lapses by itself.
    const user = userEvent.setup();
    act(() => within(dialog).getAllByRole('spinbutton')[0].focus());
    await user.keyboard('31122099');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Thêm' }));

    expect(
      await screen.findByText('Đã thêm GRP_RISK_ANALYST vào Rủi ro tín dụng'),
    ).toBeInTheDocument();
    const put = sent.find((s) => s.path === '/data-spaces/ds-rui-ro-tin-dung/members');
    // The space's own calls name it in X-Data-Space, whatever the app sidebar holds (same_space).
    expect(spaces.get('/data-spaces/ds-rui-ro-tin-dung/members')).toBe('ds-rui-ro-tin-dung');
    expect(spaces.get('/data-spaces/ds-rui-ro-tin-dung/permissions')).toBe('ds-rui-ro-tin-dung');
    const members = (
      put?.body as {
        members: { principal_id: string; row_scope: unknown; valid_until: unknown }[];
      }
    ).members;
    // Only the manual memberships in force go back: the group's, the access request's and the
    // lapsed one are the api's to keep, and a lapsed one would be refused.
    expect(members.map((m) => m.principal_id)).toEqual([
      'u-quoc-an',
      'u-hai-yen',
      'agent-doi-soat',
      'grp-risk-analyst',
    ]);
    expect(members[3].valid_until).toBe(new Date(2099, 11, 31, 23, 59, 59).toISOString());
    expect(members.map((m) => m.row_scope)).toEqual([
      null,
      null,
      null,
      { region: ['Bắc', 'Trung'] },
    ]);
    expect(await screen.findByText(/Đã hết hạn/)).toBeInTheDocument();
  });

  it('adds a member only with a whole future last day or "Không có hạn" ticked', async () => {
    routeId = 'ds-rui-ro-tin-dung';
    wrap(<DataSpacesPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Thêm thành viên' }));
    const dialog = screen.getByRole('dialog', { name: 'Thêm thành viên Data Space' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Người hoặc nhóm' }));
    fireEvent.click(await screen.findByRole('option', { name: 'GRP_RISK_ANALYST · 24 người' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Vai trò' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Phân tích viên' }));
    const add = within(dialog).getByRole('button', { name: 'Thêm' });
    const put = () => sent.filter((s) => s.path === '/data-spaces/ds-rui-ro-tin-dung/members');

    fireEvent.click(add);
    expect(
      await within(dialog).findByText('Chọn ngày hết hạn, hoặc đánh dấu Không có hạn.'),
    ).toBeInTheDocument();
    const user = userEvent.setup();
    act(() => within(dialog).getAllByRole('spinbutton')[0].focus());
    await user.keyboard('3112');
    fireEvent.click(add);
    expect(
      await within(dialog).findByText('Nhập đủ ngày hết hạn (dd/mm/yyyy).'),
    ).toBeInTheDocument();
    await user.keyboard('2020');
    fireEvent.click(add);
    expect(
      await within(dialog).findByText('Ngày hết hạn phải từ hôm nay trở đi.'),
    ).toBeInTheDocument();
    expect(put()).toHaveLength(0);

    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Không có hạn' }));
    expect(within(dialog).queryAllByRole('spinbutton')).toHaveLength(0);
    fireEvent.click(add);
    expect(
      await screen.findByText('Đã thêm GRP_RISK_ANALYST vào Rủi ro tín dụng'),
    ).toBeInTheDocument();
    const body = put()[0].body as { members: { principal_id: string; valid_until: unknown }[] };
    expect(body.members.at(-1)).toMatchObject({
      principal_id: 'grp-risk-analyst',
      valid_until: null,
    });
  });

  it('refuses an id that is not a plain id before calling the API', async () => {
    routeId = '..%2Fadmin';
    wrap(<DataSpacesPage />);
    expect(await screen.findAllByText(/Đường dẫn chứa mã không hợp lệ/)).not.toHaveLength(0);
  });
});

describe('CreateDataSpacePage', () => {
  it('needs a name and a steward, then creates and opens the Data Space', async () => {
    wrap(<CreateDataSpacePage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tạo Data Space' }));
    expect(screen.getByText('Nhập tên và chọn người phụ trách dữ liệu.')).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText('Ví dụ: Rủi ro tín dụng'), {
      target: { value: 'Thẻ tín dụng' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Người phụ trách dữ liệu' }));
    fireEvent.change(await screen.findByRole('searchbox', { name: /Tìm trong Người phụ trách/ }), {
      target: { value: 'Phạm Đức' },
    });
    fireEvent.click(await screen.findByRole('option', { name: 'Phạm Đức Long' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Core banking' }));
    // Groups are mapped org-wide on their own page: the form offers no choice it would drop.
    expect(screen.queryByRole('checkbox', { name: /GRP_RISK_HEAD/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Tạo Data Space' }));

    await waitFor(() => expect(navigate).toHaveBeenCalledWith('admin', 'DATA_SPACES', 'ds-6'));
    // DataSpaceCreate, then the chosen sources in their own PUT (A2).
    expect(sent).toContainEqual({
      path: '/data-spaces',
      body: expect.objectContaining({
        code: 'THE_TIN_DUNG',
        name: 'Thẻ tín dụng',
        steward_id: 'u-duc-long',
        default_policy: expect.objectContaining({ mask_pii: true, allow_external_channels: false }),
      }),
    });
    expect(sent).toContainEqual({
      path: '/data-spaces/ds-6/sources',
      body: { source_ids: ['src-core'] },
    });
    // The api opens every space as a draft; "Tạo Data Space" moves it on to onboarding.
    expect(sent).toContainEqual({ path: '/data-spaces/ds-6', body: { status: 'onboarding' } });
  });

  it('leaves a space saved as a draft as the draft the api made', async () => {
    wrap(<CreateDataSpacePage />);
    fireEvent.change(await screen.findByPlaceholderText('Ví dụ: Rủi ro tín dụng'), {
      target: { value: 'Thẻ tín dụng' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Người phụ trách dữ liệu' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Phạm Đức Long' }));
    fireEvent.click(screen.getByRole('button', { name: 'Lưu nháp' }));

    await waitFor(() => expect(navigate).toHaveBeenCalledWith('admin', 'DATA_SPACES', 'ds-6'));
    expect(sent.map((s) => s.path)).toEqual(['/data-spaces']);
  });
});

describe('PermissionComparePage', () => {
  it('reads one table of the Data Space under a role and a person, column by column', async () => {
    routeId = 'ds-rui-ro-tin-dung';
    wrap(<PermissionComparePage />);
    expect(
      await screen.findByText('Chọn một bảng và tối đa hai vai trò hoặc người'),
    ).toBeInTheDocument();
    const pick = async (label: string, option?: RegExp) => {
      fireEvent.click(screen.getByRole('button', { name: label }));
      const options = await screen.findAllByRole('option');
      fireEvent.click(option ? options.find((o) => option.test(o.textContent ?? ''))! : options[0]);
    };
    await pick('Bảng');
    await pick('Bên trái', /^Vai trò · /);
    await pick('Bên phải', /^Người · /);

    await waitFor(() => expect(screen.getAllByRole('article')).toHaveLength(2));
    const [role, person] = screen.getAllByRole('article');
    expect(
      within(role).getByText("Chỉ các dòng thoả region = 'Bắc' · 1 chính sách áp dụng"),
    ).toBeInTheDocument();
    expect(within(role).getByRole('row', { name: 'national_id Ẩn' })).toBeInTheDocument();
    expect(
      within(role).getByRole('row', { name: 'customer_name Che · che một phần' }),
    ).toBeInTheDocument();
    expect(within(person).getByText(/^Mọi dòng/)).toBeInTheDocument();
    expect(
      within(person).getByRole('row', { name: 'national_id Che · chỉ 4 số cuối' }),
    ).toBeInTheDocument();
    const body = sent.filter((x) => x.path === '/permissions:simulate').at(-1)?.body as Record<
      string,
      unknown
    >;
    expect(body.role_ids).toHaveLength(1);
    expect(body.user_ids).toHaveLength(1);
    expect(body).toHaveProperty('dataset_id');
  });
});

describe('AccessRequestsPage', () => {
  it('opens the first request of the queue with its impact and the agent suggestion', async () => {
    wrap(<AccessRequestsPage />);
    expect(
      await screen.findByRole('heading', { name: /Lê Minh Châu xin xem nợ xấu toàn vùng Bắc Bộ/ }),
    ).toBeInTheDocument();
    expect(screen.getByText('30 ngày · tới', { exact: false })).toBeInTheDocument();
    expect(screen.getByText(/4 người cùng nhóm đã được cấp quyền tương tự/)).toBeInTheDocument();
    expect(screen.getByText('3 + số tổng hợp 2 vùng')).toBeInTheDocument();
    expect(screen.getByText('đang xem')).toBeInTheDocument();
    expect(screen.getByText('hạn hôm nay')).toBeInTheDocument();
    expect(screen.getByText('2 ngày')).toBeInTheDocument();
  });

  it('needs a reason to reject, then moves to the next request', async () => {
    wrap(<AccessRequestsPage />);
    await screen.findByRole('heading', { name: /Lê Minh Châu/ });
    fireEvent.click(screen.getByRole('button', { name: 'Từ chối' }));
    const dialog = screen.getByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Từ chối' }));
    expect(within(dialog).getByText('Ghi lý do để người xin biết vì sao.')).toBeInTheDocument();
    fireEvent.change(within(dialog).getByRole('textbox'), {
      target: { value: 'Ngoài phạm vi công việc' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Từ chối' }));
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith('admin', 'ACCESS_REQUESTS', 'ar-0092'),
    );
    expect(sent).toContainEqual({
      path: '/access-requests/ar-0091:decide',
      body: { decision: 'reject', note: 'Ngoài phạm vi công việc' },
    });
  });

  it('opens a request as the api sends it, without the display fields', async () => {
    const at = '2026-10-12T08:00:00Z';
    const view = {
      id: 'ar-wire',
      requester_id: 'u-someone',
      data_space_id: 'ds-unknown',
      capability: 'view_detail',
      reason: 'Điều tra nợ xấu',
      requested_until: '2026-11-11',
      status: 'pending',
      needs_compliance: true,
      approver_id: null,
      decided_at: null,
      decision_note: null,
      granted_scope: null,
      member_id: null,
      hitl_request_id: null,
      created_at: at,
      updated_at: at,
    };
    server.use(
      http.get('*/v1/access-requests', () =>
        HttpResponse.json({ items: [view], next_page_token: '' }),
      ),
      http.get('*/v1/access-requests/:id', () => HttpResponse.json(view)),
    );
    wrap(<AccessRequestsPage />);
    expect(
      await screen.findByRole('heading', { name: /Người dùng xin xem dữ liệu chi tiết/ }),
    ).toBeInTheDocument();
    expect(screen.getByText('“Điều tra nợ xấu”')).toBeInTheDocument();
    // Nothing says what granting would change, so the section is left out rather than empty.
    expect(screen.queryByRole('heading', { name: 'Nếu cấp' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Cấp quyền' })).toBeInTheDocument();
  });

  it('narrows to a narrower capability, in the shape the api takes', async () => {
    routeId = 'ar-0091';
    wrap(<AccessRequestsPage />);
    await screen.findByRole('heading', { name: /Lê Minh Châu/ });
    fireEvent.click(screen.getByRole('button', { name: 'Cấp hẹp hơn' }));
    const dialog = screen.getByRole('alertdialog');
    // ar-0091 asks for view_aggregate; the api only narrows it to ask (NARROWER in access.py).
    expect(within(dialog).getByRole('button', { name: /Quyền được cấp/ })).toHaveTextContent(
      'hỏi đáp',
    );
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cấp hẹp hơn' }));
    await waitFor(() =>
      expect(sent).toContainEqual({
        path: '/access-requests/ar-0091:decide',
        body: expect.objectContaining({ decision: 'narrow', granted_scope: { capability: 'ask' } }),
      }),
    );
  });
});

describe('PoliciesPage', () => {
  it('lists policies and turns one off after confirming its consequence', async () => {
    wrap(<PoliciesPage />);
    const row = await screen.findByRole('row', { name: /Chi nhánh chỉ thấy khách hàng của mình/ });
    fireEvent.click(within(row).getByRole('button', { name: 'Thao tác với POL-007' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Tắt chính sách' }));
    const dialog = screen.getByRole('alertdialog', { name: 'Tắt chính sách này?' });
    expect(
      within(dialog).getByText(/23 yêu cầu tuần này được tự xử lý nhờ quy tắc/),
    ).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tắt chính sách' }));
    expect(await within(dialog).findByText('Ghi lý do tắt chính sách.')).toBeInTheDocument();
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Lý do tắt' }), {
      target: { value: 'Chi nhánh đã gộp' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tắt chính sách' }));
    await waitFor(() => expect(within(row).getByText('Đã tắt')).toBeInTheDocument());
  });

  it('shows the rule, simulates one person and the 7-day backtest', async () => {
    routeId = 'pol-007';
    wrap(<PoliciesPage />);
    const rule = (await screen.findByRole('textbox', { name: 'Quy tắc' })) as HTMLTextAreaElement;
    expect(rule.value).toContain('Chỉ cho thấy dòng: branch_code IN user.ad.branches');
    expect(
      screen.getByText(/Chính sách theo dòng · Data Space Kinh doanh bán lẻ · đang bật/),
    ).toBeInTheDocument();
    expect(await screen.findByText('1.102.311')).toBeInTheDocument();
    expect(screen.getByText('18.420')).toBeInTheDocument();
    // :simulate takes a person, not a question: no question is shown as if it had been asked.
    expect(screen.queryByText(/^hỏi “/)).toBeNull();
    expect(screen.getByText('2.140 / 18.302')).toBeInTheDocument();
    // The api has no way to save a new version of a policy, so the rule is shown, not edited.
    expect(rule).toHaveAttribute('readonly');
    expect(screen.queryByRole('button', { name: 'Lưu thay đổi' })).toBeNull();
    expect(screen.getByText(/Chưa sửa được quy tắc tại đây/)).toBeInTheDocument();
  });
});

describe('PoliciesPage, a policy that follows its table', () => {
  const followed = {
    id: 'pol-root',
    type: 'access',
    data_space_id: 'ds-nguon-von',
    data_space_name: 'Nguồn vốn',
    dataset_id: 'dataset-root',
    dataset_ids: ['dataset-here'],
    inherited: true,
    name: 'Che số điện thoại',
    kind: 'mask',
    condition_expr: null,
    columns: ['phone'],
    version: 1,
    status: 'active',
  };

  it('says where it is set, and leaves changing it to that Data Space', async () => {
    server.use(http.get('*/v1/policies', () => HttpResponse.json([followed])));
    wrap(<PoliciesPage />);
    const row = await screen.findByRole('row', { name: /Che số điện thoại/ });
    expect(row).toHaveTextContent('Đặt ở Nguồn vốn');
    fireEvent.click(within(row).getByRole('button', { name: /^Thao tác với/ }));
    expect(await screen.findByRole('menuitem', { name: 'Mở' })).toBeInTheDocument();
    expect(screen.queryByRole('menuitem', { name: 'Tắt chính sách' })).toBeNull();
  });

  it('opens read-only', async () => {
    routeId = 'pol-root';
    server.use(http.get('*/v1/policies/:id', () => HttpResponse.json(followed)));
    wrap(<PoliciesPage />);
    expect(await screen.findByText(/đi theo bảng từ Data Space Nguồn vốn/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Chạy thử lại' })).toBeNull();
    expect(screen.queryByText(/Mô phỏng: một người/)).toBeNull();
  });
});

describe('AuditPage', () => {
  it('lists the log with blocked actions in warning, and filters by outcome', async () => {
    wrap(<AuditPage />);
    expect(await screen.findByText('Bị chặn: xem cột id_number')).toHaveClass('text-warning');
    expect(screen.getAllByRole('row')).toHaveLength(7);
    fireEvent.click(screen.getByRole('button', { name: 'Kết quả' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Kết quả: bị chặn' }));
    await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(2));
    expect(screen.getByText('Bị chặn: xem cột id_number')).toBeInTheDocument();
  });

  it("exports the day's rows as the api's filters and follows the job until it is signed", async () => {
    wrap(<AuditPage />);
    await screen.findByText('Bị chặn: xem cột id_number');
    fireEvent.click(screen.getByRole('button', { name: 'Xuất cho kiểm toán' }));
    expect(await screen.findByText(/Tệp Excel 6 dòng đã ký/)).toBeInTheDocument();
    const body = sent.find((s) => s.path === '/audit:export')?.body as {
      filters: Record<string, string>;
      format: string;
    };
    expect(body.format).toBe('xlsx');
    expect(Object.keys(body.filters).sort()).toEqual(['from', 'to']);
  });

  it('downloads the chosen format through the api at the click, never while it polls', async () => {
    const files: string[] = [];
    server.use(
      http.get('*/v1/audit/exports/:id/file', ({ request }) => {
        files.push(new URL(request.url).pathname);
        return undefined;
      }),
    );
    const saved: string[] = [];
    Object.assign(URL, { createObjectURL: () => 'blob:x', revokeObjectURL: () => undefined });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved.push(this.download);
    });
    try {
      wrap(<AuditPage />);
      await screen.findByText('Bị chặn: xem cột id_number');
      fireEvent.click(screen.getByRole('button', { name: /Định dạng tệp xuất/ }));
      fireEvent.click(await screen.findByRole('option', { name: 'CSV' }));
      fireEvent.click(screen.getByRole('button', { name: 'Xuất cho kiểm toán' }));
      const download = await screen.findByRole('button', { name: 'Tải tệp CSV' });
      expect(files).toEqual([]);
      fireEvent.click(download);
      await waitFor(() => expect(saved).toHaveLength(1));
      expect(saved[0]).toMatch(/^nhat-ky-kiem-toan-.+\.csv$/);
      expect(files).toHaveLength(1);
      expect(files[0]).toMatch(/^\/v1\/audit\/exports\/.+\/file$/);
    } finally {
      click.mockRestore();
      Reflect.deleteProperty(URL, 'createObjectURL');
      Reflect.deleteProperty(URL, 'revokeObjectURL');
    }
  });

  it('reads the next cursor page on Tải thêm', async () => {
    server.use(
      http.get('*/v1/audit', ({ request }) => {
        const token = new URL(request.url).searchParams.get('page_token');
        const row = (id: string) => ({
          id,
          seq: 1,
          occurred_at: '2026-10-12T03:00:00Z',
          actor_kind: 'system',
          actor_id: null,
          on_behalf_of: null,
          data_space_id: null,
          service: 'api',
          action: token ? 'audit.verified' : 'audit.searched',
          object_kind: null,
          object_id: null,
          outcome: 'ok',
          before: null,
          after: null,
          agent_run_id: null,
          ip: null,
          prev_hash: '',
          hash: '',
        });
        return HttpResponse.json(
          token
            ? { items: [row('a-2')], next_page_token: '' }
            : { items: [row('a-1')], next_page_token: 'p2' },
        );
      }),
    );
    wrap(<AuditPage />);
    expect(await screen.findByText('Tra cứu nhật ký kiểm toán')).toBeInTheDocument();
    expect(screen.getByText('Đã tải 1 dòng mới nhất, còn nữa')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Tải thêm' }));
    expect(await screen.findByText('Kiểm chuỗi băm của nhật ký')).toBeInTheDocument();
    expect(screen.getByText('Đã tải hết 2 dòng')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Tải thêm' })).toBeNull();
  });

  it('says an export over 100.000 rows waits for a second person', async () => {
    wrap(<AuditPage />);
    await screen.findByText('Bị chặn: xem cột id_number');
    // No range: the export covers every day.
    fireEvent.click(screen.getByRole('button', { name: 'Xoá khoảng ngày' }));
    fireEvent.click(screen.getByRole('button', { name: 'Xuất cho kiểm toán' }));
    expect(
      await screen.findByText(/Bản xuất 1\.240\.000 dòng vượt 100\.000 dòng trong ngày/),
    ).toBeInTheDocument();
  });

  it('verifies the hash chain and lists the security events', async () => {
    wrap(<AuditPage />);
    await screen.findByText('Bị chặn: xem cột id_number');
    fireEvent.click(screen.getByRole('button', { name: 'Kiểm chuỗi băm' }));
    expect(await screen.findByText(/Chuỗi băm nguyên vẹn/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Sự kiện bảo mật' }));
    expect(await screen.findByText('Chèn lệnh vào tài liệu')).toBeInTheDocument();
    expect(screen.getByText('Cao')).toBeInTheDocument();
    expect(screen.getByText('audit_log · denied: 14 · window_minutes: 10')).toBeInTheDocument();
  });
});

describe('PrivacyPage', () => {
  const DSR = '0192f1a2-7c3d-7e4f-8a9b-000000000014';
  const item = (n: number) => `0192f1a2-7c3d-7e4f-8a9b-00000000010${n}`;

  it('decides every found item: deletes the ticked ones, keeps the rest with a legal basis', async () => {
    routeId = DSR;
    wrap(<PrivacyPage />);
    expect(await screen.findByText('Yêu cầu xoá dữ liệu')).toBeInTheDocument();
    expect(screen.getByText(/người xử lý Nguyễn Khánh Linh/)).toBeInTheDocument();
    expect(screen.getByText('Không · nghĩa vụ lưu trữ báo cáo')).toHaveClass('text-warning');
    // E1: what lives in a source system is reported there, never deleted here.
    expect(screen.getByText('Không · báo cho hệ thống nguồn')).toBeInTheDocument();
    expect(
      screen.getByRole('checkbox', { name: 'Hệ thống nguồn · core_banking.customers:CIF 0041872' }),
    ).toBeDisabled();
    const memory = 'Bộ nhớ agent · agent.memory:Agent Phân tích';
    // The deletable items are selected in an effect after the request renders.
    await waitFor(() => expect(screen.getByRole('checkbox', { name: memory })).toBeChecked());

    // The api answers :execute with 501 until the DSR worker exists (governance/dsr.py).
    const run = screen.getByRole('button', { name: 'Xoá đã chọn' });
    expect(run).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(run);
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(sent.map((s) => s.path)).not.toContain(`/dsr/${DSR}:execute`);
  });

  it('offers no rejection, which the api cannot record', async () => {
    routeId = DSR;
    wrap(<PrivacyPage />);
    expect(await screen.findByText('Yêu cầu xoá dữ liệu')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Xoá đã chọn' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Từ chối có lý do' })).toBeNull();
  });

  it('keeps creating a request, which the api answers 501, disabled', async () => {
    wrap(<PrivacyPage />);
    await screen.findByText('DSR-000014');
    const create = screen.getByRole('button', { name: 'Tạo yêu cầu' });
    expect(create).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(create);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('creates a request with the day it was received, once the api takes one', async () => {
    const onCreated = vi.fn();
    wrap(<CreateDsrDialog open onClose={() => {}} onCreated={onCreated} />);
    const dialog = screen.getByRole('dialog', { name: 'Tạo yêu cầu của chủ thể dữ liệu' });
    fireEvent.change(within(dialog).getByPlaceholderText(/Số CCCD/), {
      target: { value: '001088012345' },
    });
    // The date is typed day, month, year (DateField), as a person would.
    const user = userEvent.setup();
    within(dialog).getAllByRole('spinbutton')[0].focus();
    await user.keyboard('20102026');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Tạo yêu cầu' }));
    const created = '0192f1a2-7c3d-7e4f-8a9b-000000000018';
    await waitFor(() => expect(onCreated).toHaveBeenCalled());
    expect(onCreated.mock.calls[0][0]).toMatchObject({ id: created });
    const body = sent.find((x) => x.path === '/dsr')?.body as Record<string, string>;
    expect(body.request_kind).toBe('access');
    expect(new Date(body.received_at).getDate()).toBe(20);
    // 30 days from the day it was received, the dialog's default.
    expect((Date.parse(body.due_at) - Date.parse(body.received_at)) / 86_400_000).toBe(30);
    expect(body).not.toHaveProperty('channel');
  });
});

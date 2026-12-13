/**
 * "Quản trị" landing: the compliance entries follow the viewer's capabilities, as the rail does,
 * so an org admin (`admin` only) is not sent to screens that can only answer 403.
 */
import { render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import AdminPage from './AdminPage';

vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate: vi.fn() }) }));
let capabilities: string[] = [];
vi.mock('../../components/shell/useCapabilities', () => ({
  useCapabilities: () => new Set(capabilities),
}));

const empty = { items: [], next_page_token: '' };
const server = setupServer(
  http.get('*/v1/admin/users', () => HttpResponse.json(empty)),
  http.get('*/v1/admin/models', () => HttpResponse.json(empty)),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('AdminPage', () => {
  it('leaves out Kiểm toán and Quyền riêng tư for an admin without audit_read or compliance', () => {
    capabilities = ['admin'];
    render(<AdminPage />);
    expect(screen.getByText('Người & quyền')).toBeInTheDocument();
    expect(screen.getByText('Client API và MCP')).toBeInTheDocument();
    expect(screen.queryByText('Kiểm toán')).toBeNull();
    expect(screen.queryByText('Quyền riêng tư')).toBeNull();
  });

  it('offers them to whoever holds the capability', () => {
    capabilities = ['admin', 'audit_read', 'compliance'];
    render(<AdminPage />);
    expect(screen.getByText('Kiểm toán')).toBeInTheDocument();
    expect(screen.getByText('Quyền riêng tư')).toBeInTheDocument();
  });

  it('gives an auditor the audit log alone, without asking for admin-only lists', async () => {
    capabilities = ['audit_read', 'ask'];
    const asked: string[] = [];
    server.use(
      http.get('*/v1/admin/*', ({ request }) => {
        asked.push(new URL(request.url).pathname);
        return HttpResponse.json({ status: 403 }, { status: 403 });
      }),
    );
    render(<AdminPage />);
    expect(screen.getByText('Kiểm toán')).toBeInTheDocument();
    // What any member may open stays: their Data Spaces, the policies, their access requests.
    expect(screen.getByText('Data Space')).toBeInTheDocument();
    expect(screen.getByText('Chính sách & quy tắc')).toBeInTheDocument();
    expect(screen.getByText('Yêu cầu quyền')).toBeInTheDocument();
    expect(screen.queryByText('Người & quyền')).toBeNull();
    expect(screen.queryByText('Mô hình AI')).toBeNull();
    expect(screen.queryByText('Tích hợp')).toBeNull();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(asked).toEqual([]);
  });

  it('offers a compliance officer the models (for the routing log) but not the ask-only policies', () => {
    capabilities = ['compliance', 'audit_read'];
    render(<AdminPage />);
    expect(screen.getByText('Mô hình AI')).toBeInTheDocument();
    expect(screen.getByText('Quyền riêng tư')).toBeInTheDocument();
    expect(screen.queryByText('Chính sách & quy tắc')).toBeNull();
    expect(screen.queryByText('Người & quyền')).toBeNull();
  });
});

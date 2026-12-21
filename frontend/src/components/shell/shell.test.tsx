/**
 * The frame: the icon column and app switcher, the ⌘K palette, the rail and the page header.
 */
import { fireEvent, render, screen, waitFor, within } from '../../test-utils/render';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { AREAS } from './areas';
import { AppRail } from './AppRail';
import { AppShell } from './AppShell';
import { CommandPalette } from './CommandPalette';
import { PageHeader } from './PageHeader';
import { SideRail } from './SideRail';
import { AreaSidebar } from './AreaSidebar';
import { firstPageOf } from '../../constants';
import { routePath } from '../../routePath';

const shell = vi.hoisted(() => ({
  area: 'agents',
  subTab: {} as Record<string, string>,
  held: new Set<string>(),
  dataSpace: { id: 'aw', name: 'AdventureWorks' } as { id: string; name: string } | null,
  // What the Data Space adds once it is applied (its my_capabilities).
  spaceHeld: null as string[] | null,
  navigate: vi.fn(),
  setDataSpace: vi.fn(),
  inboxOpen: false,
  openInbox: vi.fn(),
}));
shell.setDataSpace.mockImplementation((space: { id: string; name: string } | null) => {
  shell.dataSpace = space;
  if (shell.spaceHeld) shell.held = new Set(shell.spaceHeld);
});

vi.mock('../../AppStateContext', () => ({
  DATA_SPACE_STORAGE_KEY: 'dataagent.data-space',
  ORGANISATION_SCOPE: '__organisation__',
  useAppState: () => ({
    navigate: shell.navigate,
    activeModule: shell.area,
    subTab: shell.subTab,
    user: { name: 'Nguyễn Hải Yến' },
    dataSpace: shell.dataSpace,
    setDataSpace: shell.setDataSpace,
    routeId: undefined,
    inboxOpen: shell.inboxOpen,
    openInbox: shell.openInbox,
  }),
}));
vi.mock('../../lib/AuthProvider', () => ({
  useAuth: () => ({ logout: vi.fn(), me: { id: 'u1', capabilities: [] } }),
}));
vi.mock('../../lib/v1/useV1', () => ({
  useV1: () => ({
    data: {
      items: [
        { id: 'aw', name: 'AdventureWorks' },
        { id: 'tlc', name: 'NYC Taxi' },
      ],
    },
  }),
}));
vi.mock('./useCapabilities', () => ({ useCapabilities: () => shell.held }));
vi.mock('./useShellCounts', () => ({ useShellCounts: () => ({ needsYou: 3 }) }));
vi.mock('./useRailCounts', () => ({ useRailCounts: () => ({}) }));
vi.mock('./AgentPanel', () => ({ AgentPanel: () => null }));
vi.mock('../../features/notifications/NotificationDrawer', () => ({
  NotificationDrawer: ({ open, tab }: { open: boolean; tab: string }) =>
    open ? <p>chuông: {tab}</p> : null,
}));

const openShell = (
  area: string,
  held: string[] = [],
  subTab: Record<string, string> = {},
  opening: Partial<Pick<typeof shell, 'dataSpace' | 'spaceHeld' | 'inboxOpen'>> = {},
) => {
  shell.area = area;
  shell.subTab = subTab;
  shell.held = new Set(held);
  shell.dataSpace = { id: 'aw', name: 'AdventureWorks' };
  shell.spaceHeld = null;
  shell.inboxOpen = false;
  Object.assign(shell, opening);
  shell.navigate.mockClear();
  shell.setDataSpace.mockClear();
  return render(
    <AppShell>
      <p>trang</p>
    </AppShell>,
  );
};

describe('AppShell', () => {
  it('?inbox=open opens the bell on Chờ bạn', () => {
    openShell('home', [], {}, { inboxOpen: true });
    expect(screen.getByText('chuông: pending')).toBeInTheDocument();
  });

  it('opens the app switcher on the four apps, Quản trị only for an admin', async () => {
    const user = userEvent.setup();
    const { unmount } = openShell('agents');
    await user.click(screen.getByRole('button', { name: 'Chuyển app' }));
    const list = screen.getByRole('dialog', { name: 'Chuyển app' });
    expect(
      within(list)
        .getAllByRole('link')
        .map((b) => b.textContent),
    ).toEqual([
      expect.stringContaining('Agents'),
      expect.stringContaining('Phân tích'),
      expect.stringContaining('Dữ liệu'),
    ]);
    expect(within(list).getByRole('link', { name: /Agents/ })).toHaveAttribute(
      'aria-current',
      'page',
    );
    unmount();
    openShell('agents', ['admin']);
    await user.click(screen.getByRole('button', { name: 'Chuyển app' }));
    expect(
      within(screen.getByRole('dialog', { name: 'Chuyển app' })).getByRole('link', {
        name: /Quản trị/,
      }),
    ).toBeInTheDocument();
  });

  it('opens the picked app on the first page the viewer sees, and closes', async () => {
    const user = userEvent.setup();
    openShell('agents');
    await user.click(screen.getByRole('button', { name: 'Chuyển app' }));
    const landing = firstPageOf('data', 'ask', []);
    expect(landing).not.toBe('SOURCES');
    const link = screen.getByRole('link', { name: /Dữ liệu/ });
    expect(link).toHaveAttribute('href', routePath('data', landing));
    await user.click(link);
    expect(shell.navigate).toHaveBeenCalledWith('data', landing);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('keeps the switcher on Trang chủ, which has no sidebar', () => {
    openShell('home');
    expect(screen.getByRole('button', { name: 'Chuyển app' })).toBeInTheDocument();
    const appNav = screen.getByRole('navigation', { name: 'Điều hướng app' });
    expect(within(appNav).getByRole('link', { name: 'Trang chủ' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(screen.queryByRole('navigation', { name: 'Trang của app' })).toBeNull();
    // No sidebar, so the Data Space menu sits in the icon column on a desktop too.
    const spaceMenu = within(screen.getByRole('complementary', { name: 'Ứng dụng' })).getByRole(
      'button',
      { name: 'Data Space: AdventureWorks' },
    );
    expect(spaceMenu.closest('[data-rail-space]')).not.toHaveClass('min-[768px]:hidden');
  });

  it('heads the sidebar with the app and its Data Space, with no top bar', () => {
    openShell('agents', [], { agents: 'TEAM' });
    const sidebar = screen.getByRole('navigation', { name: 'Trang của app' });
    expect(within(sidebar).getByRole('heading', { name: 'Agents' })).toBeInTheDocument();
    expect(
      within(sidebar).getByRole('button', { name: 'Data Space: AdventureWorks' }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('banner')).toBeNull();
    // The sidebar holds the menu on a desktop; the column keeps it for phones only.
    const railMenu = within(screen.getByRole('complementary', { name: 'Ứng dụng' })).getByRole(
      'button',
      { name: 'Data Space: AdventureWorks' },
    );
    expect(railMenu.closest('[data-rail-space]')).toHaveClass('min-[768px]:hidden');
  });

  it('moves the viewer off a landing page they may not open once their capabilities are known', async () => {
    openShell('data', [], { data: 'SOURCES' });
    await waitFor(() =>
      expect(shell.navigate).toHaveBeenCalledWith(
        'data',
        firstPageOf('data', 'ask', []),
        undefined,
        {
          replace: true,
        },
      ),
    );
  });

  it('waits for the opening Data Space, and what it grants, before judging the page', async () => {
    window.localStorage.setItem('dataagent.data-space', '__organisation__');
    try {
      openShell('data', [], { data: 'SOURCES' }, { dataSpace: null, spaceHeld: ['admin_data'] });
      await waitFor(() => expect(shell.setDataSpace).toHaveBeenCalled());
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(shell.navigate).not.toHaveBeenCalled();
    } finally {
      window.localStorage.removeItem('dataagent.data-space');
    }
  });

  it('sends a viewer who may not open Quản trị from its host to Trang chủ', async () => {
    openShell('admin', [], { admin: 'USERS' });
    await waitFor(() =>
      expect(shell.navigate).toHaveBeenCalledWith('home', undefined, undefined, { replace: true }),
    );
  });

  it('leaves an admin on Quản trị', async () => {
    openShell('admin', ['admin'], { admin: 'USERS' });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(shell.navigate).not.toHaveBeenCalledWith('home', undefined, undefined, {
      replace: true,
    });
  });

  it('leaves a page the viewer may open where it is', () => {
    openShell('data', ['admin_data'], { data: 'SOURCES' });
    expect(shell.navigate).not.toHaveBeenCalled();
  });
});

describe('AppRail', () => {
  const rail = (props: Partial<Parameters<typeof AppRail>[0]> = {}) => (
    <AppRail
      apps={AREAS.filter((app) => app.description)}
      active="data"
      landing={() => undefined}
      onOpenCommand={() => {}}
      onOpenNotifications={() => {}}
      agentOpen={false}
      onToggleAgent={() => {}}
      userName="Nguyễn Hải Yến"
      {...props}
    />
  );

  it('counts the notifications only when there is something', () => {
    const { rerender } = render(rail({ needsYouCount: 4 }));
    expect(screen.getByRole('button', { name: 'Thông báo, 4 việc chờ bạn' })).toBeInTheDocument();
    rerender(rail({ needsYouCount: 0 }));
    expect(screen.getByRole('button', { name: 'Thông báo' })).toBeInTheDocument();
  });

  it('toggles the agent and says when it is open', () => {
    const onToggleAgent = vi.fn();
    const { rerender } = render(rail({ onToggleAgent }));
    fireEvent.click(screen.getByRole('button', { name: /Agent/ }));
    expect(onToggleAgent).toHaveBeenCalled();
    rerender(rail({ agentOpen: true }));
    expect(screen.getByRole('button', { name: /Agent/ })).toHaveAttribute('aria-pressed', 'true');
  });

  it('opens the command palette and the account menu', async () => {
    const user = userEvent.setup();
    const onOpenCommand = vi.fn();
    const onOpenAccount = vi.fn();
    render(rail({ onOpenCommand, onOpenAccount }));
    await user.click(screen.getByRole('button', { name: 'Tìm mọi thứ (⌘K)' }));
    expect(onOpenCommand).toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Tài khoản' }));
    await user.click(screen.getByRole('menuitem', { name: 'Hồ sơ' }));
    expect(onOpenAccount).toHaveBeenCalledWith('PROFILE');
  });
});

describe('AreaSidebar', () => {
  const sidebar = (props: Partial<Parameters<typeof AreaSidebar>[0]> = {}) => (
    <AreaSidebar
      area="data"
      page="SQL"
      surface="prepare"
      capabilities={['admin_data']}
      counts={{}}
      onCollapse={() => {}}
      appLabel="Dữ liệu"
      workspaceName="AdventureWorks"
      workspaces={[
        { id: '', name: 'Toàn tổ chức' },
        { id: 'aw', name: 'AdventureWorks' },
      ]}
      onWorkspace={() => {}}
      {...props}
    />
  );

  it('heads the list with the app and its Data Space, sections titled in small capitals', () => {
    render(sidebar());
    expect(screen.getByRole('heading', { name: 'Dữ liệu' })).toBeInTheDocument();
    expect(screen.getByText('Chuẩn bị')).toHaveClass('uppercase');
  });

  it('switches Data Space, the current one checked, and closes on Esc back on its button', async () => {
    const user = userEvent.setup();
    const onWorkspace = vi.fn();
    render(sidebar({ onWorkspace }));
    const button = screen.getByRole('button', { name: 'Data Space: AdventureWorks' });
    await user.click(button);
    expect(screen.getByRole('menuitemradio', { name: 'AdventureWorks' })).toBeChecked();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).toBeNull();
    // React Aria hands focus back to the trigger a frame after the popover goes.
    await waitFor(() => expect(button).toHaveFocus());
    await user.click(button);
    await user.click(screen.getByRole('menuitemradio', { name: 'Toàn tổ chức' }));
    expect(onWorkspace).toHaveBeenCalledWith('');
  });

  it('names the Data Space without a menu when there is only one choice', () => {
    render(
      sidebar({ workspaces: [{ id: '', name: 'Toàn tổ chức' }], workspaceName: 'Toàn tổ chức' }),
    );
    expect(screen.queryByRole('button', { name: /Data Space/ })).toBeNull();
    expect(screen.getByText('Toàn tổ chức')).toBeInTheDocument();
  });

  it("opens the open page's section, folds the others, and remembers what was opened", () => {
    window.localStorage.removeItem('da.sidebar.open.data');
    const { unmount } = render(sidebar());
    expect(screen.getByRole('link', { name: 'SQL' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'Pipelines' })).toHaveAttribute(
      'href',
      '/data/pipelines',
    );
    expect(screen.getByRole('button', { name: 'Chuẩn bị' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    const sources = screen.getByRole('button', { name: 'Nguồn' });
    expect(sources).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('link', { name: 'Lượt nạp' })).toBeNull();
    fireEvent.click(sources);
    expect(screen.getByRole('link', { name: 'Lượt nạp' })).toBeInTheDocument();
    unmount();
    render(sidebar());
    expect(screen.getByRole('link', { name: 'Lượt nạp' })).toBeInTheDocument();
    window.localStorage.removeItem('da.sidebar.open.data');
  });

  it("shows a page's sub-pages only while it or one of them is open", () => {
    const { rerender } = render(sidebar());
    expect(screen.queryByRole('link', { name: 'Lệch cấu trúc' })).toBeNull();
    rerender(sidebar({ page: 'DRIFT' }));
    expect(screen.getByRole('link', { name: 'Lệch cấu trúc' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(screen.getByRole('link', { name: 'Bản ghi lỗi' })).toBeInTheDocument();
  });

  it('lights the page a detail screen belongs to', () => {
    render(sidebar({ page: 'SOURCE' }));
    expect(screen.getByRole('link', { name: 'Cơ sở dữ liệu' })).toHaveAttribute(
      'aria-current',
      'page',
    );
  });

  it('leaves out what the viewer may not open', () => {
    render(sidebar({ capabilities: [] }));
    expect(screen.queryByRole('link', { name: 'Cơ sở dữ liệu' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'Lượt nạp' })).toBeNull();
  });

  it('shows whoever prepares data every page of Agents, and someone who asks the short list', () => {
    const { unmount } = render(sidebar({ area: 'agents', page: 'TEAM' }));
    for (const section of screen.getAllByRole('button', { expanded: false })) {
      if (!section.textContent?.includes('AdventureWorks')) fireEvent.click(section);
    }
    expect(screen.getByRole('link', { name: 'Agent → Agent' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Vận hành' })).toBeInTheDocument();
    unmount();
    window.localStorage.removeItem('da.sidebar.open.agents');
    render(sidebar({ area: 'data', page: 'UPLOAD', surface: 'ask' }));
    expect(screen.queryByRole('link', { name: 'SQL' })).toBeNull();
  });

  it('draws nothing for an area without pages', () => {
    const { container } = render(sidebar({ area: 'home', page: undefined }));
    expect(container).toBeEmptyDOMElement();
  });

  it('collapses on request', () => {
    const onCollapse = vi.fn();
    render(sidebar({ onCollapse }));
    fireEvent.click(screen.getByRole('button', { name: 'Thu gọn' }));
    expect(onCollapse).toHaveBeenCalled();
  });
});

describe('CommandPalette', () => {
  const field = () => screen.getByRole('textbox', { name: 'Lệnh' });

  it('filters by name or slash command and runs the selection on Enter', async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    render(<CommandPalette capabilities={[]} open onClose={() => {}} onNavigate={onNavigate} />);
    await user.type(field(), '/duyet');
    expect(screen.getAllByRole('option')).toHaveLength(1);
    await user.keyboard('{Enter}');
    expect(onNavigate).toHaveBeenCalledWith('home', undefined, { inbox: 'open' });
  });

  it('goes to any rail screen by name, from the same rails the shell draws', async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    render(<CommandPalette capabilities={[]} open onClose={() => {}} onNavigate={onNavigate} />);
    await user.type(field(), 'theo doi');
    expect(screen.getAllByRole('option').map((o) => o.textContent?.trim())).toEqual(['Theo dõi']);
    await user.keyboard('{Enter}');
    expect(onNavigate).toHaveBeenCalledWith('analyst', 'WATCH', undefined);
  });

  it('leaves out a rail screen the viewer may not open, as the rail does', async () => {
    const user = userEvent.setup();
    const { unmount } = render(
      <CommandPalette capabilities={[]} open onClose={() => {}} onNavigate={() => {}} />,
    );
    await user.type(field(), 'nguoi dung');
    expect(screen.queryByRole('option', { name: /Người dùng & vai trò/ })).toBeNull();
    unmount();
    render(
      <CommandPalette capabilities={['admin']} open onClose={() => {}} onNavigate={() => {}} />,
    );
    await user.type(field(), 'nguoi dung');
    expect(screen.getByRole('option', { name: /Người dùng & vai trò/ })).toBeInTheDocument();
  });

  it('finds a screen typed without its marks', async () => {
    const user = userEvent.setup();
    render(<CommandPalette capabilities={[]} open onClose={() => {}} onNavigate={() => {}} />);
    await user.type(field(), 'trang chu');
    expect(screen.getAllByRole('option').map((o) => o.textContent?.trim())).toEqual(['Trang chủ']);
  });

  it('closes on Esc and says when nothing matches', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<CommandPalette capabilities={[]} open onClose={onClose} onNavigate={() => {}} />);
    await user.type(field(), 'zzz');
    expect(screen.getByText('Không có lệnh nào khớp “zzz”.')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalled();
  });
});

describe('SideRail and PageHeader', () => {
  it('marks the active rail item and reports a selection', () => {
    const onSelect = vi.fn();
    render(
      <SideRail
        label="Agents"
        groups={[
          {
            label: 'Agents',
            items: [
              { id: 'TEAM', label: 'Đội agent' },
              { id: 'RUNS', label: 'Lượt chạy' },
            ],
          },
        ]}
        active="TEAM"
        counts={{ TEAM: 7, RUNS: '3 đang chạy' }}
        onSelect={onSelect}
      />,
    );
    expect(screen.getByRole('link', { name: /Đội agent/ })).toHaveAttribute('aria-current', 'page');
    const rail = screen.getByRole('navigation', { name: 'Agents' });
    expect(rail.className).toContain('max-[1023px]:flex-row');
    expect(rail.className).not.toContain('max-[1023px]:hidden');
    expect(screen.getByText('3 đang chạy')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('link', { name: /Lượt chạy/ }));
    expect(onSelect).toHaveBeenCalledWith('RUNS');
  });

  it('renders breadcrumb, title, actions and the line under it', () => {
    render(
      <PageHeader
        breadcrumb={['Agents', 'Đội agent']}
        title="Đội agent"
        description="7 agent · 3 đang chạy"
        actions={<button type="button">Tạo agent</button>}
        bordered
      />,
    );
    expect(screen.getByRole('link', { name: 'Agents' })).toHaveAttribute('href', '/agents');
    expect(screen.getByRole('navigation', { name: 'Đường dẫn' })).toHaveTextContent(
      'Agents / Đội agent',
    );
    expect(screen.queryByRole('link', { name: 'Đội agent' })).toBeNull();
    expect(screen.getByRole('heading', { level: 1, name: 'Đội agent' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tạo agent' })).toBeInTheDocument();
  });
});

describe('railFor', () => {
  it('leaves out an item whose capability the viewer lacks, and an emptied group', async () => {
    const { railFor } = await import('../../constants');
    const groups = [
      {
        label: 'Phân tích',
        items: [
          { id: 'ASK', label: 'Hỏi đáp' },
          { id: 'AUDIT', label: 'Nhật ký', requires: 'audit_read' },
        ],
      },
      { label: 'Quản trị', items: [{ id: 'SYSTEM', label: 'Hệ thống', requires: 'admin' }] },
    ];
    expect(railFor(groups, [])?.map((g) => g.items.map((i) => i.id))).toEqual([['ASK']]);
    expect(
      railFor(groups, ['audit_read', 'admin'])?.flatMap((g) => g.items.map((i) => i.id)),
    ).toEqual(['ASK', 'AUDIT', 'SYSTEM']);
  });
});

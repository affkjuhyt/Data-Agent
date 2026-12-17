/**
 * The v3.1 frame: top bar areas and counts, the ⌘K palette, the rail and the page header.
 */
import { fireEvent, render, screen, waitFor } from '../../test-utils/render';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { AppTopBar } from './AppTopBar';
import { CommandPalette } from './CommandPalette';
import { PageHeader } from './PageHeader';
import { SideRail } from './SideRail';
import { AreaSidebar } from './AreaSidebar';

vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate: vi.fn() }) }));

const topBar = (props: Partial<Parameters<typeof AppTopBar>[0]> = {}) => (
  <AppTopBar
    areas={[
      { id: 'home', label: 'Trang chủ' },
      { id: 'needs-you', label: 'Cần bạn' },
      { id: 'data', label: 'Dữ liệu' },
    ]}
    activeArea="data"
    agentOpen={false}
    onToggleAgent={() => {}}
    workspaceName="Rủi ro tín dụng"
    workspaces={[]}
    onWorkspace={() => {}}
    onOpenCommand={() => {}}
    userName="Nguyễn Hải Yến"
    {...props}
  />
);

describe('AppTopBar', () => {
  it('links every area and marks the open one', () => {
    render(topBar());
    const nav = screen.getByRole('navigation', { name: 'Khu vực' });
    expect(nav).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Dữ liệu' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'Dữ liệu' })).toHaveAttribute('href', '/data');
  });

  it('counts what waits in Cần bạn only when there is something', () => {
    const { rerender } = render(topBar({ needsYouCount: 4 }));
    expect(screen.getByRole('link', { name: 'Cần bạn 4' })).toBeInTheDocument();
    rerender(topBar({ needsYouCount: 0 }));
    expect(screen.getByRole('link', { name: 'Cần bạn' })).toBeInTheDocument();
  });

  it('toggles the agent and says when it is open', () => {
    const onToggleAgent = vi.fn();
    const { rerender } = render(topBar({ onToggleAgent }));
    fireEvent.click(screen.getByRole('button', { name: /Agent/ }));
    expect(onToggleAgent).toHaveBeenCalled();
    rerender(topBar({ agentOpen: true }));
    expect(screen.getByRole('button', { name: /Agent/ })).toHaveAttribute('aria-pressed', 'true');
  });

  it('switches Data Space when there is more than one', () => {
    const onWorkspace = vi.fn();
    render(
      topBar({
        workspaces: [
          { id: 'a', name: 'Rủi ro tín dụng' },
          { id: 'b', name: 'Bán lẻ' },
        ],
        onWorkspace,
      }),
    );
    fireEvent.click(screen.getByRole('button', { name: /Rủi ro tín dụng/ }));
    fireEvent.click(screen.getByRole('menuitemradio', { name: 'Bán lẻ' }));
    expect(onWorkspace).toHaveBeenCalledWith('b');
  });

  it('checks the current Data Space and closes on Esc, back on its button', async () => {
    const user = userEvent.setup();
    const onWorkspace = vi.fn();
    render(
      topBar({
        workspaces: [
          { id: 'a', name: 'Rủi ro tín dụng' },
          { id: 'b', name: 'Bán lẻ' },
        ],
        onWorkspace,
      }),
    );
    const button = screen.getByRole('button', { name: /Rủi ro tín dụng/ });
    await user.click(button);
    expect(screen.getByRole('menu', { name: 'Data Space: Rủi ro tín dụng' })).toBeInTheDocument();
    expect(screen.getByRole('menuitemradio', { name: 'Rủi ro tín dụng' })).toBeChecked();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).toBeNull();
    // React Aria hands focus back to the trigger a frame after the popover goes.
    await waitFor(() => expect(button).toHaveFocus());
    expect(onWorkspace).not.toHaveBeenCalled();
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
      {...props}
    />
  );

  it('lists the area pages with the pages that hang off them', () => {
    render(sidebar());
    expect(screen.getByRole('link', { name: 'SQL' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'Pipelines' })).toHaveAttribute(
      'href',
      '/data/pipelines',
    );
    expect(screen.getByRole('link', { name: 'Lineage' })).toHaveAttribute('href', '/data/lineage');
    expect(screen.getByRole('link', { name: 'Lượt nạp' })).toBeInTheDocument();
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
    expect(screen.getByRole('link', { name: 'Agent → Agent' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Vận hành' })).toBeInTheDocument();
    unmount();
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
    expect(onNavigate).toHaveBeenCalledWith('needs-you', undefined);
  });

  it('goes to any rail screen by name, from the same rails the shell draws', async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    render(<CommandPalette capabilities={[]} open onClose={() => {}} onNavigate={onNavigate} />);
    await user.type(field(), 'theo doi');
    expect(screen.getAllByRole('option').map((o) => o.textContent?.trim())).toEqual(['Theo dõi']);
    await user.keyboard('{Enter}');
    expect(onNavigate).toHaveBeenCalledWith('analyst', 'WATCH');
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
          { id: 'VAULT', label: 'Kho riêng', requires: 'exec_vault' },
        ],
      },
      { label: 'Riêng', items: [{ id: 'ONLY', label: 'Chỉ lãnh đạo', requires: 'exec_vault' }] },
    ];
    expect(railFor(groups, [])?.map((g) => g.items.map((i) => i.id))).toEqual([['ASK']]);
    expect(railFor(groups, ['exec_vault'])?.flatMap((g) => g.items.map((i) => i.id))).toEqual([
      'ASK',
      'VAULT',
      'ONLY',
    ]);
  });
});

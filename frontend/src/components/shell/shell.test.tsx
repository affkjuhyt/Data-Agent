/**
 * The v3.1 frame: top bar areas and counts, the ⌘K palette, the rail and the page header.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { AppTopBar } from './AppTopBar';
import { CommandPalette } from './CommandPalette';
import { PageHeader } from './PageHeader';
import { SideRail } from './SideRail';
import { ViewerSidebar } from './ViewerSidebar';
import { ASK_DOORS, doorId, PREPARE_DOORS, surfaceOfRoute } from './viewerNav';

const topBar = (props: Partial<Parameters<typeof AppTopBar>[0]> = {}) => (
  <AppTopBar
    workspaceName="Rủi ro tín dụng"
    workspaces={[]}
    onWorkspace={() => {}}
    onOpenCommand={() => {}}
    userName="Nguyễn Hải Yến"
    {...props}
  />
);

describe('AppTopBar', () => {
  it('keeps the six areas out of the bar', () => {
    render(topBar());
    expect(screen.queryByRole('link', { name: 'Agents' })).toBeNull();
    expect(screen.queryByRole('link', { name: 'Dữ liệu' })).toBeNull();
    expect(screen.queryByRole('navigation', { name: 'Khu vực' })).toBeNull();
  });

  it('shows the Cần bạn count only when there is something waiting', () => {
    const onOpenNeedsYou = vi.fn();
    const { rerender } = render(topBar({ needsYouCount: 4, onOpenNeedsYou }));
    expect(screen.getByLabelText('4 việc chờ bạn')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('link', { name: /Cần bạn/ }));
    expect(onOpenNeedsYou).toHaveBeenCalled();
    rerender(topBar({ needsYouCount: 0 }));
    expect(screen.queryByLabelText(/việc chờ bạn/)).toBeNull();
  });

  it('hides the running-agents pill until there is a number for it', () => {
    const { rerender } = render(topBar());
    expect(screen.queryByText(/agent đang chạy/)).toBeNull();
    rerender(topBar({ runningAgents: 3 }));
    expect(screen.getByText('3 agent đang chạy')).toBeInTheDocument();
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

describe('ViewerSidebar', () => {
  const sidebar = (props: Partial<Parameters<typeof ViewerSidebar>[0]> = {}) => (
    <ViewerSidebar
      doors={ASK_DOORS}
      activeId="ask"
      surface="ask"
      canPrepare={false}
      onOpen={() => {}}
      onSearch={() => {}}
      onSurface={() => {}}
      {...props}
    />
  );

  it('lists the four asker doors and opens the current one', () => {
    const onOpen = vi.fn();
    render(sidebar({ onOpen }));
    expect(screen.getByRole('link', { name: 'Hỏi' })).toHaveAttribute('aria-current', 'page');
    fireEvent.click(screen.getByRole('link', { name: 'Bản tin' }));
    expect(onOpen).toHaveBeenCalledWith(ASK_DOORS[3]);
  });

  it('swaps in the steward doors and offers the way back', () => {
    const onSurface = vi.fn();
    render(sidebar({ doors: PREPARE_DOORS, surface: 'prepare', canPrepare: true, onSurface }));
    expect(screen.getByText('Kết nối')).toBeInTheDocument();
    expect(screen.getByText('Mô hình')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'SQL' })).toHaveAttribute('href', '/data/sql');
    expect(screen.getByRole('link', { name: 'Tệp' })).toHaveAttribute('href', '/data/upload');
    expect(screen.getByRole('link', { name: 'Kỳ chốt' })).toHaveAttribute('href', '/data/period');
    expect(screen.getByRole('link', { name: 'Khám phá' })).toHaveAttribute(
      'href',
      '/analysis/explore',
    );
    expect(screen.queryByRole('link', { name: 'Hỏi' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Báo cáo' }));
    expect(onSurface).toHaveBeenCalledWith('ask');
  });

  it('hides Dữ liệu from someone who only asks', () => {
    render(sidebar());
    expect(screen.queryByRole('button', { name: 'Dữ liệu' })).toBeNull();
  });
});

describe('doorId', () => {
  it('keeps an asker on the four doors and a steward on the prepare doors', () => {
    expect(doorId('ask', 'analysis', 'ASK')).toBe('ask');
    expect(doorId('ask', 'analysis', 'SESSIONS')).toBe('mine');
    expect(doorId('ask', 'home', undefined)).toBeUndefined();
    expect(doorId('prepare', 'data', 'LINEAGE')).toBe('sql');
    expect(doorId('prepare', 'data', 'UPLOAD')).toBe('files');
    expect(doorId('prepare', 'data', 'PERIOD')).toBe('period');
    expect(doorId('prepare', 'analysis', 'EXPLORE')).toBe('explore');
    expect(doorId('prepare', 'analysis', 'ASK')).toBeUndefined();
    expect(doorId('prepare', 'needs-you', undefined)).toBe('needs');
  });
});

describe('surfaceOfRoute', () => {
  it('puts data and explore under Dữ liệu, and ask doors under Báo cáo', () => {
    expect(surfaceOfRoute('data', 'SOURCES')).toBe('prepare');
    expect(surfaceOfRoute('needs-you', undefined)).toBe('prepare');
    expect(surfaceOfRoute('analysis', 'EXPLORE')).toBe('prepare');
    expect(surfaceOfRoute('analysis', 'ASK')).toBe('ask');
    expect(surfaceOfRoute('analysis', 'DIGEST')).toBe('ask');
    expect(surfaceOfRoute('admin', 'USERS')).toBeUndefined();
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
    expect(onNavigate).toHaveBeenCalledWith('analysis', 'WATCH');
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

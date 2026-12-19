import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { MobileTabBar, mobileTabOf } from './MobileTabBar';

describe('MobileTabBar', () => {
  it('shows the steward doors, marks the current one and counts what needs the viewer', () => {
    const onSelect = vi.fn();
    const onOpenInbox = vi.fn();
    render(
      <MobileTabBar
        active="ask"
        needsYouCount={4}
        canPrepare
        onSelect={onSelect}
        onOpenInbox={onOpenInbox}
      />,
    );
    expect(screen.getByRole('button', { name: /Hỏi/ })).toHaveAttribute('aria-current', 'page');
    expect(screen.queryByRole('button', { name: /Cần bạn/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Thông báo/ }));
    expect(onOpenInbox).toHaveBeenCalled();
    expect(screen.getByRole('button', { name: /Thông báo/ })).toHaveTextContent('4');
    fireEvent.click(screen.getByRole('button', { name: /Dữ liệu/ }));
    expect(onSelect).toHaveBeenCalledWith('data', 'SOURCES');
  });

  it('gives Ghim and Của tôi to someone who does not prepare data', () => {
    render(<MobileTabBar active="digest" onSelect={() => {}} onOpenInbox={() => {}} />);
    expect(screen.getByRole('button', { name: /Bản tin/ })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('button', { name: /Ghim/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Dữ liệu/ })).toBeNull();
  });

  it('maps pages to tabs', () => {
    expect(mobileTabOf('analyst', 'ASK')).toBe('ask');
    expect(mobileTabOf('analyst', 'SESSIONS')).toBe('mine');
    expect(mobileTabOf('analyst', 'FORECAST')).toBeUndefined();
    expect(mobileTabOf('data', 'SOURCES', true)).toBe('sources');
    expect(mobileTabOf('data', 'SOURCES')).toBeUndefined();
  });
});

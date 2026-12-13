import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { MobileTabBar, mobileTabOf } from './MobileTabBar';

describe('MobileTabBar', () => {
  it('shows the four tabs, marks the current one and counts what needs the viewer', () => {
    const onSelect = vi.fn();
    render(<MobileTabBar active="ask" needsYouCount={4} canPrepare onSelect={onSelect} />);
    expect(screen.getByRole('button', { name: /Hỏi/ })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('button', { name: /Cần bạn/ })).toHaveTextContent('4');
    fireEvent.click(screen.getByRole('button', { name: /Agents/ }));
    expect(onSelect).toHaveBeenCalledWith('agents');
  });

  it('gives Bản tin instead of Agents to someone who does not prepare data', () => {
    render(<MobileTabBar active="digest" onSelect={() => {}} />);
    expect(screen.getByRole('button', { name: /Bản tin/ })).toHaveAttribute('aria-current', 'page');
    expect(screen.queryByRole('button', { name: /Agents/ })).toBeNull();
  });

  it('maps pages to tabs: Hỏi đáp is Hỏi, other Phân tích pages have no tab', () => {
    expect(mobileTabOf('analysis', 'ASK')).toBe('ask');
    expect(mobileTabOf('analysis', 'SESSIONS')).toBeUndefined();
    expect(mobileTabOf('needs-you', undefined)).toBe('needs-you');
    expect(mobileTabOf('data', 'SOURCES')).toBeUndefined();
  });
});

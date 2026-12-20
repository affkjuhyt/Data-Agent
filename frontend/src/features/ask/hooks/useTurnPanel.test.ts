import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { useTurnPanel } from './useTurnPanel';

describe('useTurnPanel', () => {
  beforeEach(() => localStorage.clear());

  it('is closed the first time; show opens it on a turn, a tab and an item', () => {
    const { result } = renderHook(() => useTurnPanel('a2'));
    expect(result.current.open).toBe(false);
    expect(result.current.turnId).toBe('a2');
    act(() => result.current.show('a1', 'data', 'run-7'));
    expect(result.current).toMatchObject({ open: true, turnId: 'a1', tab: 'data', focus: 'run-7' });
  });

  it('follows a new turn onto its steps', () => {
    const { result, rerender } = renderHook(({ latest }) => useTurnPanel(latest), {
      initialProps: { latest: 'a1' },
    });
    act(() => result.current.show('a1', 'sources', '2'));
    rerender({ latest: 'a3' });
    expect(result.current).toMatchObject({ open: true, turnId: 'a3', tab: 'steps' });
    expect(result.current.focus).toBeUndefined();
  });

  it('remembers open or closed in this browser', () => {
    const first = renderHook(() => useTurnPanel('a1'));
    act(() => first.result.current.show(null, 'steps'));
    first.unmount();
    const again = renderHook(() => useTurnPanel('a1'));
    expect(again.result.current.open).toBe(true);
    act(() => again.result.current.close());
    again.unmount();
    expect(renderHook(() => useTurnPanel('a1')).result.current.open).toBe(false);
    expect(localStorage.getItem('ask.turnPanel')).toBe('closed');
  });
});

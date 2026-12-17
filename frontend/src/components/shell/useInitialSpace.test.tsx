/**
 * The shell opens on one Data Space and then leaves the choice to the viewer: the list of spaces
 * reloads on every switch (its query key carries the space), and that reload must not take the
 * viewer back to their default.
 */
import { renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { spaceFromUrl, useInitialSpace } from './useInitialSpace';

const AW = { id: 'aw', name: 'AdventureWorks' };
const TLC = { id: 'tlc', name: 'NYC Taxi' };

describe('useInitialSpace', () => {
  it('opens on the candidate once the list has it', () => {
    const apply = vi.fn();
    const { rerender } = renderHook(
      ({ items }) => useInitialSpace('aw', items, apply),
      { initialProps: { items: undefined as (typeof AW)[] | undefined } },
    );
    expect(apply).not.toHaveBeenCalled();
    rerender({ items: [AW, TLC] });
    expect(apply).toHaveBeenCalledTimes(1);
    expect(apply).toHaveBeenCalledWith(AW);
  });

  it('does not take a switch back when the list reloads', () => {
    const apply = vi.fn();
    const { result, rerender } = renderHook(
      ({ items }) => useInitialSpace('aw', items, apply),
      { initialProps: { items: [AW, TLC] } },
    );
    expect(apply).toHaveBeenCalledTimes(1);
    // The viewer picks NYC Taxi; the list comes back as a new array for the new space.
    result.current.markChosen();
    rerender({ items: [{ ...AW }, { ...TLC }] });
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it('leaves a pick made before the list arrived alone', () => {
    const apply = vi.fn();
    const { result, rerender } = renderHook(
      ({ items }) => useInitialSpace('aw', items, apply),
      { initialProps: { items: undefined as (typeof AW)[] | undefined } },
    );
    result.current.markChosen();
    rerender({ items: [AW, TLC] });
    expect(apply).not.toHaveBeenCalled();
  });
});

describe('a Data Space carried in the URL', () => {
  afterEach(() => window.history.replaceState(null, '', '/'));

  it('reads space from a query string', () => {
    expect(spaceFromUrl('?space=ds2&x=1')).toBe('ds2');
    expect(spaceFromUrl('?x=1')).toBeNull();
  });

  it('opens on the space of the URL before the stored one, and drops it from the URL', () => {
    window.localStorage.setItem('dataagent.data-space', 'aw');
    window.history.replaceState({ key: 'k' }, '', '/sources?space=tlc&x=1');
    const apply = vi.fn();
    renderHook(() => useInitialSpace('aw', [AW, TLC], apply));
    expect(apply).toHaveBeenCalledTimes(1);
    expect(apply).toHaveBeenCalledWith(TLC);
    expect(window.location.search).toBe('?x=1');
    expect(window.history.state).toEqual({ key: 'k' });
  });

  it('opens on Toàn tổ chức when the URL carries it', () => {
    window.history.replaceState(null, '', '/sources?space=__organisation__');
    const apply = vi.fn();
    renderHook(() => useInitialSpace('aw', [AW, TLC], apply));
    expect(apply).toHaveBeenCalledTimes(1);
    expect(apply).toHaveBeenCalledWith(null);
    expect(window.location.search).toBe('');
  });

  it('falls back to the candidate on a space the viewer does not have', () => {
    window.history.replaceState(null, '', '/sources?space=gone');
    const apply = vi.fn();
    renderHook(() => useInitialSpace('aw', [AW, TLC], apply));
    expect(apply).toHaveBeenCalledWith(AW);
    expect(window.location.search).toBe('');
  });
});
